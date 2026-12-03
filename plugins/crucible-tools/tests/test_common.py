#!/usr/bin/env python3
"""Unit tests for shared Crucible development-tool helpers."""

from __future__ import annotations

import os
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))

import common  # noqa: E402


class CommonUtilityTests(unittest.TestCase):
    def test_resolve_crucible_home_uses_environment(self):
        previous = os.environ.get("CRUCIBLE_HOME")
        os.environ["CRUCIBLE_HOME"] = "/tmp/crucible-test"
        try:
            self.assertEqual(common.resolve_crucible_home(), Path("/tmp/crucible-test"))
        finally:
            if previous is None:
                os.environ.pop("CRUCIBLE_HOME", None)
            else:
                os.environ["CRUCIBLE_HOME"] = previous

    def test_pipe_escape_escapes_backslash_and_pipe(self):
        self.assertEqual(
            common.pipe_escape("first\nsecond\rthird|fourth\\fifth"),
            "first\\nsecond\\rthird\\|fourth\\\\fifth",
        )

    def test_dedupe_by_node_id_removes_duplicates(self):
        first = {"node_id": "one", "value": 1}
        duplicate = {"node_id": "one", "value": 2}
        second = {"node_id": "two", "value": 3}
        self.assertEqual(common.dedupe_by_node_id([first, duplicate, second]), [first, second])

    def test_parse_repo_url_normalizes_trailing_slashes(self):
        urls = (
            "https://github.com/org/example",
            "https://github.com/org/example/",
            "https://github.com/org/example.git",
            "https://github.com/org/example.git/",
            "git@github.com:org/example.git/",
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(common.parse_repo_url(url), ("org", "example"))

    def test_load_repo_entries_rejects_non_array_section(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            crucible_home = Path(temporary_directory)
            config_directory = crucible_home / "config"
            config_directory.mkdir()
            (config_directory / "repos.json").write_text(
                json.dumps({"official": {"name": "crucible"}, "unofficial": []}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(common.CommandError, "official section must be an array"):
                common.load_repo_entries(crucible_home)

    def test_gh_search_issues_paginates_until_total_count(self):
        page_one = {"total_count": 150, "items": [{"node_id": str(i)} for i in range(100)]}
        page_two = {"total_count": 150, "items": [{"node_id": str(i)} for i in range(100, 150)]}
        with patch.object(common, "gh_api", side_effect=[page_one, page_two]) as gh_api_mock:
            result = common.gh_search_issues("org:perftool-incubator+type:pr")
        self.assertEqual(result.total_count, 150)
        self.assertEqual(len(result.items), 150)
        self.assertFalse(result.truncated)
        self.assertEqual(gh_api_mock.call_count, 2)

    def test_gh_search_issues_reports_truncation_when_allowed(self):
        pages = []
        for page_number in range(10):
            page_items = []
            for item_number in range(100):
                page_items.append({"node_id": f"{page_number}-{item_number}"})
            pages.append({"total_count": 1500, "items": page_items})
        with patch.object(common, "gh_api", side_effect=pages):
            result = common.gh_search_issues("org:perftool-incubator+type:pr", allow_truncated=True)
        self.assertEqual(result.total_count, 1500)
        self.assertTrue(result.truncated)
        self.assertEqual(len(result.items), 1000)


if __name__ == "__main__":
    unittest.main()
