---
description: Generate a comprehensive pending work report from Jira tickets and GitHub issues/PRs
---

Generate a comprehensive, synthesized inventory of pending and actionable work across Jira (PERFNFV) and GitHub (perftool-incubator), organized by actionability, assignment, and priority.

## Instructions

1. **Prompt for configuration** using `AskUserQuestion` with three questions:

   **Question 1: Assignee / Scope**
   - Header: "Assignee"
   - Question: "Show pending work for which user(s)?"
   - Options:
     - **Me**: "My direct assignments and open PRs/issues"
     - **All**: "All organization members (all assignees and unassigned work)"
     - **Specific**: "Specific user" (will prompt for username in Other field)
   - Default: Me

   **Question 2: Focus area**
   - Header: "Focus"
   - Question: "What types of pending work should be prioritized?"
   - Options:
     - **All**: "All pending work (PRs, direct assignments, audit fixes, backlog, campaigns)"
     - **PRs**: "Open PRs requiring review or merge actions only"
     - **Direct Assignments**: "Direct Jira assignments and assigned GitHub issues"
     - **High Priority**: "High-priority items, blockers, and in-progress tasks only"
   - Default: All

   **Question 3: Depth**
   - Header: "Depth"
   - Question: "How deep should the backlog review be?"
   - Options:
     - **Comprehensive**: "Full categorized inventory (PRs, direct tasks, audit fixes, backlog, campaigns)"
     - **Active & Immediate**: "Immediate PR actions and in-progress work only"
   - Default: Comprehensive

2. **Process and Resolve User Identities:**
   - For **Assignee / Scope**:
     - If "Me":
       - **GitHub Identity (`target_gh_user`):** Query authenticated user via `gh api user --jq '.login'`.
       - **Jira Identity (`target_jira_users`):** Resolve Jira account identifiers from git and system configuration to handle varying usernames, emails, and display names:
         1. `target_gh_user` (GitHub login)
         2. `git config user.name` (Full display name, e.g. "Karl Rister")
         3. `git config user.email` (Email address, e.g. "krister@redhat.com", and the username prefix before `@`)
         4. `CRUCIBLE_NAME` and `CRUCIBLE_EMAIL` from `~/.crucible/identity` (if the file exists)
         Collect and deduplicate these non-empty values into the `target_jira_users` list.
       - Set `user_scope` to `"user"`.
     - If "Specific":
       - Parse the specified user identifier from the Other field into `spec_user`.
       - Set `target_gh_user` to `spec_user`.
       - Set `target_jira_users` to `[spec_user, spec_user + "@redhat.com"]`.
       - Set `user_scope` to `"user"`.
     - If "All":
       - Set `user_scope` to `"all"`, `target_gh_user` to `""`, and `target_jira_users` to `[]`.
   - For **Focus area**: set `focus_mode` to `"all"`, `"prs"`, `"assignments"`, or `"high-priority"`.
   - For **Depth**: set `backlog_depth` to `"comprehensive"` or `"active"`.

