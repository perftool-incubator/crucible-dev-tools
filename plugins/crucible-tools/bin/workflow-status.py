#!/usr/bin/env python3
"""Show active CI workflow runs across configured Crucible repositories."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CommandError, gh_api, load_github_repos, pipe_escape  # noqa: E402


RUNNER_TAGS = ["aws-cloud-1"]


def runner_label_matches(labels: str, tag: str) -> bool:
    return tag in {label.strip() for label in labels.split(",") if label.strip()}


def get_runner_summary(org: str) -> list[dict[str, Any]]:
    all_runners = []
    page = 1
    while True:
        raw = gh_api(f"orgs/{org}/actions/runners?per_page=100&page={page}")
        if not isinstance(raw, dict):
            raise CommandError(f"GitHub returned invalid runner data for {org}")
        batch = raw.get("runners", [])
        all_runners.extend(batch)
        total_count = int(raw.get("total_count", len(all_runners)))
        if len(batch) < 100 or len(all_runners) >= total_count:
            break
        page += 1
    summaries = []
    for tag in RUNNER_TAGS:
        total = online = busy = idle = offline = 0
        for runner in all_runners:
            labels = ",".join(label.get("name", "") for label in runner.get("labels", []))
            if not runner_label_matches(labels, tag):
                continue
            total += 1
            if runner.get("status") == "online":
                online += 1
                if runner.get("busy"):
                    busy += 1
                else:
                    idle += 1
            else:
                offline += 1
        summaries.append(
            {
                "tag": tag,
                "total": total,
                "online": online,
                "busy": busy,
                "idle": idle,
                "offline": offline,
            }
        )
    return summaries


def get_active_runs(org: str, repo: str) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for status in ("in_progress", "queued"):
        page = 1
        while True:
            data = gh_api(
                f"repos/{org}/{repo}/actions/runs?status={status}&per_page=100&page={page}"
            )
            if not isinstance(data, dict):
                raise CommandError(f"GitHub returned invalid workflow-run data for {org}/{repo}")
            batch = data.get("workflow_runs", [])
            for run in batch:
                pr_url = ""
                pr_url_error = ""
                pull_requests = run.get("pull_requests") or []
                if pull_requests:
                    pr_url = f"https://github.com/{org}/{repo}/pull/{pull_requests[0]['number']}"
                elif run.get("event") in {"pull_request", "pull_request_target"}:
                    branch = run.get("head_branch", "")
                    if branch:
                        try:
                            pr_data = gh_api(
                                f"repos/{org}/{repo}/pulls?head={org}:{branch}&state=open&per_page=1"
                            )
                        except CommandError as exc:
                            pr_url_error = (
                                f"PR lookup failed for {org}/{repo} run {run['id']}: {exc}"
                            )
                        else:
                            if isinstance(pr_data, list) and pr_data:
                                pr_url = pr_data[0].get("html_url", "")
                runs.append(
                    {
                        "id": run["id"],
                        "name": run.get("name", ""),
                        "branch": run.get("head_branch", ""),
                        "attempt": run.get("run_attempt", 1),
                        "created": run.get("created_at", ""),
                        "status": run.get("status", ""),
                        "url": run.get("html_url", ""),
                        "pr_url": pr_url,
                        **({"pr_url_error": pr_url_error} if pr_url_error else {}),
                    }
                )
            if len(batch) < 100:
                break
            page += 1
    return runs


def empty_job_counts() -> dict[str, int]:
    return {
        "total": 0,
        "success": 0,
        "failure": 0,
        "in_progress": 0,
        "queued": 0,
        "skipped": 0,
        "cancelled": 0,
    }


def get_job_counts(org: str, repo: str, run_id: int, attempt: int = 1) -> dict[str, int]:
    counts = empty_job_counts()
    if attempt > 1:
        jobs_base = f"repos/{org}/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs"
    else:
        jobs_base = f"repos/{org}/{repo}/actions/runs/{run_id}/jobs?filter=latest"
    separator = "&" if "?" in jobs_base else "?"
    first_page = gh_api(f"{jobs_base}{separator}per_page=1")
    if not isinstance(first_page, dict):
        raise CommandError(f"GitHub returned invalid job data for run {run_id}")
    total = int(first_page.get("total_count", 0))
    if total == 0:
        return counts
    pages = (total + 99) // 100
    for page in range(1, pages + 1):
        data = gh_api(f"{jobs_base}{separator}per_page=100&page={page}")
        if not isinstance(data, dict):
            raise CommandError(f"GitHub returned invalid job page {page} for run {run_id}")
        for job in data.get("jobs", []):
            counts["total"] += 1
            status = job.get("status", "")
            conclusion = job.get("conclusion") or "pending"
            if status == "completed":
                if conclusion == "success":
                    counts["success"] += 1
                elif conclusion == "failure":
                    counts["failure"] += 1
                elif conclusion == "skipped":
                    counts["skipped"] += 1
                elif conclusion == "cancelled":
                    counts["cancelled"] += 1
            elif status == "in_progress":
                counts["in_progress"] += 1
            elif status in {"queued", "waiting"}:
                counts["queued"] += 1
    return counts


def collect_data(
    crucible_repos: list[tuple[str, str, str]],
    include_runners: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, int]], dict[str, int], list[str]]:
    runners: list[dict[str, Any]] = []
    errors: list[str] = []
    if include_runners:
        orgs = sorted({repo[1] for repo in crucible_repos})
        for org in orgs:
            try:
                runners.extend(get_runner_summary(org))
            except CommandError as exc:
                errors.append(str(exc))
    all_runs: list[dict[str, Any]] = []
    repo_agg: dict[str, dict[str, int]] = {}
    org_totals: dict[str, int] = {
        "workflows": 0,
        "total": 0,
        "success": 0,
        "failure": 0,
        "in_progress": 0,
        "queued": 0,
        "skipped": 0,
        "cancelled": 0,
    }
    for index, (name, org, github_repo) in enumerate(crucible_repos, start=1):
        print(f"Scanning [{index}/{len(crucible_repos)}] {name}...", file=sys.stderr)
        try:
            runs = get_active_runs(org, github_repo)
        except CommandError as exc:
            errors.append(str(exc))
            continue
        for run in runs:
            run["repo"] = name
            if run.get("pr_url_error"):
                errors.append(run["pr_url_error"])
            try:
                run["counts"] = get_job_counts(org, github_repo, run["id"], run["attempt"])
            except CommandError as exc:
                run["counts"] = empty_job_counts()
                run["counts_error"] = str(exc)
                errors.append(str(exc))
            all_runs.append(run)
    for run in all_runs:
        repo = run["repo"]
        if repo not in repo_agg:
            repo_agg[repo] = {
                "workflows": 0,
                "total": 0,
                "success": 0,
                "failure": 0,
                "in_progress": 0,
                "queued": 0,
                "skipped": 0,
                "cancelled": 0,
            }
        repo_agg[repo]["workflows"] += 1
        for key in org_totals:
            if key == "workflows":
                continue
            repo_agg[repo][key] += run["counts"][key]
            org_totals[key] += run["counts"][key]
        org_totals["workflows"] += 1
    return runners, all_runs, repo_agg, org_totals, errors


def output_raw(
    runners: list[dict[str, Any]],
    all_runs: list[dict[str, Any]],
    repo_agg: dict[str, dict[str, int]],
    org_totals: dict[str, int],
    errors: list[str],
) -> None:
    for error in errors:
        print(f"API_ERROR|{pipe_escape(error)}")
    for runner in runners:
        print(
            f"RUNNER|{runner['tag']}|{runner['total']}|{runner['online']}|"
            f"{runner['busy']}|{runner['idle']}|{runner['offline']}"
        )
    if not all_runs:
        print("NO_RUNS")
        return
    for repo in sorted(repo_agg):
        aggregate = repo_agg[repo]
        print(
            f"REPO_SUMMARY|{pipe_escape(repo)}|{aggregate['workflows']}|{aggregate['total']}|"
            f"{aggregate['success']}|{aggregate['failure']}|{aggregate['in_progress']}|"
            f"{aggregate['queued']}|{aggregate['skipped']}|{aggregate['cancelled']}"
        )
    print(
        f"ORG_TOTAL|{org_totals['workflows']}|{org_totals['total']}|{org_totals['success']}|"
        f"{org_totals['failure']}|{org_totals['in_progress']}|{org_totals['queued']}|"
        f"{org_totals['skipped']}|{org_totals['cancelled']}"
    )
    for run in all_runs:
        counts = run["counts"]
        print(
            f"RUN|{pipe_escape(run['repo'])}|{run['id']}|{pipe_escape(run['name'])}|"
            f"{pipe_escape(run['branch'])}|{run['attempt']}|{run['status']}|{run['created']}|"
            f"{run['url']}|{run['pr_url']}|{counts['total']}|{counts['success']}|"
            f"{counts['failure']}|{counts['in_progress']}|{counts['queued']}|"
            f"{counts['skipped']}|{counts['cancelled']}"
        )
        if "counts_error" in run:
            print(f"RUN_COUNT_ERROR|{pipe_escape(run['repo'])}|{run['id']}|{pipe_escape(run['counts_error'])}")


def output_json(
    runners: list[dict[str, Any]],
    all_runs: list[dict[str, Any]],
    repo_agg: dict[str, dict[str, int]],
    org_totals: dict[str, int],
    errors: list[str],
) -> None:
    print(
        json.dumps(
            {
                "runners": runners,
                "runs": all_runs,
                "repo_summary": repo_agg,
                "org_total": org_totals,
                "errors": errors,
            },
            indent=2,
        )
    )


def output_pretty(
    runners: list[dict[str, Any]],
    all_runs: list[dict[str, Any]],
    repo_agg: dict[str, dict[str, int]],
    org_totals: dict[str, int],
    errors: list[str],
) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"Summary @ {now}")
    for error in errors:
        print(f"API error: {error}")
    for runner in runners:
        print(
            f"Self-hosted runners [{runner['tag']}]: {runner['total']} total, "
            f"{runner['online']} online ({runner['busy']} busy, {runner['idle']} idle), "
            f"{runner['offline']} offline"
        )
    if runners:
        print("GitHub-hosted runners [ubuntu-latest]: on-demand")
    if not all_runs:
        print("No active workflow runs found.")
        return
    columns = ("Repository", "Workflows", "Total", "Success", "Failure", "In Progress", "Queued", "Skipped", "Cancelled")
    print("\t".join(columns))
    for repo in sorted(repo_agg):
        aggregate = repo_agg[repo]
        print(
            "\t".join(
                (
                    repo,
                    str(aggregate["workflows"]),
                    str(aggregate["total"]),
                    str(aggregate["success"]),
                    str(aggregate["failure"]),
                    str(aggregate["in_progress"]),
                    str(aggregate["queued"]),
                    str(aggregate["skipped"]),
                    str(aggregate["cancelled"]),
                )
            )
        )
    print(
        "\t".join(
            (
                "TOTAL",
                str(org_totals["workflows"]),
                str(org_totals["total"]),
                str(org_totals["success"]),
                str(org_totals["failure"]),
                str(org_totals["in_progress"]),
                str(org_totals["queued"]),
                str(org_totals["skipped"]),
                str(org_totals["cancelled"]),
            )
        )
    )
    for run in all_runs:
        counts = run["counts"]
        print(
            f"{run['repo']} | {run['name']} | {run['branch']} (attempt {run['attempt']}) | "
            f"{run['status']} | {run['created']} | {run['url']}"
        )
        if run["pr_url"]:
            print(f"PR: {run['pr_url']}")
        if "counts_error" in run:
            print(f"Job counts unavailable: {run['counts_error']}")
        job_summary = (
            f"Jobs: {counts['total']} total, {counts['success']} success, {counts['failure']} failure, "
            f"{counts['in_progress']} in progress, {counts['queued']} queued"
        )
        if counts["skipped"]:
            job_summary += f", {counts['skipped']} skipped"
        if counts["cancelled"]:
            job_summary += f", {counts['cancelled']} cancelled"
        print(job_summary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="Comma-separated Crucible repository names to check")
    parser.add_argument("--no-runners", action="store_true", help="Skip runner summary")
    parser.add_argument("--format", choices=("raw", "json", "pretty"), default="raw", help="Output format")
    args = parser.parse_args()
    try:
        crucible_repos = load_github_repos()
    except (CommandError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.repo:
        wanted = {name.strip() for name in args.repo.split(",") if name.strip()}
        known = {repo[0] for repo in crucible_repos}
        unknown = sorted(wanted - known)
        if unknown:
            print(f"ERROR: Unknown repositories: {', '.join(unknown)}", file=sys.stderr)
            return 2
        crucible_repos = [repo for repo in crucible_repos if repo[0] in wanted]
    runners, all_runs, repo_agg, org_totals, errors = collect_data(crucible_repos, not args.no_runners)
    if args.format == "json":
        output_json(runners, all_runs, repo_agg, org_totals, errors)
    elif args.format == "pretty":
        output_pretty(runners, all_runs, repo_agg, org_totals, errors)
    else:
        output_raw(runners, all_runs, repo_agg, org_totals, errors)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
