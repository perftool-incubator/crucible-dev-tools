---
description: Analyze crucible logs to debug failed runs or commands
---

Analyze crucible logs to debug a failed run or command.

## Instructions

1. **Prompt for configuration** using `AskUserQuestion`:

   **Question: Session selection**
   - Header: "Session"
   - Question: "Which session(s) should be analyzed?"
   - Options:
     - **Last**: "Most recent session"
     - **Last N**: "A chosen number of recent sessions"
     - **Specific**: "A session with a specific ID"
     - **Since**: "Sessions from a chosen time range"
   - Default: Last

2. **Process the answer:**
   - If "Last": analyze the most recent session
   - If "Last N": ask a separate follow-up question for the count, require an integer from 1 through 50, and analyze that many recent sessions
   - If the requested count is not an integer from 1 through 50, ask a follow-up for a valid count; do not process an unbounded session list
   - If "Specific": ask a separate follow-up question for the exact session ID, then analyze that session
   - If "Since": ask a separate follow-up question for a time range (for example, `1h`, `2d`, or `YYYY-MM-DD`), then analyze sessions from that time
   - Treat the initial answer as the selection mode only; it does not contain the count, ID, or time range. Do not continue until the required follow-up value is supplied.
   - Resolve the selection to one or more exact `session_id` values before gathering diagnostics. For "Since", compare the session timestamps to the requested range.
   - Validate every follow-up value before continuing: counts must be integers from 1 through 50, session IDs must be nonempty, and time ranges must use `[1-9][0-9]*[hdw]` or `YYYY-MM-DD` syntax. Ask again for invalid input; do not guess.
   - Before running Crucible commands, verify `command -v crucible` resolves to the expected wrapper. If it does not, fix `PATH` as required by the repository instructions; do not invoke the binary by an absolute path.

3. Resolve and show only the selected session entries. `crucible log sessions` has no built-in limit, so do not send its unfiltered output to the diagnostic context:
   ```
   crucible log sessions --sort timestamp --order desc --format json | sed -n '1p'
   ```
   For "Last N", use the same command with `sed -n "1,${last_n}p"` and the validated `last_n` value from 1 through 50. For "Specific", use the supplied ID directly and inspect its targeted log output instead of listing all sessions. For "Since", filter the JSON-lines output locally by its `timestamp` field, then retain only the 50 most recent matching entries because the command already sorts sessions in descending timestamp order; pipe the filtered output through `sed -n '1,50p'`. If more than 50 sessions match the requested range, report that older matching sessions are omitted. Use each selected entry's `session_id`, `timestamp`, and `command` fields to guide diagnosis.

   **Multi-session analysis:** Keep single-session analysis in the main session. When two or more exact session IDs are selected, split them into batches of at most 10 sessions and spawn up to five read-only diagnostic agents. Give each agent its exact session IDs, timestamps, commands, the Crucible wrapper and `PATH` verification rule from step 2, applicable repository instructions, and the bounded diagnostic instructions in steps 4 and 5.

   Each agent must return a structured per-session summary containing:
   - Session ID
   - Command and timestamp
   - Duration
   - Key errors with context
   - Pipeline stage
   - Relevant artifacts
   - Suggested next steps

   The main session must synthesize common failure patterns and root-cause hypotheses. Diagnostic agents must not modify files, remove images, stop services, or perform cleanup.

4. For the target session(s), gather diagnostic information:

   **Check for errors:**
   ```
   crucible log view sessionid <session-id> --stream stderr --tail 50
   ```

   **Check the end of the session for exit status:**
   ```
   crucible log view sessionid <session-id> --tail 30
   ```

   **Search for common failure patterns:**
   ```
   crucible log view sessionid <session-id> --grep "(?i)(error|fail|abort|timeout)" --tail 50
   ```
   Run each query for every selected session ID. The failure-pattern search is limited to 50 matching lines per session.

5. If a run session is identified, also check:

   Find that session's run directory by matching the session ID suffix (run directories are named `<benchmark>--<timestamp>--<session-id>`):
   ```
   find /var/lib/crucible/run -mindepth 1 -maxdepth 1 -type d -name "*--<session-id>" -print
   ```
   Use the matching directory in the artifact paths below for each selected run session. If there is no match, skip the run artifacts for that session. Do not use the `latest` symlink for a selected historical session.

   **Run result summary:**
   ```
   cat <run-directory>/run/result-summary.txt
   ```

   **Endpoint logs (for kube/remotehost failures):**
   ```
   for endpoint_dir in <run-directory>/run/endpoint/*; do
       [ -d "$endpoint_dir" ] || continue
       plain_log="$endpoint_dir/endpoint-stderrout.txt"
       compressed_log="${plain_log}.xz"
       if [ -f "$plain_log" ]; then
           cat "$plain_log"
       elif [ -f "$compressed_log" ]; then
           xzcat "$compressed_log"
       fi
   done | grep -i "error\|fail\|abort\|timeout" | tail -20
   ```
   Endpoint logs may still be plain text while a run is active. Prefer the `.txt` file when present, fall back to `.txt.xz` after compression, and skip endpoints without either file. The search shows at most 20 matching lines.

   **Roadblock timeouts:**
   ```
   for endpoint_dir in <run-directory>/run/endpoint/*; do
       [ -d "$endpoint_dir" ] || continue
       plain_log="$endpoint_dir/endpoint-stderrout.txt"
       compressed_log="${plain_log}.xz"
       if [ -f "$plain_log" ]; then
           cat "$plain_log"
       elif [ -f "$compressed_log" ]; then
           xzcat "$compressed_log"
       fi
   done | grep -i "roadblock.*timeout\|CRITICAL" | tail -20
   ```
   This search uses the same plain-file preference and compressed-file fallback, and shows at most 20 matching lines.

   **Controller and engine logs:**
   - Inspect available controller, engine, and endpoint log files under the selected run directory.
   - Prefer plain-text files, fall back to their `.xz` equivalents, and skip files that are absent.
   - Search for the same bounded error patterns and show at most 50 matching lines per log source.
   - Use these logs when the endpoint logs do not identify the failing pipeline stage.

6. Present findings as a summary:
   - What command was run and when
   - Session duration
   - Key errors found (with context lines)
   - Where in the pipeline the failure occurred (image sourcing, deployment, execution, post-processing, indexing)
   - Suggested next steps for investigation
