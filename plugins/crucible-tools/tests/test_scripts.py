#!/usr/bin/env python3
"""Unit tests for Crucible development-tool scripts."""

from __future__ import annotations

from contextlib import redirect_stdout
from datetime import date
import importlib.util
from io import StringIO
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
import unittest


BIN_DIR = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN_DIR))

from common import SearchResult  # noqa: E402


def load_script(name: str):
    path = BIN_DIR / name
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


open_prs = load_script("open-prs.py")
repo_status = load_script("repo-status.py")
workflow_status = load_script("workflow-status.py")
dev_activity = load_script("dev-activity.py")


class OpenPrsTests(unittest.TestCase):
    def test_latest_review_state_uses_each_reviewers_latest_review(self):
        reviews = [
            {"user": {"login": "alice"}, "state": "APPROVED"},
            {"user": {"login": "alice"}, "state": "CHANGES_REQUESTED"},
            {"user": {"login": "bob"}, "state": "APPROVED"},
        ]
        self.assertEqual(open_prs.latest_review_state(reviews), {"alice": "CHANGES_REQUESTED", "bob": "APPROVED"})

    def test_latest_review_state_clears_dismissed_reviews(self):
        reviews = [
            {"user": {"login": "alice"}, "state": "APPROVED"},
            {"user": {"login": "alice"}, "state": "DISMISSED"},
            {"user": {"login": "bob"}, "state": "CHANGES_REQUESTED"},
            {"user": {"login": "bob"}, "state": "DISMISSED"},
        ]
        self.assertEqual(open_prs.latest_review_state(reviews), {})

    def test_merge_status_reports_draft_before_other_states(self):
        self.assertEqual(
            open_prs.merge_status("clean", True, "CI passed", {"alice": "APPROVED"}),
            "draft",
        )

    def test_get_pr_reviews_paginates_all_reviews(self):
        first_page = [{"id": index} for index in range(100)]
        second_page = [{"id": 100}]
        with patch.object(open_prs, "gh_api", side_effect=[first_page, second_page]) as gh_api_mock:
            reviews = open_prs.get_pr_reviews("tool-example", 12)
        self.assertEqual(reviews[-1], {"id": 100})
        self.assertEqual(gh_api_mock.call_count, 2)

    def test_output_raw_prefixes_pr_rows(self):
        pull_request = {
            "repo": "example",
            "number": 123,
            "title": "Fix|workflow",
            "url": "https://example.com/pr/123",
            "created": "2026-12-01",
            "author": "alice",
            "draft": "false",
            "merge_status": "ready",
            "review_status": "1 approved",
        }
        output = StringIO()
        with redirect_stdout(output):
            open_prs.output_raw([pull_request])

        self.assertEqual(
            output.getvalue(),
            "PR|example|123|Fix\\|workflow|https://example.com/pr/123|2026-12-01|alice|false|ready|1 approved\n",
        )


class RepoStatusTests(unittest.TestCase):
    def test_classify_status_lines_counts_categories_and_ignores_pycache(self):
        lines = [
            " M modified.py",
            "D  deleted.py",
            "R  old.py -> new.py",
            "?? untracked.py",
            "?? __pycache__/ignored.pyc",
        ]
        self.assertEqual(repo_status.classify_status_lines(lines), "1M, 1D, 1R, 1??")

    def test_format_repo_row_escapes_pipe_characters(self):
        status = {
            "repo": "repo|name",
            "type": "tool",
            "branch": "main",
            "status": "(clean)",
            "ahead": "",
            "behind": "",
            "other_branches": "",
        }
        self.assertIn("repo\\|name", repo_status.format_repo_row(status))

    def test_get_repo_status_reports_unknown_repository_type(self):
        status = repo_status.get_repo_status({"name": "example", "type": "unexpected"}, Path("/tmp"))
        self.assertEqual(status["repo"], "example")
        self.assertIn("Unknown repository type", status["error"])

    def test_get_repo_status_does_not_treat_zero_divergence_as_noteworthy(self):
        command_results = [
            SimpleNamespace(stdout="main\n"),
            SimpleNamespace(stdout="main\n"),
            SimpleNamespace(stdout=""),
        ]
        with (
            patch.object(repo_status, "run_command", side_effect=command_results),
            patch.object(repo_status, "get_ahead_behind", return_value=("0", "0")),
        ):
            status = repo_status.get_repo_status(
                {"name": "example", "type": "primary", "primary-branch": "main"}, Path("/tmp")
            )
        self.assertEqual(status["status"], "(clean)")
        self.assertFalse(status["noteworthy"])