3. **Collect GitHub Data using `gh api`:**

   Apply this pagination rule to every GitHub Search query in this step. Before collecting results, request the same query with `per_page=1` and inspect `.total_count`. For every result-collecting query, use `gh api --paginate`. For bounded `created`, `updated`, `closed`, or `merged` ranges, recursively split the range into smaller non-overlapping windows when `total_count` exceeds 1,000. For a `state:open` query with no date range, do not add a range that changes its meaning; if `total_count` exceeds 1,000, retain at most the first 1,000 results and report ceiling-limited truncation. Deduplicate records by `node_id` across pages and windows. If a single-day window still exceeds 1,000 results, retain at most 1,000 records and report ceiling-limited truncation. Count-only queries use `per_page=1` and read `.total_count`; they do not need `--paginate`.

   In the queries below:
   - `<author_q>` is `author:<target_gh_user>` when `user_scope` is `"user"`, or omitted entirely when `user_scope` is `"all"`.
   - When `user_scope` is `"user"`, `<issue_scope_queries>` contains one of:
     - Assigned issues only: `assignee:<target_gh_user>`
     - Authored issues only: `author:<target_gh_user>`
     - Both: `assignee:<target_gh_user>` and `author:<target_gh_user>` as two separate queries
   - When `user_scope` is `"all"`, `<issue_scope_queries>` is empty and the scoped issue query is omitted.
   - Ask the user whether GitHub issue scope means assigned issues, authored issues, or both when the request does not make that clear. Do not silently choose one interpretation.
   - For “both”, run one search per query and deduplicate the combined results by `node_id`; do not combine both qualifiers in a single query because GitHub Search applies them as an intersection.

   **A. Open PRs across the organization:**
   ```bash
   gh api --paginate "search/issues?q=org:perftool-incubator+<author_q>+type:pr+state:open&per_page=100"
   ```
   For each open PR, extract: repository, PR number, title, author (`user.login`), HTML URL, draft status, and updated timestamp.

   Inspect each PR for mergeability, merge conflict status, reviews, and CI check status:
   ```bash
   gh api "repos/perftool-incubator/${repo}/pulls/${number}" --jq '{mergeable: .mergeable, mergeable_state: .mergeable_state, draft: .draft, head_sha: .head.sha}'
   gh api "repos/perftool-incubator/${repo}/pulls/${number}/reviews" --jq '[.[] | {user: .user.login, state: .state}]'
   gh api "repos/perftool-incubator/${repo}/commits/${head_sha}/check-runs" --jq '[.check_runs[] | {name: .name, status: .status, conclusion: .conclusion}]'
   ```

   **B. Open Issues across the organization:**
   ```bash
   # Run once for each <issue_scope_q> in <issue_scope_queries> when user_scope is "user"
   gh api --paginate "search/issues?q=org:perftool-incubator+<issue_scope_q>+type:issue+state:open&per_page=100"

   # Total open org-wide issue count for statistics
   gh api "search/issues?q=org:perftool-incubator+type:issue+state:open&per_page=1" --jq '.total_count'
   ```

