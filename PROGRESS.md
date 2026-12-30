# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — guarded kill-all refreshes stale detached supervisor code after all matching processes are stopped.

## Goal
- **Objective:** Add a red, confirmed dashboard action that disables all managed definitions and force-stops all matching Windows processes without letting the supervisor restart them; refresh a detached stale supervisor after a successful kill.
- **Verify:** Test confirmation/authentication, persistent managed disablement, supervisor synchronization ordering/restart, static no-shell process invocation, and no-process idempotence; run project checks.
- **Scope:** Managed LLM server UI/API, supervisor synchronization, tests, docs. Preserve local `VERSION`, `SUPERVISOR_VERSION`, and `Build-Release.bat`; do not include those release edits.

## Decisions
- Require both a modal acknowledgement and an encrypted API `confirm: true` flag.
- Persist all managed definitions disabled/not-desired and get supervisor acknowledgement before invoking fixed-argv Windows `taskkill.exe`.
- Serialize supervisor watchdog reconciliations with explicit desired-state updates so a stale watchdog snapshot cannot relaunch a process after kill-all.
- After a successful global kill, retire the detached supervisor; lazily start a fresh supervisor on the next explicit server action so dashboard updates do not leave old scheduler code running.
- On failures, leave managed definitions disabled and report the incomplete kill rather than risk autorestart.

## Key files / sources
- `templates/index.html`, `static/js/site.js`, `static/css/llm-servers.css` — red button and confirmation dialog.
- `app.py:llama_servers_kill_all`, `kill_all_llama_server_processes` — encrypted endpoint and Windows process termination.
- `llama_server_supervisor.py:SupervisorService` — watchdog/desired-state synchronization.
- `tests/test_app.py`, `tests/test_llama_supervisor.py` — guardrail and process-control coverage.

## Done (verified)
- [x] Added the red action and confirmation dialog with explicit checkbox acknowledgement.
- [x] Added an authenticated, encrypted-confirmation endpoint that persists disabled/not-desired state, synchronizes with the supervisor, then invokes fixed-argv `taskkill.exe` without a shell.
- [x] Serialized dashboard changes and supervisor reconcile/start operations to prevent stale watchdog desired state from restarting managed processes during kill-all.
- [x] A successful kill retires the detached supervisor; the next explicit server action lazily starts a fresh worker. Failure to retire it is reported without re-arming definitions.
- [x] Full verification passed: 88 Python tests, `compileall`, both JavaScript syntax checks, chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