class WorkflowStatusTests(unittest.TestCase):
    def test_runner_label_matches_exact_label_not_substring(self):
        self.assertTrue(workflow_status.runner_label_matches("linux,aws-cloud-1", "aws-cloud-1"))
        self.assertFalse(workflow_status.runner_label_matches("aws-cloud-10,linux", "aws-cloud-1"))

    def test_get_runner_summary_paginates_runners(self):
        def runner(runner_id):
            return {
                "id": runner_id,
                "status": "online",
                "busy": False,
                "labels": [{"name": "aws-cloud-1"}],
            }

        pages = [
            {"total_count": 101, "runners": [runner(index) for index in range(100)]},
            {"total_count": 101, "runners": [runner(100)]},
        ]
        with patch.object(workflow_status, "gh_api", side_effect=pages) as gh_api_mock:
            summary = workflow_status.get_runner_summary("perftool-incubator")
        self.assertEqual(summary[0]["total"], 101)
        self.assertEqual(summary[0]["online"], 101)
        self.assertEqual(gh_api_mock.call_count, 2)

    def test_collect_data_preserves_runs_when_job_counts_fail(self):
        active_run = {
            "id": 123,
            "name": "CI",
            "branch": "main",
            "attempt": 1,
            "created": "2026-12-01T10:00:00Z",
            "status": "in_progress",
            "url": "https://example.com/run/123",
            "pr_url": "",
        }
        with (
            patch.object(workflow_status, "get_active_runs", return_value=[active_run]),
            patch.object(workflow_status, "get_job_counts", side_effect=workflow_status.CommandError("job API failed")),
        ):
            runners, runs, repo_agg, org_totals, errors = workflow_status.collect_data(
                [("example", "perftool-incubator", "example")], False
            )

        self.assertEqual(runners, [])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["counts"], workflow_status.empty_job_counts())
        self.assertEqual(runs[0]["counts_error"], "job API failed")
        self.assertEqual(errors, ["job API failed"])
        self.assertEqual(repo_agg["example"]["workflows"], 1)
        self.assertEqual(org_totals["workflows"], 1)
        self.assertEqual(org_totals["total"], 0)

    def test_collect_data_preserves_runs_when_pr_lookup_fails(self):
        active_run = {
            "id": 123,
            "name": "CI",
            "event": "pull_request",
            "head_branch": "feature",
            "run_attempt": 1,
            "created_at": "2026-12-01T10:00:00Z",
            "status": "in_progress",
            "html_url": "https://example.com/run/123",
        }
        responses = [
            {"workflow_runs": [active_run]},
            workflow_status.CommandError("PR API failed"),
            {"workflow_runs": []},
        ]
        with (
            patch.object(workflow_status, "gh_api", side_effect=responses),
            patch.object(workflow_status, "get_job_counts", return_value=workflow_status.empty_job_counts()),
        ):
            runners, runs, repo_agg, org_totals, errors = workflow_status.collect_data(
                [("example", "perftool-incubator", "example")], False
            )

        expected_error = "PR lookup failed for perftool-incubator/example run 123: PR API failed"
        self.assertEqual(runners, [])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["pr_url"], "")
        self.assertEqual(runs[0]["pr_url_error"], expected_error)
        self.assertEqual(errors, [expected_error])
        self.assertEqual(repo_agg["example"]["workflows"], 1)
        self.assertEqual(org_totals["workflows"], 1)
        self.assertEqual(org_totals["total"], 0)

    def test_output_raw_reports_job_count_errors_per_run(self):
        counts = workflow_status.empty_job_counts()
        run = {
            "repo": "example",
            "id": 123,
            "name": "CI",
            "branch": "main",
            "attempt": 1,
            "status": "in_progress",
            "created": "2026-12-01T10:00:00Z",
            "url": "https://example.com/run/123",
            "pr_url": "",
            "counts": counts,
            "counts_error": "job API failed",
        }
        output = StringIO()
        with redirect_stdout(output):
            workflow_status.output_raw([], [run], {"example": {"workflows": 1, **counts}}, {"workflows": 1, **counts}, [])
        self.assertIn("RUN_COUNT_ERROR|example|123|job API failed", output.getvalue())

    def test_output_pretty_includes_nonzero_skipped_and_cancelled_jobs(self):
        counts = {
            "total": 8,
            "success": 3,
            "failure": 1,
            "in_progress": 1,
            "queued": 1,
            "skipped": 2,
            "cancelled": 1,
        }
        run = {
            "repo": "example",
            "id": 123,
            "name": "CI",
            "branch": "main",
            "attempt": 1,
            "created": "2026-12-01T10:00:00Z",
            "status": "in_progress",
            "url": "https://example.com/run/123",
            "pr_url": "",
            "counts": counts,
        }
        output = StringIO()
        with redirect_stdout(output):
            workflow_status.output_pretty([], [run], {"example": {"workflows": 1, **counts}}, {"workflows": 1, **counts}, [])
        self.assertIn(
            "Jobs: 8 total, 3 success, 1 failure, 1 in progress, 1 queued, 2 skipped, 1 cancelled",
            output.getvalue(),
        )

    def test_output_pretty_omits_zero_job_states_and_reports_count_errors(self):
        counts = workflow_status.empty_job_counts()
        run = {
            "repo": "example",
            "id": 123,
            "name": "CI",
            "branch": "main",
            "attempt": 1,
            "created": "2026-12-01T10:00:00Z",
            "status": "in_progress",
            "url": "https://example.com/run/123",
            "pr_url": "",
            "counts": counts,
            "counts_error": "job API failed",
        }
        output = StringIO()
        with redirect_stdout(output):
            workflow_status.output_pretty([], [run], {"example": {"workflows": 1, **counts}}, {"workflows": 1, **counts}, [])
        self.assertIn("Job counts unavailable: job API failed", output.getvalue())
        self.assertIn("Jobs: 0 total, 0 success, 0 failure, 0 in progress, 0 queued\n", output.getvalue())
        self.assertNotIn("Jobs: 0 skipped", output.getvalue())
        self.assertNotIn("Jobs: 0 cancelled", output.getvalue())


