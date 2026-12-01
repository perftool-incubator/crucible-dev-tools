#!/usr/bin/env python3
"""Shared helpers for Crucible development tools."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Iterable, Sequence


DEFAULT_CRUCIBLE_HOME = Path("/opt/crucible")


class CommandError(RuntimeError):
    """A subprocess failed or returned unusable output."""


class SearchResultLimitError(RuntimeError):
    """A GitHub Search query exceeded the 1,000-result API ceiling."""


@dataclass(frozen=True)
class SearchResult:
    items: list[dict]
    total_count: int
    truncated: bool = False


def resolve_crucible_home() -> Path:
    return Path(os.environ.get("CRUCIBLE_HOME", str(DEFAULT_CRUCIBLE_HOME))).expanduser().resolve()


def load_repo_entries(crucible_home: Path | None = None) -> list[dict]:
    home = crucible_home or resolve_crucible_home()
    config_path = home / "config" / "repos.json"
    if not config_path.is_file():
        raise FileNotFoundError(f"Crucible repository configuration not found: {config_path}")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CommandError(f"Unable to read {config_path}: {exc}") from exc
    if not isinstance(config, dict):
        raise CommandError("Crucible repository configuration must be a JSON object")
    entries: list[dict] = []
    for section in ("official", "unofficial"):
        values = config.get(section, [])
        if not isinstance(values, list):
            raise CommandError(f"Crucible repository configuration {section} section must be an array")
        entries.extend(values)
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise CommandError(f"Crucible repository entry {index} must be an object")
    return entries


def parse_repo_url(url: str) -> tuple[str, str] | tuple[None, None]:
    url = url.rstrip("/")
    match = re.match(r"git@github\.com:([^/]+)/(.+?)(?:\.git)?$", url)
    if match:
        return match.group(1), match.group(2)
    match = re.match(r"https?://github\.com/([^/]+)/(.+?)(?:\.git)?$", url)
    if match:
        return match.group(1), match.group(2)
    return None, None


def load_github_repos(crucible_home: Path | None = None) -> list[tuple[str, str, str]]:
    repos: list[tuple[str, str, str]] = []
    for entry in load_repo_entries(crucible_home):
        name = entry.get("name")
        repository = entry.get("repository")
        if not isinstance(name, str) or not name:
            raise CommandError("Every Crucible repository entry must have a non-empty name")
        if not isinstance(repository, str):
            raise CommandError(f"Repository entry {name!r} must have a repository URL")
        org, github_name = parse_repo_url(repository)
        if not org or not github_name:
            raise CommandError(f"Repository entry {name!r} has an invalid GitHub URL: {repository}")
        repos.append((name, org, github_name))
    return repos


def run_command(args: Sequence[str], timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"Command timed out after {timeout}s: {' '.join(args)}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise CommandError(f"Command failed: {' '.join(args)}: {detail}")
    return result


def gh_api(endpoint: str, retries: int = 0, timeout: int = 60) -> dict | list | None:
    """Call GitHub through gh, retrying GitHub 202 statistics computations."""
    for attempt in range(retries + 1):
        result = run_command(["gh", "api", endpoint, "--include"], timeout=timeout)
        normalized = result.stdout.replace("\r\n", "\n")
        parts = normalized.split("\n\n", 1)
        headers = parts[0]
        body = parts[1] if len(parts) == 2 else ""
        if "HTTP/2 202" in headers or "202 Accepted" in headers:
            if attempt < retries:
                time.sleep(2)
                continue
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise CommandError(f"GitHub API returned invalid JSON for {endpoint}: {exc}") from exc
    return None


def gh_search_issues(
    query: str,
    per_page: int = 100,
    allow_truncated: bool = False,
    timeout: int = 60,
) -> SearchResult:
    """Paginate a GitHub issue/PR search and expose truncation explicitly."""
    endpoint = f"search/issues?q={query}&per_page={per_page}&page=1"
    data = gh_api(endpoint, timeout=timeout)
    if not isinstance(data, dict):
        raise CommandError(f"GitHub search returned an invalid response for {query}")
    total_count = int(data.get("total_count", 0))
    if total_count > 1000 and not allow_truncated:
        raise SearchResultLimitError(f"GitHub search returned {total_count} results; ceiling is 1,000")
    max_items = min(total_count, 1000) if allow_truncated else total_count
    items = list(data.get("items", []))
    page = 2
    while len(items) < max_items:
        endpoint = f"search/issues?q={query}&per_page={per_page}&page={page}"
        data = gh_api(endpoint, timeout=timeout)
        if not isinstance(data, dict):
            raise CommandError(f"GitHub search page {page} returned an invalid response for {query}")
        batch = data.get("items", [])
        if not batch:
            break
        items.extend(batch)
        if len(batch) < per_page:
            break
        page += 1
    return SearchResult(
        items=items[:max_items],
        total_count=total_count,
        truncated=total_count > len(items[:max_items]),
    )


def pipe_escape(value: object) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def dedupe_by_node_id(items: Iterable[dict]) -> list[dict]:
    deduped: list[dict] = []
    seen: set[str] = set()
    for item in items:
        node_id = item.get("node_id")
        if node_id in seen:
            continue
        seen.add(node_id)
        deduped.append(item)
    return deduped
