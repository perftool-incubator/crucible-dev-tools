---
description: Curate Work rank values for active issues in the Crucible Tracking GitHub project. Use for ranking new or unranked issues, adjusting rankings, or clearing Deferred-item ranks. Do not use for automatic priority assignment.
---

# Crucible Work Rank Curation

## Board Mapping

- Organization and project: `perftool-incubator` project 3, **Crucible Tracking**
- Project node ID: `PVT_kwDOA07Kws4AET0c`
- **Work rank** field ID: `PVTF_lADOA07Kws4AET0czhtYwBg`
- **Priority** field ID: `PVTSSF_lADOA07Kws4AET0czgH3pDg`

## Ranking Rules

1. Treat **Priority** as the authoritative first sort key. Never change it while curating **Work rank**, and never infer or assign priority as part of this workflow.

2. Rank independently within each priority bucket. The board's intended order is **Priority** followed by **Work rank** ascending. Do not compare work-rank values across different priority levels.

3. Include active, non-`Done`, non-`Deferred` items. `Todo` is active and must be ranked. Leave historical `Done` items untouched. Keep **Work rank** empty for `Deferred` items; clear a rank only when a current `Deferred` item still has one.

4. Use multiples of 10 for the baseline order: `10`, `20`, `30`, `40`, `50`, and so on. Preserve unique integers and strictly ascending order within each priority bucket. For an insertion:
   - To insert before a current top item, choose a positive integer strictly below that top and preferably the nearest unused value.
   - To insert between neighboring items, choose an unused integer strictly between their values and preferably the nearest such value.
   - To append beyond the current tail, choose the next unused multiple of 10 above that tail.
   - If no such integer is available, propose the smallest practical, user-approved local renumber that preserves relative order and creates a usable gap. Verify that every proposed rank is unique within the target priority bucket; never propose a duplicate rank within that bucket.

5. Prefer a local insertion over reordering a bucket. Do not renumber an entire priority bucket for insertion failure or unless the user explicitly requests that cleanup. Use only the narrowly scoped, user-approved local renumber fallback above.

6. Determine relative order from the issue title and body, labels, dependencies, linked work, recent comments, and the user's current goals. Do not rank merely by issue number or creation date. When the evidence is ambiguous, place the issue after the closest reasonable neighbor and call out the ambiguity in the proposal.

## Maintenance Workflow

1. Collect all project items with each item's project-item ID, content type, title, current **Status**, **Priority**, and **Work rank**. Page completely. For `Issue` and `PullRequest` items, also collect the issue or pull-request number and URL. For `DraftIssue` items, retain the project-item ID and title, mark the row as a draft, and do not require an issue or pull-request number or URL.

2. For machine-readable inventory, use GraphQL and read `status: fieldValueByName(name: "Status")`, `priority: fieldValueByName(name: "Priority")`, and `workRank: fieldValueByName(name: "Work rank")`. Page through every result until `pageInfo.hasNextPage` is `false`; this fully paginated inventory is canonical. A human-readable table, if needed, must be rendered from that completed inventory. Do not use `gh project item-list` for this workflow because its default 30-item limit can silently truncate the board.

3. Sort the resulting ranked active inventory by **Very High**, then **High**, then **Medium**, then **Low**, and within each bucket by numeric **Work rank** ascending. Treat missing numeric values as unranked rather than zero. Exclude **Deferred** from ranked buckets; use its inventory only to identify a stale rank that requires clearing. Treat active items without a **Priority** as unrankable, and call them out for human review rather than inferring a bucket.

4. Produce a concise proposal before changing the live project:
   - Show each proposed set or change with priority, content type, title, project-item ID, current rank, proposed rank, and a one-sentence rationale. For `Issue` and `PullRequest` items, also show the number and URL; for `DraftIssue` items, label the row as `DraftIssue`.
   - Include any `Deferred` rank that needs to be cleared.
   - Omit no-op rows, but summarize the unchanged items.
   - Ask for explicit confirmation before applying a batch of changes. Perform a single, narrowly requested update only after stating the exact item and resulting rank.

5. Apply approved number values with:

   ```bash
   gh project item-edit --id <project-item-id> --project-id PVT_kwDOA07Kws4AET0c --field-id PVTF_lADOA07Kws4AET0czhtYwBg --number <work-rank>
   ```

   Clear an approved `Deferred` rank with the same item, project, and field IDs plus `--clear`.

6. Re-read the changed items and verify each resulting **Work rank**. Report completed mutations and any items that could not be read or updated.
