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

    def test_work_rank_curation_defines_priority_order(self):
        text = read_skill("crucible-work-rank-curation")
        self.assertIn(
            "Sort the resulting ranked active inventory by **Very High**, then **High**, then **Medium**, then **Low**",
            text,
        )
        self.assertIn("Exclude **Deferred** from ranked buckets", text)
        self.assertIn("Treat active items without a **Priority** as unrankable", text)

    def test_work_rank_curation_avoids_default_item_list_limit(self):
        text = read_skill("crucible-work-rank-curation")
        self.assertNotIn("gh project item-list 3", text)
        self.assertIn(
            "Do not use `gh project item-list` for this workflow because its default 30-item limit can silently truncate the board",
            text,
        )
        self.assertIn("this fully paginated inventory is canonical", text)
        self.assertIn("A human-readable table, if needed, must be rendered from that completed inventory", text)
        self.assertIn('`status: fieldValueByName(name: "Status")`', text)
        self.assertIn('`priority: fieldValueByName(name: "Priority")`', text)
        self.assertIn('`workRank: fieldValueByName(name: "Work rank")`', text)

    def test_work_rank_curation_includes_draft_issues(self):
        text = read_skill("crucible-work-rank-curation")
        self.assertIn("each item's project-item ID, content type", text)
        self.assertIn("For `DraftIssue` items, retain the project-item ID and title", text)
        self.assertIn("mark the row as a draft", text)
        self.assertIn("do not require an issue or pull-request number or URL", text)
        self.assertIn("label the row as `DraftIssue`", text)

    def test_work_rank_curation_requires_unique_insertion_ranks(self):
        text = read_skill("crucible-work-rank-curation")
        self.assertIn("Preserve unique integers and strictly ascending order within each priority bucket", text)
        self.assertIn("positive integer strictly below that top", text)
        self.assertIn("unused integer strictly between their values", text)
        self.assertIn("If no such integer is available", text)
        self.assertIn("user-approved local renumber", text)
        self.assertIn("unique within the target priority bucket", text)
        self.assertIn("never propose a duplicate rank", text)
        self.assertIn("never propose a duplicate rank within that bucket", text)
        self.assertNotIn("Verify that every proposed rank is unique;", text)
        self.assertNotIn("To insert before a current top item, use `5`", text)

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

    def test_pending_work_documents_parallel_collectors(self):
        text = read_skill("pending-work")
        self.assertIn("**Parallel collection:**", text)
        self.assertIn("up to three read-only collector agents", text)
        self.assertIn("**GitHub PR collector**", text)
        self.assertIn("**GitHub issue collector**", text)
        self.assertIn("**Jira collector**", text)
        self.assertIn("errors, and truncation flags", text)
        self.assertIn("must not create or update tickets, issues, PRs, or files", text)
        self.assertIn("Each GitHub collector must follow the pagination and query-scope rules above", text)
        self.assertNotIn("pagination and date-window rules above", text)

    def test_pr_review_documents_parallel_review_agents(self):
        text = read_skill("pr-review")
        self.assertIn("## Parallel review", text)
        self.assertIn("only when the target is a GitHub PR", text)
        self.assertIn("more than 5 changed files", text)
        self.assertIn("exceeds 500 changed lines", text)
        self.assertIn("three read-only review agents and one validation agent", text)
        self.assertIn("Only the focused-validation agent may execute tests", text)
        self.assertIn("it may create temporary test and build artifacts but must not modify reviewed source or configuration files", text)
        self.assertIn("revalidate every finding against the exact PR head", text)
        self.assertIn("if the head SHA changed, discard agent findings", text)
        self.assertIn(
            "For a local commit, a base-branch comparison, current local changes, or any other non-PR target, perform all review passes in the main session",
            text,
        )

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

    def test_debug_log_documents_multi_session_agents(self):
        text = read_skill("debug-log")
        self.assertIn("**Multi-session analysis:**", text)
        self.assertIn("batches of at most 10 sessions", text)
        self.assertIn("up to five read-only diagnostic agents", text)
        self.assertIn("bounded diagnostic instructions in steps 4 and 5", text)
        self.assertIn("the Crucible wrapper and `PATH` verification rule from step 2", text)
        self.assertIn("applicable repository instructions", text)
        self.assertIn("Session ID", text)
        self.assertIn("Pipeline stage", text)
        self.assertIn("must not modify files, remove images, stop services, or perform cleanup", text)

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

    def test_activity_summary_documents_parallel_collectors(self):
        text = read_skill("activity-summary")
        self.assertIn("**Parallel collection:**", text)
        self.assertIn("up to three read-only collector agents", text)
        self.assertIn("**GitHub activity collector**", text)
        self.assertIn("**Jira collector**", text)
        self.assertIn("**Commit enrichment collector**", text)
        self.assertIn("Run commit enrichment as a second stage", text)
        self.assertIn("If no Jira MCP server is available, omit the Jira collector and still run the GitHub activity and commit-enrichment collectors", text)
        self.assertLess(text.index("**Parallel collection:**"), text.index("5. **Jira tickets (optional):**"))
        self.assertIn("deduplicate records by `node_id`, commit SHA, and Jira key", text)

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