4. **Collect Jira Tickets (optional):**
   If a Jira MCP server is available (check for tools starting with `jira` or `mcp__jira__`), query the `PERFNFV` project with dynamically built JQL:

   - Dynamic assignee clause (`<assignee_clause>`):
     - When `user_scope` is `"user"`: format as `assignee in ("${target_jira_users[0]}", "${target_jira_users[1]}", ...) AND`
     - When `user_scope` is `"all"`: omitted entirely.
     - Escape double quotes and backslashes in every user identifier before inserting it into JQL.

   - Dynamic status filter (`<status_clause>`):
     - When `backlog_depth` is `"comprehensive"`: `resolution is EMPTY`
     - When `backlog_depth` is `"active"`: `status in ("In Progress", "Selected for Development")`

   - Dynamic priority filter (`<priority_clause>`):
     - When `focus_mode` is `"high-priority"`: `AND (priority in (Blocker, Critical, High) OR status = "In Progress")`
     - Otherwise: omitted.

   **A. Unresolved Tickets Assigned to Scope:**
   ```
   jql: "project = PERFNFV AND <assignee_clause> <status_clause> <priority_clause> ORDER BY priority DESC, key ASC"
   ```

   **B. In-Progress and Active Tickets in Project:**
   ```
   jql: "project = PERFNFV AND status in (\"In Progress\", \"Selected for Development\", \"To Do\") <priority_clause> ORDER BY updated DESC"
   ```

   **C. Codebase Audit Epics and Sub-Tasks:**

   Do not hardcode historical Jira keys or ticket summaries. First discover unresolved audit epics with dynamic JQL. Build `<audit_epic_keys>` as the comma-separated, quoted key list from those results, then use that list to fetch the epics and their children. If the project has no active audit epic, omit this section rather than fabricating or reusing stale keys.

   Epic discovery:
   ```
   jql: "project = PERFNFV AND issuetype = Epic AND resolution is EMPTY AND (summary ~ \"Codebase audit\" OR summary ~ \"Audit:\") ORDER BY key ASC"
   ```

   Child queries:

   # When backlog_depth is comprehensive
   ```
   jql: "project = PERFNFV AND (key in (<audit_epic_keys>) OR \"Epic Link\" in (<audit_epic_keys>) OR parent in (<audit_epic_keys>)) AND resolution is EMPTY ORDER BY key ASC"
   ```

   # When backlog_depth is active
   ```
   jql: "project = PERFNFV AND (key in (<audit_epic_keys>) OR \"Epic Link\" in (<audit_epic_keys>) OR parent in (<audit_epic_keys>)) AND status in (\"In Progress\", \"Selected for Development\") ORDER BY updated DESC"
   ```

   **D. Performance Studies & Campaign Tickets:**

   Discover performance-study and campaign tickets dynamically from current Jira labels, components, or issue links. Do not rely on a fixed list of historical ticket keys or summaries.

   # When backlog_depth is comprehensive
   ```
   jql: "project = PERFNFV AND (summary ~ \"Campaign\" OR summary ~ \"Latency\" OR summary ~ \"PREEMPT_RT\" OR summary ~ \"tail latency\" OR summary ~ \"vDU\") AND resolution is EMPTY ORDER BY updated DESC"
   ```

   # When backlog_depth is active
   ```
   jql: "project = PERFNFV AND (summary ~ \"Campaign\" OR summary ~ \"Latency\" OR summary ~ \"PREEMPT_RT\" OR summary ~ \"tail latency\" OR summary ~ \"vDU\") AND status in (\"In Progress\", \"Selected for Development\") ORDER BY updated DESC"
   ```

   If no Jira MCP server is available, continue with GitHub data only.

   **Parallel collection:** Use up to three read-only collector agents when a sub-agent tool is available:
   1. **GitHub PR collector** — collect open PRs, mergeability, reviews, and CI check status.
   2. **GitHub issue collector** — collect scoped open issues and organization-wide issue counts.
   3. **Jira collector** — collect assignments, audit epics and children, and campaign tickets when Jira is available.

   Each GitHub collector must follow the pagination and query-scope rules above. Each collector must return structured records with source, identifier, URL, title, status, assignee or author, repository, priority, labels, updated timestamp, action needed, errors, and truncation flags. If Jira is unavailable, use only the two GitHub collectors.

   The main session must cross-correlate the collected records, apply focus and depth filters, write the HTML report, and present the concise summary. Collector agents must not create or update tickets, issues, PRs, or files.

