---
description: Show the local git status for all crucible repos
---

Show the local git status for all crucible repos.

## Instructions

1. Run the script at `../../bin/repo-status.py --format json` (relative to this skill directory) to collect repo status. The script honors `CRUCIBLE_HOME` and defaults to `/opt/crucible` when that variable is not set.

2. The script reads `config/repos.json` and outputs a JSON array containing every configured repository. Each entry includes repository name, type, branch, status, ahead/behind counts, other local branches, and an optional error. Repositories with an `error` field must be reported separately from healthy repositories.

3. Display healthy repositories as a markdown table with columns: Repo, Type, Branch, Status, Ahead, Behind, Other Branches.
   - Only show the Ahead, Behind, and Other Branches columns when any repository has a nonempty value.
   - Show detached HEAD repositories as `(detached HEAD <short-sha>)`.
   - Report repository errors in a separate **Repository errors** section.
