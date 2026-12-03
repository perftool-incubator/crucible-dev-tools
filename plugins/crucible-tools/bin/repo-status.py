#!/usr/bin/env python3
"""Show local Git status for all configured Crucible repositories."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CommandError, load_repo_entries, pipe_escape, resolve_crucible_home, run_command  # noqa: E402


TYPE_MAP = {
    "primary": ".",
    "core": "subprojects/core",
    "benchmark": "subprojects/benchmarks",
    "tool": "subprojects/tools",
    "doc": "subprojects/docs",
    "userenvs": "subprojects/userenvs",
}


def repo_path(entry: dict[str, Any], crucible_home: Path) -> Path:
    repo_type = entry.get("type", "")
    if repo_type == "primary":
        return crucible_home
    base = TYPE_MAP.get(repo_type)
    if base is None:
        raise CommandError(f"Unknown repository type {repo_type!r} for {entry.get('name', '<unknown>')}")
    return crucible_home / base / entry["name"]


def classify_status_lines(lines: list[str]) -> str:
    counts = {"modified": 0, "deleted": 0, "renamed": 0, "untracked": 0}
    for line in lines:
        if "__pycache__" in line or line.endswith(".pyc"):
            continue
        code = line[:2]
        if code == "??":
            counts["untracked"] += 1
        elif "D" in code:
            counts["deleted"] += 1
        elif "R" in code:
            counts["renamed"] += 1
        elif code.strip():
            counts["modified"] += 1
    parts = []
    if counts["modified"]:
        parts.append(f"{counts['modified']}M")
    if counts["deleted"]:
        parts.append(f"{counts['deleted']}D")
    if counts["renamed"]:
        parts.append(f"{counts['renamed']}R")
    if counts["untracked"]:
        parts.append(f"{counts['untracked']}??")
    return ", ".join(parts) if parts else "(clean)"


def get_ahead_behind(path: Path) -> tuple[str, str]:
    try:
        result = run_command(["git", "-C", str(path), "rev-list", "--left-right", "--count", "HEAD...@{upstream}"])
        ahead, behind = result.stdout.strip().split()
        return ahead, behind
    except CommandError:
        return "", ""


def count_is_nonzero(value: str) -> bool:
    return value not in ("", "0")


def get_repo_status(entry: dict[str, Any], crucible_home: Path) -> dict[str, Any]:
    name = entry["name"]
    repo_type = entry.get("type", "unknown")
    default_branch = entry.get("primary-branch", "master")
    try:
        path = repo_path(entry, crucible_home)
        if not path.is_dir():
            return {"repo": name, "type": repo_type, "error": "not found"}
        branch_result = run_command(["git", "-C", str(path), "branch", "--show-current"])
        branch = branch_result.stdout.strip()
        if not branch:
            head = run_command(["git", "-C", str(path), "rev-parse", "--short", "HEAD"]).stdout.strip()
            branch = f"(detached HEAD {head})"
        branches_result = run_command(
            ["git", "-C", str(path), "for-each-ref", "refs/heads", "--format=%(refname:short)"]
        )
        all_branches = [line.strip() for line in branches_result.stdout.splitlines() if line.strip()]
        current_branch = branch if not branch.startswith("(detached HEAD") else ""
        other_branches = [candidate for candidate in all_branches if candidate != current_branch]
        status_result = run_command(["git", "-C", str(path), "status", "--porcelain=v1", "-uall"])
        status_lines = status_result.stdout.splitlines()
        status = classify_status_lines(status_lines)
        ahead, behind = get_ahead_behind(path)
        noteworthy = (
            status != "(clean)"
            or branch != default_branch
            or bool(other_branches)
            or count_is_nonzero(ahead)
            or count_is_nonzero(behind)
        )
        return {
            "repo": name,
            "type": repo_type,
            "branch": branch,
            "status": status,
            "ahead": ahead,
            "behind": behind,
            "other_branches": ", ".join(other_branches),
            "noteworthy": noteworthy,
        }
    except CommandError as exc:
        return {"repo": name, "type": repo_type, "error": str(exc)}


def format_repo_row(status: dict[str, Any]) -> str:
    if "error" in status:
        return "|".join(pipe_escape(value) for value in (status["repo"], status["type"], status["error"]))
    return "|".join(
        pipe_escape(value)
        for value in (
            status["repo"],
            status["type"],
            status["branch"],
            status["status"],
            status["ahead"],
            status["behind"],
            status["other_branches"],
        )
    )


def output_raw(statuses: list[dict[str, Any]]) -> None:
    for status in statuses:
        if status.get("error") or status.get("noteworthy"):
            prefix = "REPO_ERROR" if status.get("error") else "REPO"
            print(f"{prefix}|{format_repo_row(status)}")


def output_json(statuses: list[dict[str, Any]]) -> None:
    print(json.dumps(statuses, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="Comma-separated repository names to include")
    parser.add_argument("--format", choices=("raw", "json"), default="raw", help="Output format")
    args = parser.parse_args()
    crucible_home = resolve_crucible_home()
    try:
        entries = load_repo_entries(crucible_home)
    except (CommandError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.repo:
        wanted = {name.strip() for name in args.repo.split(",") if name.strip()}
        known = {entry["name"] for entry in entries}
        unknown = sorted(wanted - known)
        if unknown:
            print(f"ERROR: Unknown repositories: {', '.join(unknown)}", file=sys.stderr)
            return 2
        entries = [entry for entry in entries if entry["name"] in wanted]
    statuses = [get_repo_status(entry, crucible_home) for entry in entries]
    if args.format == "json":
        output_json(statuses)
    else:
        output_raw(statuses)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
