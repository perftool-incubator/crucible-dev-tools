#!/usr/bin/env python3
"""Generate development activity charts for all crucible repos."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys
import time
from datetime import datetime, timezone, timedelta
from html import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    CommandError,
    SearchResultLimitError,
    dedupe_by_node_id,
    gh_api,
    gh_search_issues,
    load_github_repos,
)


def get_repos():
    """Get repos from crucible config/repos.json."""
    return sorted({repo[2] for repo in load_github_repos()})


def get_contributor_stats(repo):
    """Get weekly contributor stats for a repo, both aggregate and per-author."""
    data = gh_api(f"repos/perftool-incubator/{repo}/stats/contributors", retries=0)
    if not data or not isinstance(data, list):
        return {}, {}

    weeks = {}
    author_weeks = {}
    for contributor in data:
        author_info = contributor.get("author")
        login = author_info.get("login", "unknown") if author_info else "unknown"
        if login not in author_weeks:
            author_weeks[login] = {}
        for week in contributor.get("weeks", []):
            ts = week["w"]
            if ts not in weeks:
                weeks[ts] = {"commits": 0, "additions": 0, "deletions": 0}
            weeks[ts]["commits"] += week["c"]
            weeks[ts]["additions"] += week["a"]
            weeks[ts]["deletions"] += week["d"]
            if ts not in author_weeks[login]:
                author_weeks[login][ts] = {"commits": 0, "additions": 0, "deletions": 0}
            author_weeks[login][ts]["commits"] += week["c"]
            author_weeks[login][ts]["additions"] += week["a"]
            author_weeks[login][ts]["deletions"] += week["d"]

    return weeks, author_weeks


def fetch_pr_search_items(
    query_prefix: str,
    date_field: str,
    since_date: date,
    until_date: date,
    warnings: list[str] | None = None,
) -> list[dict]:
    """Fetch search items, recursively splitting windows that exceed GitHub's ceiling."""

    def fetch_window(start: date, end: date) -> list[dict]:
        query = f"{query_prefix}+{date_field}:{start.isoformat()}..{end.isoformat()}"
        try:
            return gh_search_issues(query).items
        except SearchResultLimitError:
            if start == end:
                result = gh_search_issues(query, allow_truncated=True)
                warning = f"{date_field} search for {start} exceeded 1,000 results; truncated"
                print(f"WARNING: {warning}", file=sys.stderr)
                if warnings is not None:
                    warnings.append(warning)
                return result.items
            midpoint = start + (end - start) // 2
            return fetch_window(start, midpoint) + fetch_window(midpoint + 1, end)

    return dedupe_by_node_id(fetch_window(since_date, until_date))


def get_pr_data(repos: set[str], since_date: date, until_date: date):
    """Get merged and closed PR counts per week per repo and per user."""
    pr_data = {repo: {} for repo in repos}
    user_pr_data: dict[str, dict[str, dict[str, int]]] = {}
    warnings: list[str] = []

    searches = (
        ("org:perftool-incubator+type:pr+is:merged", "merged", "merged"),
        ("org:perftool-incubator+type:pr+is:closed+is:unmerged", "closed", "closed"),
    )
    for query_prefix, date_field, result_field in searches:
        try:
            items = fetch_pr_search_items(query_prefix, date_field, since_date, until_date, warnings)
        except CommandError as exc:
            warnings.append(f"Pull-request {result_field} data was unavailable: {exc}")
            continue
        for item in items:
            repo = item["repository_url"].split("/")[-1]
            if repo not in pr_data:
                continue
            timestamp = item.get("pull_request", {}).get("merged_at") if date_field == "merged" else item.get("closed_at")
            if not timestamp:
                timestamp = item.get("closed_at")
            if not timestamp:
                continue
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            week_start = parsed - timedelta(days=parsed.weekday())
            week_key = week_start.strftime("%Y-%m-%d")
            if week_key not in pr_data[repo]:
                pr_data[repo][week_key] = {"merged": 0, "closed": 0}
            pr_data[repo][week_key][result_field] += 1

            author = item.get("user", {}).get("login", "unknown")
            if author not in user_pr_data:
                user_pr_data[author] = {}
            if week_key not in user_pr_data[author]:
                user_pr_data[author][week_key] = {"merged": 0, "closed": 0}
            user_pr_data[author][week_key][result_field] += 1

    return pr_data, user_pr_data, warnings


