---
name: activity-summary
description: Generate an activity summary for the perftool-incubator GitHub organization
---

Generate an activity summary for the perftool-incubator GitHub organization.

## Instructions

1. **Prompt for configuration** using `AskUserQuestion` with three questions:

   **Question 1: Audience**
   - Header: "Audience"
   - Question: "What audience is this summary for?"
   - Options:
     - **User**: "User-facing changes only (new features, bug fixes, user-visible enhancements)" 
     - **Developer**: "All changes including internal refactoring, CI, testing, and infrastructure"
   - Default: Developer

   **Question 2: Author scope**
   - Header: "Author"
   - Question: "Show activity for which author(s)?"
   - Options:
     - **Me**: "Just my activity" (get authenticated user via `gh api user --jq '.login'`)
     - **Specific**: "Specific GitHub user" (will prompt for username in Other field)
     - **All**: "All organization members"
   - Default: Me

   **Question 3: Date range**
   - Header: "Date range"
   - Question: "What date range should the summary cover?"
   - Options:
     - **1w**: "Past week"
     - **2w**: "Past 2 weeks"
     - **1m**: "Past month"
     - **Custom**: "Custom date range" (will prompt for dates in Other field, format: YYYY-MM-DD..YYYY-MM-DD or YYYY-MM-DD)
   - Default: Past week (1w)

2. **Process the answers:**
   - For **Audience**: set `audience_mode` to either `"user"` or `"developer"`
   - For **Author scope**:
     - If "Me": get authenticated user with `gh api user --jq '.login'`, set `author_mode` to `"user"` and `author_filter` to that username
     - If "Specific": parse username from the Other field, set `author_mode` to `"user"` and `author_filter` to that username
     - If "All": set `author_mode` to `"all"` and `author_filter` to empty
   - For **Date range**: 
     - If "1w": set since date to 7 days ago
     - If "2w": set since date to 14 days ago
     - If "1m": set since date to 30 days ago
     - If "Custom": parse the date range from the Other field (format: `YYYY-MM-DD..YYYY-MM-DD` for a range, or `YYYY-MM-DD` for start date with today as end)

3. **Set the time range:**
   - `since` as an ISO 8601 timestamp (e.g., `2026-04-01T00:00:00Z`)
   - `until` as an ISO 8601 timestamp (default: now)
   - For Jira JQL, set `${jira_since}` and `${jira_until}` to the same instants as `${since}` and `${until}`, converted to the Jira user's timezone and formatted as `YYYY-MM-DD HH:mm`; do not use date-only values as Jira temporal bounds
   - For GitHub search queries, format dates as `YYYY-MM-DD` and use `created:START..END` or `merged:START..END` range syntax
   - For the commits API, use `since=` and `until=` query parameters

