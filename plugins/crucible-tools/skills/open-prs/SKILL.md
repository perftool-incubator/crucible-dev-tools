---
description: Show all open PRs in the perftool-incubator GitHub organization
---

Show all open PRs in the perftool-incubator GitHub organization.

## Instructions

1. **Prompt for configuration** using `AskUserQuestion`:

   **Question: Author filter**
   - Header: "Author"
   - Question: "Show open PRs for which author(s)?"
   - Options:
     - **All**: "All organization members"
     - **Me**: "Just my open PRs" (get authenticated user via `gh api user --jq '.login'`)
     - **Specific**: "Specific GitHub user" (will prompt for username in Other field)
   - Default: All

2. **Process the answer:**
   - If "Me": get authenticated user with `gh api user --jq '.login'`, pass `--author <username>` to the script
   - If "Specific": parse username from the Other field, pass `--author <username>` to the script
   - If "All": run the script with no author filter

3. Run `../../bin/open-prs.py --format json [--author <username>]` (relative to this skill directory) to collect open PRs.

4. The script outputs a JSON object with `total_count`, `truncated`, and a `pull_requests` array. Each PR contains repository, number, title, URL, creation date, author, draft status, merge status, and review status. If no open PRs exist, `pull_requests` is empty. If `truncated` is true, tell the user that GitHub's 1,000-result search ceiling limited the report.

5. Display as a markdown table with columns: Repo, PR, Title, Created, Author, Draft, Merge, Reviews.
   - PR column should be the #number as a markdown link to the URL.
   - Draft column should show `Yes` or `No`.
   - Review status is based on each reviewer's latest review, not the total number of historical approvals.