class DevActivityTests(unittest.TestCase):
    def test_fetch_pr_search_items_reports_truncation_warnings(self):
        warnings: list[str] = []
        with patch.object(
            dev_activity,
            "gh_search_issues",
            side_effect=[
                dev_activity.SearchResultLimitError("GitHub search returned 1,001 results"),
                SearchResult(
                    items=[{"node_id": "one"}],
                    total_count=1001,
                    truncated=True,
                ),
            ],
        ):
            items = dev_activity.fetch_pr_search_items(
                "org:perftool-incubator+type:pr",
                "merged",
                date(2026, 1, 1),
                date(2026, 1, 1),
                warnings,
            )

        self.assertEqual(items, [{"node_id": "one"}])
        self.assertEqual(len(warnings), 1)
        self.assertIn("exceeded 1,000 results", warnings[0])

    def test_get_pr_data_aggregates_merged_and_closed_prs(self):
        merged = [
            {
                "repository_url": "https://api.github.com/repos/perftool-incubator/tool-example",
                "pull_request": {"merged_at": "2026-01-05T12:00:00Z"},
                "user": {"login": "alice"},
                "node_id": "merged-one",
            }
        ]
        closed = [
            {
                "repository_url": "https://api.github.com/repos/perftool-incubator/tool-example",
                "closed_at": "2026-01-06T12:00:00Z",
                "user": {"login": "bob"},
                "node_id": "closed-one",
            }
        ]
        with patch.object(dev_activity, "fetch_pr_search_items", side_effect=[merged, closed]):
            pr_data, user_pr_data, warnings = dev_activity.get_pr_data(
                {"tool-example"},
                date(2026, 1, 1),
                date(2026, 1, 7),
            )
        self.assertEqual(pr_data["tool-example"]["2026-01-05"], {"merged": 1, "closed": 1})
        self.assertEqual(user_pr_data["alice"]["2026-01-05"], {"merged": 1, "closed": 0})
        self.assertEqual(user_pr_data["bob"]["2026-01-05"], {"merged": 0, "closed": 1})
        self.assertEqual(warnings, [])

    def test_get_pr_data_preserves_merged_results_when_closed_search_fails(self):
        merged = [
            {
                "repository_url": "https://api.github.com/repos/perftool-incubator/tool-example",
                "pull_request": {"merged_at": "2026-01-05T12:00:00Z"},
                "user": {"login": "alice"},
                "node_id": "merged-one",
            }
        ]
        with (
            patch.object(dev_activity, "fetch_pr_search_items", side_effect=[merged, dev_activity.CommandError("closed search failed")]),
        ):
            pr_data, user_pr_data, warnings = dev_activity.get_pr_data(
                {"tool-example"},
                date(2026, 1, 1),
                date(2026, 1, 7),
            )

        self.assertEqual(pr_data["tool-example"]["2026-01-05"], {"merged": 1, "closed": 0})
        self.assertEqual(user_pr_data["alice"]["2026-01-05"], {"merged": 1, "closed": 0})
        self.assertEqual(warnings, ["Pull-request closed data was unavailable: closed search failed"])

    def test_get_workflow_data_continues_after_repository_failure(self):
        def workflow_page(run_id):
            return {
                "workflow_runs": [
                    {
                        "name": f"CI {run_id}",
                        "status": "completed",
                        "conclusion": "success",
                        "run_started_at": "2026-01-05T10:00:00Z",
                        "updated_at": "2026-01-05T10:10:00Z",
                    }
                ]
            }

        with patch.object(
            dev_activity,
            "gh_api",
            side_effect=[workflow_page(1), dev_activity.CommandError("repo-b failed"), workflow_page(2)],
        ):
            workflow_data, warnings = dev_activity.get_workflow_data(
                ["repo-a", "repo-b", "repo-c"], date(2026, 1, 1)
            )

        self.assertEqual(workflow_data["2026-01-05"]["total"], 2)
        self.assertEqual(warnings, ["Workflow data failed for repo-b: repo-b failed"])

    def test_main_passes_collector_warnings_to_report_generation(self):
        with (
            patch.object(dev_activity, "get_repos", return_value=[]),
            patch.object(dev_activity, "get_pr_data", return_value=({}, {}, ["PR data truncated"])),
            patch.object(dev_activity, "get_workflow_data", return_value=({}, ["Workflow data failed"])),
            patch.object(dev_activity, "generate_html") as generate_html,
            patch.object(sys, "argv", ["dev-activity.py"]),
        ):
            exit_code = dev_activity.main()

        self.assertEqual(exit_code, 0)
        generate_html.assert_called_once()
        self.assertIn("PR data truncated", generate_html.call_args.args[-1])
        self.assertIn("Workflow data failed", generate_html.call_args.args[-1])


if __name__ == "__main__":
    unittest.main()