4. Collect the following data using `gh api`. Use `${since_date}` and `${until_date}` as YYYY-MM-DD formatted dates for search queries, and ISO 8601 timestamps for the commits API.

   Apply this pagination rule to every GitHub Search query in this step. Before collecting results, request the same query with `per_page=1` and inspect `.total_count`. For every result-collecting query, use `gh api --paginate`. For bounded `created`, `updated`, `closed`, or `merged` ranges, recursively split the range into smaller non-overlapping windows when `total_count` exceeds 1,000. For a `state:open` query with no date range, do not add a range that changes its meaning; if `total_count` exceeds 1,000, retain at most the first 1,000 results and report ceiling-limited truncation. Deduplicate records by `node_id` across pages and windows. If a single-day window still exceeds 1,000 results, retain at most 1,000 records and report that ceiling-limited truncation. Count-only queries use `per_page=1` and read `.total_count`; they do not need `--paginate`.

   In the queries below, `<author_q>` is:
   - `author:<user>` when `author_mode` is `"user"`
   - omitted entirely when `author_mode` is `"all"`

   Similarly, `<author_commits_q>` is:
   - `author=<user>&` when `author_mode` is `"user"`
   - omitted entirely when `author_mode` is `"all"`

   **PRs authored** (created in the date range):
   ```
   gh api --paginate "search/issues?q=org:perftool-incubator+<author_q>+type:pr+created:${since_date}..${until_date}&per_page=100" --jq '.items[] | "[\(.repository_url | split("/") | .[-1])] \(.title) (#\(.number)) [\(.state)] \(.created_at[0:10]) \(.user.login) \(.html_url)"'
   ```

   **PRs merged** (merged in the date range):
   ```
   gh api --paginate "search/issues?q=org:perftool-incubator+<author_q>+type:pr+merged:${since_date}..${until_date}&per_page=100" --jq '.items[]'
   ```
   Before paginating, query the same window with `per_page=1` and inspect `.total_count`. If the count exceeds 1,000, recursively split the date range into smaller non-overlapping windows until each window reports at most 1,000 results. Split date ranges on day boundaries, for example `START..MID` and the day after `MID` through `END`, so no date is duplicated or omitted. Run the paginated query for every final window and deduplicate the returned PR records by `node_id` across pages and windows. If a single-day window still reports more than 1,000 results, retain at most the 1,000 results GitHub Search returns and report that ceiling-limited truncation.

   **Open PRs**:
   ```
   gh api --paginate "search/issues?q=org:perftool-incubator+<author_q>+type:pr+state:open&per_page=100" --jq '.items[] | "[\(.repository_url | split("/") | .[-1])] \(.title) (#\(.number)) \(.user.login) \(.html_url)"'
   ```

   **PRs reviewed** (when `author_mode` is `"all"`, skip the `-author:` exclusion):
   - When `author_mode` is `"user"`:
     ```
     gh api --paginate "search/issues?q=org:perftool-incubator+reviewed-by:<user>+type:pr+-author:<user>+updated:${since_date}..${until_date}&per_page=100" --jq '.items[] | "[\(.repository_url | split("/") | .[-1])] \(.title) (#\(.number)) [\(.state)] merged_at:\(.pull_request.merged_at // "never")] \(.html_url)"'
     ```
   - When `author_mode` is `"all"`: skip this section (reviews are only meaningful per-user)

   **Issues created**:
   ```
   gh api --paginate "search/issues?q=org:perftool-incubator+<author_q>+type:issue+created:${since_date}..${until_date}&per_page=100" --jq '.items[] | "[\(.repository_url | split("/") | .[-1])] \(.title) (#\(.number)) \(.user.login) \(.html_url)"'
   ```

   For `audience_mode = "user"` and `completion_filter = "merged"`, use this completed-issues query instead of the "Issues created" query:
   ```
   gh api --paginate "search/issues?q=org:perftool-incubator+type:issue+closed:${since_date}..${until_date}&per_page=100" --jq '.items[] | {node_id, repository: (.repository_url | split("/") | .[-1]), title, number, user: .user.login, html_url, closed_at}'
   ```
   Apply the same `total_count` check, recursive non-overlapping date-window split, `--paginate` collection, and `node_id` deduplication as for merged PRs. If a single-day window remains above GitHub Search's 1,000-result ceiling, retain at most the returned 1,000 records and report the truncation.
   Verify each issue is linked to a PR merged during the reporting period; do not treat a closed state alone as proof that the work was completed by a merged PR. When `author_mode` is `"user"`, require the closing PR author to match `author_filter`; do not filter by issue author.

   **Commits per repo** (iterate all repos in the org):
   ```
   repos=$(gh api --paginate search/repositories --method GET -f q="org:perftool-incubator" -f per_page=100 --jq '[.items[].name] | .[]')
   for repo in ${repos}; do
       count=$(gh api "repos/perftool-incubator/${repo}/commits?<author_commits_q>since=${since}&until=${until}&per_page=100" --jq 'length')
       # only report repos with count > 0
   done
   ```

   For `audience_mode = "user"` and `completion_filter = "merged"`, do not use the repository-wide commit query for the final commit counts. Apply the author and user-visibility filters to the merged-PR records first, then collect commits from each included PR:
   ```
   gh api "repos/perftool-incubator/${repository}/pulls/${pull_number}/commits?per_page=100&page=${page}" --jq '.[] | .sha'
   ```
   Paginate each PR's commit list until a response contains fewer than 100 commits. Deduplicate commit SHAs per repository before calculating the commits-by-repo counts. This excludes direct commits and commits from unmerged or filtered-out PRs.

   **Parallel collection:** Use up to three read-only collector agents when a sub-agent tool is available:
   1. **GitHub activity collector** — collect authored, merged, open, and reviewed PRs, plus issues in the reporting period.
   2. **Jira collector** — collect scoped tickets when Jira is available.
   3. **Commit enrichment collector** — collect repository and commit data after the GitHub activity records are available.

   The GitHub activity and Jira collectors may run in parallel. Run commit enrichment as a second stage when user-mode filtering requires the included merged-PR set. If no Jira MCP server is available, omit the Jira collector and still run the GitHub activity and commit-enrichment collectors. Each collector must follow the pagination and date-window rules above and return raw structured records with source, identifier, URL, repository, title, author, state, timestamps, labels, counts, errors, and truncation flags. Collector agents must not write the final report.

   The main session must deduplicate records by `node_id`, commit SHA, and Jira key; classify completion and user-facing status; and write the final HTML and markdown summary.

