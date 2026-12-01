#!/usr/bin/env python3
"""Regression tests for executable instructions in skill documents."""

from __future__ import annotations

from pathlib import Path
import re
import unittest


SKILL_DIR = Path(__file__).resolve().parents[1] / "skills"


def read_skill(name: str) -> str:
    return (SKILL_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def code_blocks(text: str) -> list[str]:
    return re.findall(r"^[ \t]*```(?:bash)?\n(.*?)^[ \t]*```", text, flags=re.DOTALL | re.MULTILINE)


def untagged_code_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] | None = None
    in_tagged_block = False
    for line in text.splitlines():
        fence = line.strip()
        if fence == "```bash":
            in_tagged_block = True
        elif fence == "```":
            if in_tagged_block:
                in_tagged_block = False
            elif current is None:
                current = []
            else:
                blocks.append("\n".join(current))
                current = None
        elif current is not None:
            current.append(line)
    return blocks


class SkillDocumentTests(unittest.TestCase):
    def test_pending_work_avoids_stale_jira_keys(self):
        text = read_skill("pending-work")
        self.assertNotIn("PERFNFV-426", text)
        self.assertIn("<audit_epic_keys>", text)

    def test_pending_work_jira_fences_contain_only_jql_examples(self):
        blocks = untagged_code_blocks(read_skill("pending-work"))
        self.assertTrue(blocks)
        for block in blocks:
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("jql:"))

    def test_pending_work_both_issue_scope_uses_search_union(self):
        text = read_skill("pending-work")
        self.assertIn("Both: `assignee:<target_gh_user>` and `author:<target_gh_user>`", text)
        self.assertIn("two separate queries", text)
        self.assertIn("deduplicate the combined results by `node_id`", text)
        self.assertIn("do not combine both qualifiers in a single query", text)

    def test_workflow_status_documents_json_fields(self):
        text = read_skill("workflow-status")
        for stale_marker in ("REPO_SUMMARY", "ORG_TOTAL", "RUN rows", "NO_RUNS"):
            self.assertNotIn(stale_marker, text)
        for json_field in ("repo_summary", "org_total", "runs"):
            self.assertIn(json_field, text)
        self.assertIn("counts_error", text)
        self.assertIn("Job counts unavailable", text)

    def test_new_repo_uses_dynamic_actor_placeholders(self):
        text = read_skill("new-repo")
        self.assertNotIn("20646239", text)
        self.assertNotIn("962037", text)
        self.assertIn("<bypass_admin_team_id>", text)
        self.assertIn("<crucible_ci_app_id>", text)

    def test_debug_log_accepts_multi_unit_relative_ranges(self):
        self.assertIn("[1-9][0-9]*[hdw]", read_skill("debug-log"))

    def test_activity_summary_jira_bounds_and_resolution_window_are_explicit(self):
        text = read_skill("activity-summary")
        self.assertIn("${jira_until}", text)
        self.assertIn("${jira_since}", text)
        self.assertIn("same instants as `${since}` and `${until}`", text)
        self.assertIn("resolutiondate", text)
        self.assertIn("resolved", text)
        self.assertIn("${jira_since}..${jira_until}", text)
        self.assertNotIn('updated <= \\"${until_date}\\"', text)
        field_range = (
            '((created >= \\"${jira_since}\\" AND created <= \\"${jira_until}\\") '
            'OR (updated >= \\"${jira_since}\\" AND updated <= \\"${jira_until}\\"))'
        )
        self.assertEqual(text.count(field_range), 2)
        self.assertNotIn('(created >= \\"${jira_since}\\" OR updated >= \\"${jira_since}\\") AND updated <=', text)

    def test_dev_activity_instruction_numbers_are_sequential(self):
        numbers = re.findall(r"^(\d+)\. ", read_skill("dev-activity"), flags=re.MULTILINE)
        self.assertEqual(numbers, ["1", "2", "3", "4", "5"])

    def test_architecture_review_derives_repository_paths(self):
        text = read_skill("architecture-review")
        prompt = re.search(r"Agent prompt template\..*?```\n(.*?)```", text, flags=re.DOTALL)
        self.assertIsNotNone(prompt)
        assert prompt is not None
        self.assertIn("<discovered repository name> (<type>): <resolved path>", prompt.group(1))
        self.assertNotIn("subprojects/core/rickshaw/", prompt.group(1))
        for path_mapping in (
            "`primary` → `$CRUCIBLE_HOME`",
            "`core` → `$CRUCIBLE_HOME/subprojects/core/<name>`",
            "`benchmark` → `$CRUCIBLE_HOME/subprojects/benchmarks/<name>`",
            "`tool` → `$CRUCIBLE_HOME/subprojects/tools/<name>`",
            "`doc` → `$CRUCIBLE_HOME/subprojects/docs/<name>`",
            "`userenvs` → `$CRUCIBLE_HOME/subprojects/userenvs/<name>`",
        ):
            self.assertIn(path_mapping, text)

    def test_architecture_coupling_scope_uses_discovered_paths(self):
        text = read_skill("architecture-review")
        dimension = re.search(
            r"\*\*Dimension 2 — Coupling Analysis:\*\*[^\n]*\n[ \t]*```\n(.*?)[ \t]*```",
            text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(dimension)
        assert dimension is not None
        coupling_instructions = dimension.group(1)
        for path_placeholder in (
            "<resolved paths for discovered core repositories>",
            "<resolved paths for discovered benchmark repositories>",
            "<resolved paths for discovered tool repositories>",
            "<resolved paths for all discovered repositories>",
        ):
            self.assertIn(path_placeholder, coupling_instructions)
        self.assertNotIn("subprojects/", coupling_instructions)
        self.assertNotIn("subprojects/core/rickshaw/", coupling_instructions)

    def test_search_examples_follow_pagination_contract(self):
        for skill_name in ("activity-summary", "pending-work"):
            with self.subTest(skill=skill_name):
                search_lines = []
                for block in code_blocks(read_skill(skill_name)):
                    for line in block.splitlines():
                        if "gh api" not in line or "search/" not in line:
                            continue
                        search_lines.append(line)
                        if ".total_count" in line:
                            self.assertIn("per_page=1", line)
                            self.assertNotIn("--paginate", line)
                        else:
                            self.assertIn("--paginate", line)
                self.assertTrue(search_lines, "no GitHub Search examples were found")


if __name__ == "__main__":
    unittest.main()
