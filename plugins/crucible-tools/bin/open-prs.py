#!/usr/bin/env python3
"""Show open pull requests in the perftool-incubator organization."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CommandError, gh_api, gh_search_issues, pipe_escape  # noqa: E402


def latest_review_state(reviews: list[dict[str, Any]]) -> dict[str, str]:
    latest: dict[str, str] = {}
    for review in reviews:
        user = review.get("user", {}).get("login", "unknown")
        state = review.get("state", "")
        if state == "DISMISSED":
            latest.pop(user, None)
        elif state in {"APPROVED", "CHANGES_REQUESTED"}:
            latest[user] = state
    return latest


def get_ci_status(repo: str, sha: str) -> str:
    data = gh_api(f"repos/perftool-incubator/{repo}/commits/{sha}/check-runs?per_page=100")
    checks = data.get("check_runs", []) if isinstance(data, dict) else []
    gates = [check for check in checks if check.get("name", "").endswith("-complete")]
    if not gates:
        return "no checks"
    conclusions = [check.get("conclusion") for check in gates]
    statuses = [check.get("status") for check in gates]
    if any(status != "completed" for status in statuses):
        return "CI running"
    if all(conclusion == "success" for conclusion in conclusions):
        return "CI passed"
    if any(conclusion == "failure" for conclusion in conclusions):
        failed = [gate["name"] for gate in gates if gate.get("conclusion") == "failure"]
        return f"CI failed ({len(failed)})"
    return "CI unclear"


def get_pr_reviews(repo: str, number: int) -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = gh_api(f"repos/perftool-incubator/{repo}/pulls/{number}/reviews?per_page=100&page={page}")
        if not isinstance(batch, list):
            raise CommandError(f"GitHub returned invalid review data for {repo}#{number}")
        reviews.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return reviews


def merge_status(
    mergeable_state: str,
    draft: bool,
    ci_status: str,
    reviews: dict[str, str],
) -> str:
    if draft:
        return "draft"
    approved = sum(state == "APPROVED" for state in reviews.values())
    changes_requested = sum(state == "CHANGES_REQUESTED" for state in reviews.values())
    if mergeable_state == "clean":
        return "ready"
    if mergeable_state == "dirty":
        return "conflicts"
    if mergeable_state == "behind":
        return "behind"
    if mergeable_state == "blocked":
        if "failed" in ci_status:
            return "blocked (CI failed)"
        if "running" in ci_status:
            return "blocked (CI running)"
        if ci_status == "CI passed" and changes_requested:
            return "blocked (changes requested)"
        if ci_status == "CI passed" and approved == 0:
            return "blocked (needs review)"
        return "blocked"
    if mergeable_state == "unstable":
        return "unstable"
    return mergeable_state


def collect_open_prs(author: str | None) -> tuple[list[dict[str, Any]], int, bool]:
    author_filter = f"+author:{author}" if author else ""
    query = f"org:perftool-incubator+type:pr+state:open{author_filter}"
    result = gh_search_issues(query, allow_truncated=True)
    pull_requests: list[dict[str, Any]] = []
    for item in result.items:
        repo = item["repository_url"].split("/")[-1]
        number = item["number"]
        pr_data = gh_api(f"repos/perftool-incubator/{repo}/pulls/{number}")
        if not isinstance(pr_data, dict):
            raise CommandError(f"GitHub returned invalid PR data for {repo}#{number}")
        sha = pr_data.get("head", {}).get("sha", "")
        reviews = get_pr_reviews(repo, number)
        review_state = latest_review_state(reviews)
        changes_requested = sum(state == "CHANGES_REQUESTED" for state in review_state.values())
        approved = sum(state == "APPROVED" for state in review_state.values())
        if changes_requested:
            review_status = "changes requested"
        elif approved:
            review_status = f"{approved} approved"
        else:
            review_status = "no reviews"
        ci_status = get_ci_status(repo, sha) if sha else "unknown"
        pull_requests.append(
            {
                "repo": repo,
                "number": number,
                "title": item.get("title", ""),
                "url": item.get("html_url", ""),
                "created": item.get("created_at", "")[:10],
                "author": item.get("user", {}).get("login", "unknown"),
                "draft": bool(pr_data.get("draft", False)),
                "merge_status": merge_status(
                    pr_data.get("mergeable_state", "unknown"),
                    bool(pr_data.get("draft", False)),
                    ci_status,
                    review_state,
                ),
                "review_status": review_status,
            }
        )
    return pull_requests, result.total_count, result.truncated


def output_raw(pull_requests: list[dict[str, Any]]) -> None:
    fields = ("repo", "number", "title", "url", "created", "author", "draft", "merge_status", "review_status")
    for pull_request in pull_requests:
        values = [pipe_escape(pull_request[field]) for field in fields]
        print(f"PR|{'|'.join(values)}")


def output_json(pull_requests: list[dict[str, Any]], total_count: int, truncated: bool) -> None:
    print(json.dumps({"total_count": total_count, "truncated": truncated, "pull_requests": pull_requests}, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author", help="Filter to a specific GitHub user")
    parser.add_argument("--format", choices=("raw", "json"), default="raw", help="Output format")
    args = parser.parse_args()
    try:
        pull_requests, total_count, truncated = collect_open_prs(args.author)
    except CommandError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if truncated:
        print(
            f"WARNING: GitHub returned {total_count} open PRs; output is limited to the first 1,000",
            file=sys.stderr,
        )
    if not pull_requests:
        if args.format == "json":
            output_json([], total_count, truncated)
        else:
            print("No open PRs")
        return 0
    if args.format == "json":
        output_json(pull_requests, total_count, truncated)
    else:
        output_raw(pull_requests)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