5. **Jira tickets (optional):** If a Jira MCP server is available (check for tools with names starting with `mcp__jira__`), collect tickets updated or created during the date range:

   - Search for tickets created or updated in the date range:
     - When `author_mode` is `"user"`:
       ```
       mcp__jira__search-issues with jql: "project = PERFNFV AND assignee = currentUser() AND ((created >= \"${jira_since}\" AND created <= \"${jira_until}\") OR (updated >= \"${jira_since}\" AND updated <= \"${jira_until}\")) ORDER BY updated DESC"
       ```
     - When `author_mode` is `"all"`:
       ```
       mcp__jira__search-issues with jql: "project = PERFNFV AND ((created >= \"${jira_since}\" AND created <= \"${jira_until}\") OR (updated >= \"${jira_since}\" AND updated <= \"${jira_until}\")) ORDER BY updated DESC"
       ```
   - For each ticket, note: key, summary, status, type, and resolution date (`resolutiondate` or `resolved`)
   - Include these in the summary output under a **Jira tickets** section, with links to each ticket
   - When writing the **Completed work** section, associate Jira tickets with their related merged PRs where the connection is apparent (e.g., PR title or description references the ticket)

   If no Jira MCP server is available, skip this step entirely — do not error or warn.

6. **Classify PR completion status before reporting:**

   - Treat a PR as **completed** only when it was merged during the reporting period. Use the records from the **PRs merged** query for this set.
   - Treat a PR as **ongoing** only when it is currently open. Use the records from the **Open PRs** query for this set.
   - Treat closed-unmerged PRs as neither completed nor ongoing; do not include them in either reporting set.
   - In developer mode, keep these sets separate throughout the summary. Use only merged PRs for completed-work themes and the completed count, use only open PRs for the ongoing-work section and count, and keep the PRs-authored count separate as a creation metric.

7. **Filter PRs and issues for user mode** (skip this step if `audience_mode` is `"developer"`):

   For `audience_mode = "user"`, set `completion_filter` to `"merged"` by default. Use `"all"` only when the user explicitly asks to include work that is still in progress. In `"merged"` mode, include a user-facing change only when it is completed:
   - Include PRs only when they were merged during the reporting period. Exclude open and closed-unmerged PRs from themes, counts, and open-PR listings.
   - Include GitHub issues only when they were closed during the period by a PR merged during the period. Exclude open issues and issues without a merged fix.
   - Count commits only when they belong to an included merged PR; exclude commits on unmerged branches and direct commits without an included PR.
   - Include Jira tickets only when their status is a completed state such as Closed, Done, or Resolved and their `resolutiondate` or `resolved` value falls within `${jira_since}..${jira_until}`. Exclude tickets with missing, earlier, or later resolution timestamps.
   - In merged mode, count **PRs authored** as filtered user-facing PRs created during the period and merged during the period. Count **PRs merged** as all filtered user-facing PRs merged during the period, including ones opened earlier. The open-PR count is zero; omit or state that no open PRs qualify. Continue to skip the Reviews section when `author_mode` is `"all"`.

   When `completion_filter = "all"`, retain the user-visible filtering below without the completion requirements.

   When `audience_mode` is `"user"`, filter the collected PRs, issues, and commits to include only user-visible changes:

   Use explicit signals before title-keyword heuristics:
   1. Prefer repository or PR labels such as `user-facing`, `feature`, or `bug`.
   2. Next, use Conventional Commit types (`feat` and `fix`) and user-impact language in the PR description.
   3. Only then use the title keyword heuristics below.
   4. If classification remains uncertain, exclude the item from the default user-facing report and mention the uncertainty if the user asks for filtering details.
   
   **Include PRs/issues with titles matching:**
   - `feat:` - new features
   - `fix:` - bug fixes
   - New tools or benchmarks (e.g., `bench-*`, `tool-*` in repo name or title)
   - Metric or data enhancements (keywords: `metric`, `topology`, `NUMA`, `aggregation`, `class`)
   - User-visible CLI changes (keywords: `CLI`, `command`, `--flag`)
   - API changes (keywords: `API`, `schema`, `endpoint`)
   - Documentation that affects users (keywords: `docs:` with `user`, `guide`, `how-to`, but NOT `CLAUDE.md`, `README` for developers)
   
   **Exclude PRs/issues with titles matching:**
   - `refactor:` - internal code restructuring
   - `ci:` - CI/CD infrastructure
   - `test:` - test infrastructure and coverage
   - `chore:` - maintenance, repo compliance, rulesets, fork-check workflows
   - `docs:` for developer documentation (CLAUDE.md, developer guides, ruleset backups)
   - Developer tooling (plugin manifests, dev-activity scripts, unless user-facing)
   - Internal migrations (keywords: `migrate`, `refactor`, unless user impact is clear)
   
   After filtering:
   - Recalculate stats (PR counts, commit counts) to include only the filtered items
   - Update the commits-by-repo section to only include repos with user-visible commits
   - Update the open PRs and reviews sections to only show filtered items