5. **Cross-Correlate and Synthesize Findings:**

   Cross-reference every GitHub issue/PR with Jira tickets:
   - Match by key in title/body (e.g., `PERFNFV-400` in PR title or commit message).
   - Match by referenced GitHub issue URL or `#number` in Jira summary/description (e.g., `Issue #55 ... for bench-iperf` -> `bench-iperf#55`).

   **Apply Focus Mode & Depth Filters:**
   - **`focus_mode == "prs"`**: Only emit Section 1 (Immediate Pull Request Actions).
   - **`focus_mode == "assignments"`**: Only emit Section 1 (authored PRs) and Section 2 (Direct Assignments).
   - **`focus_mode == "high-priority"`**: Emit Section 1 (PRs that are merge-ready, blocked on CI, or conflicting), Section 2 (only tickets with priority `Blocker`, `Critical`, `High` or active `In Progress`), and only active high-priority audit/campaign items.
   - **`backlog_depth == "active"`**: Omit all Backlog / To-Do tasks; in Section 2 only emit active in-progress infrastructure/tasks (Section 2A), and in Section 3 and Section 5 only emit tickets currently in active progress (`status in ("In Progress", "Selected for Development")`). Omit Section 2C (backlog tasks) and Section 4 (general backlog batch).

   **Standard Sections (when `focus_mode == "all"` and `backlog_depth == "comprehensive"`):**

   **1. Immediate Pull Request Actions:**
   - Table or structured breakdown of open PRs with:
     - Repository & PR number / link
     - Author
     - Detailed status: Approved & Mergeable (CI green), Changes Requested, Conflicting / Needs Rebase, Awaiting Review
     - Action Needed: Specific technical step required (e.g., "Ready to merge", "Rebase on main to resolve conflict", "Address review comments")

   **2. High-Priority Direct Assignments (for Target User / Scope):**
   - Subdivide into actionable areas:
     - **A. Active Infrastructure & Ongoing Work** (e.g. OpenSearch, shared storage, CDM metric ports)
     - **B. CI Unit Test Workflow Expansion Initiative** (e.g. unit test workflows across subprojects)
     - **C. Core Framework & Subproject Backlog Tasks** (e.g. schema fixes, endpoint refactoring, action migrations)

   **3. Recent Codebase Audit & Systemic Fixes:**
   - Discover the currently active audit epic and its unresolved children.
   - Group those children by affected repository and functional area.
   - Include only tickets and GitHub issues that are currently unresolved.
   - Omit this section when no active audit epic exists.

   **4. Active Framework & Tooling Backlog:**
   - Discover active backlog items dynamically from Jira components, labels, and linked GitHub issues.
   - Group them by subsystem only when the current data supports that grouping.
   - Do not prepopulate this section with historical ticket keys or summaries.

   **5. Performance Studies & Benchmark Campaigns:**
   - Discover active performance studies and benchmark campaigns from current Jira labels, components, and issue links.
   - Highlight active research, latency evaluations, and campaign benchmarks.
   - Do not prepopulate this section with historical ticket keys or summaries.

6. **Write the report to `/tmp/pending-work.html`:**
   Generate an HTML file formatted for clean copy-pasting into Google Docs:
   - Start the file with `<meta charset="UTF-8">` to ensure correct character encoding.
   - Use HTML entities for special characters: `&mdash;` for em dashes, `&ndash;` for en dashes, `&bull;` for bullet points. Do not use raw UTF-8 punctuation in the HTML output.
   - **HTML-Escape Dynamic Content:** Explicitly escape all dynamic strings extracted from GitHub and Jira (PR/issue titles, Jira summaries, descriptions) by replacing `&` with `&amp;`, `<` with `&lt;`, `>` with `&gt;`, and `"` with `&quot;` to prevent malformed HTML.
   - Use plain text styling only — bold (`<b>`) for labels, `<p>` for paragraphs, `<ul>`/`<li>` for lists, `<br>` for line breaks. No headings (`<h1>`-`<h6>`), no `<code>` tags.
   - Use `<a href="...">` for all references — PRs, issues, AND Jira tickets (e.g. `<a href="https://issues.redhat.com/browse/PERFNFV-473">PERFNFV-473</a>`), so they paste as clickable links in Google Docs. Every mention of a Jira ticket key or GitHub issue/PR must be an `<a>` link.
   - Dual-link entries wherever a Jira ticket and GitHub issue correspond to each other (e.g., `<a href="https://issues.redhat.com/browse/PERFNFV-400">PERFNFV-400</a> / <a href="https://github.com/perftool-incubator/bench-iperf/issues/55">bench-iperf#55</a>: Description`).
   - Structure sections cleanly with bold section dividers matching the synthesized inventory.

7. **Display a concise synthesized inventory in the conversation output:**
   Present the highest-priority items and category counts in clean markdown with clickable links for all PRs, issues, and Jira tickets. Point the user to `/tmp/pending-work.html` for the complete inventory; do not paste an unbounded number of backlog items into the conversation.
