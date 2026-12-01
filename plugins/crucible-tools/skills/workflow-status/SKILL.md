---
description: Show active CI workflow runs across crucible repos
---

Show active CI workflow runs and self-hosted runner status for crucible repos.

## Instructions

1. **Prompt for configuration** using `AskUserQuestion` with two questions:

   **Question 1: Repository filter**
   - Header: "Repositories"
   - Question: "Show workflow runs for which repository(ies)?"
   - Options:
     - **All**: "All crucible repositories"
     - **Specific**: "Specific repository or repositories" (will prompt for repo names in Other field, comma-separated for multiple)
   - Default: All

   **Question 2: Runner summary**
   - Header: "Runners"
   - Question: "Include self-hosted runner summary?"
   - Options:
     - **Yes**: "Show runner pool status"
     - **No**: "Skip runner summary"
   - Default: Yes

2. **Process the answers:**
   - For **Repository filter**:
     - If "Specific": parse repo name(s) from the Other field, pass `--repo <name>` to the script (comma-separated names go through as-is)
     - If "All": run the script with no repo filter
   - For **Runner summary**:
     - If "No": pass `--no-runners` to the script
     - If "Yes": omit the flag

3. Run `../../bin/workflow-status.py --format json [--repo <name>] [--no-runners]` (relative to this skill directory) to collect workflow status. The script honors `CRUCIBLE_HOME`, paginates active workflow runs beyond 100 per repository, and reports API failures in the JSON `errors` array. The script also supports `--format raw` and `--format pretty`, but this skill uses JSON.

4. The script outputs a JSON object with `runners`, `runs`, `repo_summary`, `org_total`, and `errors`. Runner labels are matched exactly rather than by substring.

5. Display the output in this order:

   **Runner Summary** (from `runners`):
   Show each runner pool as a line: `Self-hosted runners [tag]: N total, N online (N busy, N idle), N offline`
   Add: `GitHub-hosted runners [ubuntu-latest]: on-demand`
   Report any runner API errors separately.

   **Summary Table** (from the `repo_summary` and `org_total` objects):
   Markdown table with columns: Repository, Workflows, Total Jobs, Success, Failure, In Progress, Queued, Skipped, Cancelled.
   Include `org_total` as a bold **TOTAL** row. Omit Skipped/Cancelled columns if all values are 0.

   **Run Details** (from objects in the `runs` array):
   For each run object, display:
   - **Repo** / **Workflow** / **Branch** (attempt N) / **Status** / **Created** / **URL** (as link)
   - **PR** (as link, only if non-empty)
   - If `pr_url_error` is present, display `PR link unavailable: <pr_url_error>` and keep the run in the report
   - If `counts_error` is present, display `Job counts unavailable: <counts_error>` and do not interpret the zero job counts as actual job results
   - Job counts: total, success, failure, in progress, queued. Only show skipped/cancelled if > 0.

   If the `runs` array is empty, display "No active workflow runs found."
   If the `errors` array is nonempty, display an **API errors** section before the summary.