8. Write the summary to `/tmp/activity-summary.html` as an HTML file formatted for easy copy-paste into Google Docs:
   - Start the file with `<meta charset="UTF-8">` to prevent encoding issues with special characters (em dashes, etc.)
   - Use HTML entities for special characters: `&mdash;` for em dashes, `&ndash;` for en dashes. Do not use raw UTF-8 punctuation in the HTML output.
   - HTML-escape all dynamic GitHub and Jira content by replacing `&` with `&amp;`, `<` with `&lt;`, `>` with `&gt;`, and `"` with `&quot;`.
   - Use plain text styling only — bold (`<b>`) for labels, `<p>` for paragraphs, `<ul>`/`<li>` for lists, `<br>` for line breaks. No headings (`<h1>`-`<h6>`), no `<code>` tags.
   - Use `<a href="...">` for all references — PRs, issues, AND Jira tickets — so they paste as clickable links in Google Docs. Every mention of a Jira ticket key (e.g., PERFNFV-409) must be an `<a>` link, including in the Completed work section.
   - Sections:
     - **Headline**: Format varies by mode:
       - User audience, all authors: "Activity Summary — perftool-incubator (date range) [User-facing changes]"
       - User audience, specific user: "Activity Summary — perftool-incubator / username (date range) [User-facing changes]"
       - Developer audience, all authors: "Activity Summary — perftool-incubator (date range)"
       - Developer audience, specific user: "Activity Summary — perftool-incubator / username (date range)"
     - **Stats line**: `PRs authored: N; completed (PRs merged): N; ongoing (open PRs): N; reviewed: N` (counts reflect filtered data in user mode; omit or show zero for ongoing PRs when the user-mode completion filter is merged)
     - **Completed work**: Group related PRs merged during the reporting period by theme/category (e.g., "CI modernization", "bug fixes", "documentation", "new features"). Do not include open or closed-unmerged PRs in this section. Describe what was accomplished in each theme in **2-3 sentences**:
       - **First sentence**: What changed (the technical change)
       - **Second sentence**: Why it matters or what impact it has (user/developer benefit)
       - **Optional third sentence**: Additional context for larger initiatives or cross-cutting changes
       - Include PR links and Jira ticket references where applicable. **All Jira ticket keys must be `<a>` links** to `https://issues.redhat.com/browse/<KEY>` (e.g., `<a href="https://issues.redhat.com/browse/PERFNFV-464">PERFNFV-464</a>`)
       - When `author_mode` is `"all"`, include the author username for each PR
       - In user mode, focus language on user impact rather than technical implementation details
       - **Use nested `<ul>`/`<li>` sub-bullets** when a theme covers multiple distinct subtopics. For example, if a theme mentions infrastructure work, tool coverage, and bug fixes, break those into sub-bullets with bolded labels (e.g., `<li><b>Infrastructure:</b> description</li>`)
     - **Jira tickets** (if available): List tickets with key, summary, status, and links
     - **Commits by repo**: One line showing repo (count) sorted by count descending, with total. Label this as general commit activity so it is not interpreted as completed PR work.
     - **Ongoing work**: List currently open PRs with links, separately from completed work. Omit this section in user mode unless the user explicitly requested `completion_filter = "all"`.
     - **Reviews**: List any PRs reviewed for others with links. Derive each status from the collected PR state and `merged_at` value: completed (merged), ongoing (open), or closed-unmerged. If a PR merged outside the reporting period, note that it merged outside the period.
   - Also display the summary as markdown in the conversation output.