def get_workflow_data(repos, since_date):
    """Get workflow run data per week per repo."""
    workflow_data = {}
    warnings: list[str] = []

    for repo in repos:
        page = 1
        try:
            while True:
                data = gh_api(
                    f"repos/perftool-incubator/{repo}/actions/runs?created=>={since_date}&per_page=100&page={page}"
                )
                if not isinstance(data, dict):
                    raise CommandError(f"GitHub returned invalid workflow data for {repo}")
                if not data.get("workflow_runs"):
                    break

                for run in data["workflow_runs"]:
                    if run["status"] != "completed":
                        continue

                    name = run["name"]
                    conclusion = run["conclusion"] or "unknown"
                    started = run.get("run_started_at") or run["created_at"]
                    ended = run["updated_at"]

                    dt_start = datetime.fromisoformat(started.replace("Z", "+00:00"))
                    dt_end = datetime.fromisoformat(ended.replace("Z", "+00:00"))
                    duration_min = (dt_end - dt_start).total_seconds() / 60

                    week_start = dt_start - timedelta(days=dt_start.weekday())
                    week_key = week_start.strftime("%Y-%m-%d")

                    if week_key not in workflow_data:
                        workflow_data[week_key] = {
                            "total": 0, "success": 0, "failure": 0, "other": 0,
                            "total_duration_min": 0, "by_name": {}
                        }

                    w = workflow_data[week_key]
                    w["total"] += 1
                    if conclusion == "success":
                        w["success"] += 1
                    elif conclusion == "failure":
                        w["failure"] += 1
                    else:
                        w["other"] += 1
                    w["total_duration_min"] += duration_min

                    if name not in w["by_name"]:
                        w["by_name"][name] = {"count": 0, "duration_min": 0}
                    w["by_name"][name]["count"] += 1
                    w["by_name"][name]["duration_min"] += duration_min

                if len(data["workflow_runs"]) < 100:
                    break
                page += 1
        except CommandError as exc:
            warnings.append(f"Workflow data failed for {repo}: {exc}")

    return workflow_data, warnings


def generate_html(all_data, pr_data, workflow_data, user_commit_data,
                  user_pr_data, weeks_back, output_file, warnings=None):
    """Generate HTML with all charts."""
    # --- Contributor stats charts ---
    all_timestamps = set()
    for repo_data in all_data.values():
        all_timestamps.update(repo_data.keys())

    if not all_timestamps:
        print("No contributor data found", file=sys.stderr)
        all_timestamps = set()

    all_timestamps = sorted(all_timestamps)
    if all_timestamps:
        cutoff = all_timestamps[-1] - (weeks_back * 7 * 24 * 3600)
        all_timestamps = [t for t in all_timestamps if t >= cutoff]

    contrib_labels = [datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")
                      for t in all_timestamps]

    active_repos = []
    for repo, weeks in sorted(all_data.items()):
        total = sum(
            weeks.get(t, {}).get("commits", 0) +
            weeks.get(t, {}).get("additions", 0) +
            weeks.get(t, {}).get("deletions", 0)
            for t in all_timestamps
        )
        if total > 0:
            active_repos.append(repo)

    colors = [
        "#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4",
        "#42d4f4", "#f032e6", "#bfef45", "#fabed4", "#469990",
        "#dcbeff", "#9A6324", "#fffac8", "#800000", "#aaffc3",
        "#808000", "#ffd8b1", "#000075", "#a9a9a9", "#000000",
        "#e6beff", "#1abc9c", "#e74c3c", "#3498db", "#2ecc71",
        "#9b59b6", "#f39c12", "#1abc9c", "#e67e22", "#2c3e50",
        "#16a085", "#c0392b", "#2980b9", "#8e44ad", "#27ae60",
        "#d35400", "#34495e", "#7f8c8d", "#95a5a6", "#bdc3c7",
    ]

    def build_datasets(metric):
        datasets = []
        for i, repo in enumerate(active_repos):
            color = colors[i % len(colors)]
            values = [all_data[repo].get(t, {}).get(metric, 0)
                      for t in all_timestamps]
            if sum(values) == 0:
                continue
            datasets.append({
                "label": repo,
                "data": values,
                "backgroundColor": color + "80",
                "borderColor": color,
                "borderWidth": 1,
                "fill": True,
                "pointRadius": 0,
            })
        return datasets

    def build_combined_datasets():
        datasets = []
        for i, repo in enumerate(active_repos):
            color = colors[i % len(colors)]
            values = [
                all_data[repo].get(t, {}).get("additions", 0) +
                all_data[repo].get(t, {}).get("deletions", 0)
                for t in all_timestamps
            ]
            if sum(values) == 0:
                continue
            datasets.append({
                "label": repo,
                "data": values,
                "backgroundColor": color + "80",
                "borderColor": color,
                "borderWidth": 1,
                "fill": True,
                "pointRadius": 0,
            })
        return datasets

    # --- PR chart data ---
    all_pr_weeks = set()
    for repo_weeks in pr_data.values():
        all_pr_weeks.update(repo_weeks.keys())
    pr_weeks_sorted = sorted(all_pr_weeks)

    pr_merged_by_repo = {}
    for repo, weeks in pr_data.items():
        values = [weeks.get(w, {}).get("merged", 0) for w in pr_weeks_sorted]
        if sum(values) > 0:
            pr_merged_by_repo[repo] = values

    pr_closed_total = [
        sum(pr_data[r].get(w, {}).get("closed", 0) for r in pr_data)
        for w in pr_weeks_sorted
    ]
    pr_merged_total = [
        sum(pr_data[r].get(w, {}).get("merged", 0) for r in pr_data)
        for w in pr_weeks_sorted
    ]

    # --- Workflow chart data ---
    wf_weeks_sorted = sorted(workflow_data.keys())

    wf_success = [workflow_data[w]["success"] for w in wf_weeks_sorted]
    wf_failure = [workflow_data[w]["failure"] for w in wf_weeks_sorted]
    wf_other = [workflow_data[w]["other"] for w in wf_weeks_sorted]
    wf_avg_duration = [
        round(workflow_data[w]["total_duration_min"] / workflow_data[w]["total"], 1)
        if workflow_data[w]["total"] > 0 else 0
        for w in wf_weeks_sorted
    ]
    wf_total_hours = [
        round(workflow_data[w]["total_duration_min"] / 60, 1)
        for w in wf_weeks_sorted
    ]

    # --- User stats data ---
    active_users_per_week = [
        sum(1 for author, weeks in user_commit_data.items()
            if weeks.get(t, {}).get("commits", 0) > 0)
        for t in all_timestamps
    ]

    user_totals = {}
    for author, weeks in user_commit_data.items():
        total_commits = sum(weeks.get(t, {}).get("commits", 0) for t in all_timestamps)
        total_additions = sum(weeks.get(t, {}).get("additions", 0) for t in all_timestamps)
        total_deletions = sum(weeks.get(t, {}).get("deletions", 0) for t in all_timestamps)
        if total_commits > 0 or total_additions > 0:
            user_totals[author] = {
                "commits": total_commits,
                "additions": total_additions,
                "deletions": total_deletions,
            }

    top_committers = sorted(user_totals.keys(),
                            key=lambda u: user_totals[u]["commits"],
                            reverse=True)[:15]

    user_pr_totals = {}
    for author, weeks in user_pr_data.items():
        total_merged = sum(w.get("merged", 0) for w in weeks.values())
        total_closed = sum(w.get("closed", 0) for w in weeks.values())
        if total_merged > 0 or total_closed > 0:
            user_pr_totals[author] = {"merged": total_merged, "closed": total_closed}

    top_pr_authors = sorted(user_pr_totals.keys(),
                            key=lambda u: user_pr_totals[u]["merged"],
                            reverse=True)[:15]

    all_user_pr_weeks = set()
    for weeks in user_pr_data.values():
        all_user_pr_weeks.update(weeks.keys())
    user_pr_weeks_sorted = sorted(all_user_pr_weeks)

    all_summary_users = sorted(
        set(list(user_totals.keys()) + list(user_pr_totals.keys()))
    )
    user_summary = []
    for user in all_summary_users:
        ct = user_totals.get(user, {})
        pt = user_pr_totals.get(user, {})
        commits = ct.get("commits", 0)
        additions = ct.get("additions", 0)
        deletions = ct.get("deletions", 0)
        prs_merged = pt.get("merged", 0)
        prs_closed = pt.get("closed", 0)
        if commits > 0 or additions > 0 or prs_merged > 0 or prs_closed > 0:
            user_summary.append({
                "user": user,
                "commits": commits,
                "additions": additions,
                "deletions": deletions,
                "prs_merged": prs_merged,
                "prs_closed": prs_closed,
            })
    user_summary.sort(key=lambda x: x["commits"], reverse=True)

    # --- Build all charts ---
    charts_config = []

    if contrib_labels:
        charts_config.extend([
            {
                "id": "commitsChart",
                "title": "Commits per Week",
                "labels": contrib_labels,
                "datasets": json.dumps(build_datasets("commits")),
                "stacked": "true",
            },
            {
                "id": "linesChart",
                "title": "Lines Changed (Additions + Deletions) per Week",
                "labels": contrib_labels,
                "datasets": json.dumps(build_combined_datasets()),
                "stacked": "true",
            },
            {
                "id": "addDelChart",
                "title": "Additions vs Deletions per Week (All Repos Combined)",
                "labels": contrib_labels,
                "datasets": json.dumps([
                    {
                        "label": "Additions",
                        "data": [sum(all_data[r].get(t, {}).get("additions", 0)
                                     for r in active_repos)
                                 for t in all_timestamps],
                        "backgroundColor": "#3cb44b80",
                        "borderColor": "#3cb44b",
                        "borderWidth": 1, "fill": True, "pointRadius": 0,
                    },
                    {
                        "label": "Deletions",
                        "data": [sum(all_data[r].get(t, {}).get("deletions", 0)
                                     for r in active_repos)
                                 for t in all_timestamps],
                        "backgroundColor": "#e6194b80",
                        "borderColor": "#e6194b",
                        "borderWidth": 1, "fill": True, "pointRadius": 0,
                    },
                ]),
                "stacked": "true",
            },
        ])

    if pr_weeks_sorted:
        pr_stacked_datasets = []
        for i, (repo, values) in enumerate(sorted(pr_merged_by_repo.items())):
            color = colors[i % len(colors)]
            pr_stacked_datasets.append({
                "label": repo,
                "data": values,
                "backgroundColor": color + "80",
                "borderColor": color,
                "borderWidth": 1, "fill": True, "pointRadius": 0,
            })

        charts_config.append({
            "id": "prMergedChart",
            "title": "PRs Merged per Week (by Repo)",
            "labels": pr_weeks_sorted,
            "datasets": json.dumps(pr_stacked_datasets),
            "stacked": "true",
        })

        charts_config.append({
            "id": "prSummaryChart",
            "title": "PRs Merged vs Closed (Not Merged) per Week",
            "labels": pr_weeks_sorted,
            "datasets": json.dumps([
                {
                    "label": "Merged",
                    "data": pr_merged_total,
                    "backgroundColor": "#3cb44b80",
                    "borderColor": "#3cb44b",
                    "borderWidth": 1, "fill": True, "pointRadius": 0,
                },
                {
                    "label": "Closed (not merged)",
                    "data": pr_closed_total,
                    "backgroundColor": "#e6194b80",
                    "borderColor": "#e6194b",
                    "borderWidth": 1, "fill": True, "pointRadius": 0,
                },
            ]),
            "stacked": "true",
        })

    if wf_weeks_sorted:
        charts_config.append({
            "id": "wfStatusChart",
            "title": "Workflow Runs per Week (by Status)",
            "labels": wf_weeks_sorted,
            "datasets": json.dumps([
                {
                    "label": "Success",
                    "data": wf_success,
                    "backgroundColor": "#3cb44b80",
                    "borderColor": "#3cb44b",
                    "borderWidth": 1, "fill": True, "pointRadius": 0,
                },
                {
                    "label": "Failure",
                    "data": wf_failure,
                    "backgroundColor": "#e6194b80",
                    "borderColor": "#e6194b",
                    "borderWidth": 1, "fill": True, "pointRadius": 0,
                },
                {
                    "label": "Other",
                    "data": wf_other,
                    "backgroundColor": "#a9a9a980",
                    "borderColor": "#a9a9a9",
                    "borderWidth": 1, "fill": True, "pointRadius": 0,
                },
            ]),
            "stacked": "true",
        })

        charts_config.append({
            "id": "wfAvgDurationChart",
            "title": "Average Workflow Duration per Week (minutes)",
            "labels": wf_weeks_sorted,
            "datasets": json.dumps([
                {
                    "label": "Avg Duration (min)",
                    "data": wf_avg_duration,
                    "backgroundColor": "#4363d880",
                    "borderColor": "#4363d8",
                    "borderWidth": 2, "fill": True, "pointRadius": 2,
                },
            ]),
            "stacked": "false",
        })

        charts_config.append({
            "id": "wfTotalDurationChart",
            "title": "Total Workflow Duration per Week (hours)",
            "labels": wf_weeks_sorted,
            "datasets": json.dumps([
                {
                    "label": "Total Duration (hours)",
                    "data": wf_total_hours,
                    "backgroundColor": "#f5823180",
                    "borderColor": "#f58231",
                    "borderWidth": 2, "fill": True, "pointRadius": 2,
                },
            ]),
            "stacked": "false",
        })

    # --- Contributor charts ---
    if contrib_labels:
        charts_config.append({
            "id": "activeUsersChart",
            "title": "Active Contributors per Week",
            "section": "Contributor Activity",
            "labels": contrib_labels,
            "datasets": json.dumps([{
                "label": "Active Contributors",
                "data": active_users_per_week,
                "backgroundColor": "#4363d880",
                "borderColor": "#4363d8",
                "borderWidth": 2, "fill": True, "pointRadius": 2,
            }]),
            "stacked": "false",
        })

    if contrib_labels and top_committers:
        user_commit_datasets = []
        for i, author in enumerate(top_committers):
            color = colors[i % len(colors)]
            values = [user_commit_data[author].get(t, {}).get("commits", 0)
                      for t in all_timestamps]
            user_commit_datasets.append({
                "label": author,
                "data": values,
                "backgroundColor": color + "80",
                "borderColor": color,
                "borderWidth": 1, "fill": True, "pointRadius": 0,
            })
        charts_config.append({
            "id": "userCommitsChart",
            "title": f"Commits per Week (Top {len(top_committers)} Contributors)",
            "labels": contrib_labels,
            "datasets": json.dumps(user_commit_datasets),
            "stacked": "true",
        })

    if user_pr_weeks_sorted and top_pr_authors:
        user_pr_datasets = []
        for i, author in enumerate(top_pr_authors):
            color = colors[i % len(colors)]
            values = [user_pr_data[author].get(w, {}).get("merged", 0)
                      for w in user_pr_weeks_sorted]
            user_pr_datasets.append({
                "label": author,
                "data": values,
                "backgroundColor": color + "80",
                "borderColor": color,
                "borderWidth": 1, "fill": True, "pointRadius": 0,
            })
        charts_config.append({
            "id": "userPrChart",
            "title": f"PRs Merged per Week (Top {len(top_pr_authors)} Contributors)",
            "labels": user_pr_weeks_sorted,
            "datasets": json.dumps(user_pr_datasets),
            "stacked": "true",
        })

    # --- Generate HTML ---
    html = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
    body { font-family: Arial, sans-serif; max-width: 1200px; margin: 20px auto; background: #fafafa; }
    .chart-container { background: white; border-radius: 8px; padding: 20px; margin-bottom: 30px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
    canvas { width: 100% !important; }
    .summary-table { width: 100%; border-collapse: collapse; }
    .summary-table th, .summary-table td { padding: 8px 12px; text-align: right; border-bottom: 1px solid #eee; }
    .summary-table th:first-child, .summary-table td:first-child { text-align: left; }
    .summary-table th { background: #f5f5f5; font-weight: 600; position: sticky; top: 0; }
    .summary-table tr:hover { background: #f9f9f9; }
    .summary-table tfoot td { font-weight: 600; border-top: 2px solid #ccc; }
</style>
</head>
<body>
"""
    html += f'<h1>Crucible Development Activity &mdash; Last {weeks_back} Weeks</h1>\n'
    html += f'<p>Generated {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}'
    html += f' &mdash; {len(active_repos)} active repos</p>\n'
    if warnings:
        html += '<div class="chart-container"><h3>Data Quality Warnings</h3><ul>\n'
        for warning in warnings:
            html += f'<li>{escape(warning)}</li>\n'
        html += '</ul></div>\n'

    for chart in charts_config:
        if "section" in chart:
            html += f'\n<h2 style="margin-top: 40px;">{chart["section"]}</h2>\n'
        html += f"""
<div class="chart-container">
<canvas id="{chart['id']}"></canvas>
</div>
"""

    if user_summary:
        html += '\n<div class="chart-container">\n'
        html += '<h3>Contributor Summary</h3>\n'
        html += '<table class="summary-table">\n<thead>\n'
        html += '<tr><th>Contributor</th><th>Commits</th><th>Additions</th>'
        html += '<th>Deletions</th><th>Net</th>'
        html += '<th>PRs Merged</th><th>PRs Closed</th></tr>\n'
        html += '</thead>\n<tbody>\n'
        total_commits = 0
        total_additions = 0
        total_deletions = 0
        total_prs_merged = 0
        total_prs_closed = 0
        for u in user_summary:
            net = u["additions"] - u["deletions"]
            net_str = f'+{net:,}' if net >= 0 else f'{net:,}'
            html += f'<tr><td>{escape(u["user"])}</td>'
            html += f'<td>{u["commits"]:,}</td>'
            html += f'<td>+{u["additions"]:,}</td>'
            html += f'<td>-{u["deletions"]:,}</td>'
            html += f'<td>{net_str}</td>'
            html += f'<td>{u["prs_merged"]}</td>'
            html += f'<td>{u["prs_closed"]}</td></tr>\n'
            total_commits += u["commits"]
            total_additions += u["additions"]
            total_deletions += u["deletions"]
            total_prs_merged += u["prs_merged"]
            total_prs_closed += u["prs_closed"]
        total_net = total_additions - total_deletions
        total_net_str = f'+{total_net:,}' if total_net >= 0 else f'{total_net:,}'
        html += '</tbody>\n<tfoot>\n'
        html += f'<tr><td>Total</td>'
        html += f'<td>{total_commits:,}</td>'
        html += f'<td>+{total_additions:,}</td>'
        html += f'<td>-{total_deletions:,}</td>'
        html += f'<td>{total_net_str}</td>'
        html += f'<td>{total_prs_merged}</td>'
        html += f'<td>{total_prs_closed}</td></tr>\n'
        html += '</tfoot>\n</table>\n</div>\n'

    html += "<script>\n"

    for chart in charts_config:
        extra_scales = chart.get("extra_scales", "")
        y_title = chart.get("y_title", "")
        y_title_config = f"title: {{ display: true, text: '{y_title}' }}," if y_title else ""

        html += f"""
new Chart(document.getElementById('{chart["id"]}'), {{
    type: 'line',
    data: {{
        labels: {json.dumps(chart["labels"])},
        datasets: {chart["datasets"]}
    }},
    options: {{
        responsive: true,
        plugins: {{
            title: {{ display: true, text: '{chart["title"]}', font: {{ size: 16 }} }},
            legend: {{ position: 'bottom', labels: {{ boxWidth: 12, font: {{ size: 10 }} }} }}
        }},
        scales: {{
            x: {{ ticks: {{ maxTicksLimit: 12 }} }},
            y: {{ stacked: {chart["stacked"]}, beginAtZero: true, {y_title_config} }},
            {extra_scales}
        }},
        interaction: {{ mode: 'index', intersect: false }}
    }}
}});
"""

    html += "</script>\n</body>\n</html>"

    with open(output_file, "w") as f:
        f.write(html)

    print(f"Report written to {output_file}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(
        description="Generate development activity charts for perftool-incubator"
    )
    parser.add_argument("--weeks", type=int, default=52,
                        help="Number of weeks to include (default: 52)")
    parser.add_argument("--output", type=str, default="/tmp/dev-activity.html",
                        help="Output HTML file path")
    args = parser.parse_args()
    if args.weeks < 1 or args.weeks > 520:
        parser.error("--weeks must be between 1 and 520")

    try:
        repos = get_repos()
    except (CommandError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    today = datetime.now(timezone.utc).date()
    since_date = today - timedelta(weeks=args.weeks)
    until_date = today
    warnings: list[str] = []

    # --- Contributor stats ---
    print(f"Fetching contributor stats for {len(repos)} repos...", file=sys.stderr)
    pending = []
    all_data = {}
    all_author_data = {}
    for i, repo in enumerate(repos):
        print(f"  [{i+1}/{len(repos)}] {repo}...", file=sys.stderr, end="")
        try:
            stats, author_stats = get_contributor_stats(repo)
        except CommandError as exc:
            print(f" error: {exc}", file=sys.stderr)
            warnings.append(f"Contributor statistics failed for {repo}: {exc}")
            continue
        if stats:
            all_data[repo] = stats
            all_author_data[repo] = author_stats
            print(f" {len(stats)} weeks", file=sys.stderr)
        else:
            pending.append(repo)
            print(" pending", file=sys.stderr)

    MAX_PENDING_RETRIES = 12
    attempt = 0
    while pending:
        if attempt >= MAX_PENDING_RETRIES:
            print(f"Giving up on {len(pending)} repos after {attempt} attempts: "
                  f"{', '.join(pending)}", file=sys.stderr)
            warnings.append(
                f"Contributor statistics were unavailable for {len(pending)} repositories: "
                f"{', '.join(pending)}"
            )
            break
        attempt += 1
        print(f"Waiting for {len(pending)} repos (attempt {attempt}/{MAX_PENDING_RETRIES})...",
              file=sys.stderr)
        time.sleep(5)
        still_pending = []
        for repo in pending:
            print(f"  {repo}...", file=sys.stderr, end="")
            try:
                stats, author_stats = get_contributor_stats(repo)
            except CommandError as exc:
                print(f" error: {exc}", file=sys.stderr)
                warnings.append(f"Contributor statistics failed for {repo}: {exc}")
                continue
            if stats:
                all_data[repo] = stats
                all_author_data[repo] = author_stats
                print(f" {len(stats)} weeks", file=sys.stderr)
            else:
                still_pending.append(repo)
                print(" pending", file=sys.stderr)
        pending = still_pending

    print(f"Got contributor data for {len(all_data)} repos", file=sys.stderr)

    # Aggregate per-user commit data across repos
    user_commit_data = {}
    for repo, author_stats in all_author_data.items():
        for author, weeks in author_stats.items():
            if author not in user_commit_data:
                user_commit_data[author] = {}
            for ts, counts in weeks.items():
                if ts not in user_commit_data[author]:
                    user_commit_data[author][ts] = {"commits": 0, "additions": 0, "deletions": 0}
                user_commit_data[author][ts]["commits"] += counts["commits"]
                user_commit_data[author][ts]["additions"] += counts["additions"]
                user_commit_data[author][ts]["deletions"] += counts["deletions"]

    # --- PR data ---
    print(f"Fetching PR data since {since_date}...", file=sys.stderr)
    pr_data, user_pr_data, pr_warnings = get_pr_data(set(repos), since_date, until_date)
    warnings.extend(pr_warnings)
    total_prs = sum(
        sum(w.get("merged", 0) + w.get("closed", 0) for w in repo_weeks.values())
        for repo_weeks in pr_data.values()
    )
    print(f"Got {total_prs} PRs", file=sys.stderr)

    # --- Workflow data ---
    print(f"Fetching workflow data for {len(repos)} repos...", file=sys.stderr)
    workflow_data, workflow_warnings = get_workflow_data(repos, since_date)
    warnings.extend(workflow_warnings)
    total_runs = sum(w["total"] for w in workflow_data.values())
    print(f"Got {total_runs} workflow runs", file=sys.stderr)

    # --- Generate ---
    generate_html(all_data, pr_data, workflow_data, user_commit_data,
                  user_pr_data, args.weeks, args.output, warnings)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
