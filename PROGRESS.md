# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — ready-model scheduling now uses llama-server slot activity and sleep state, including when speed metrics are disabled.

## Goal
- **Objective:** Let the supervisor identify sleeping models and verify idle slots without requiring **Collect speed stats**, preventing avoidable waiting/restart loops.
- **Verify:** Cover `/slots` parsing/polling, no-metrics idle decisions, and sleeping-process capacity handling; run the full repository checks.
- **Scope:** Local supervisor controller, focused tests and sleep/slot documentation. Preserve local `VERSION`, `SUPERVISOR_VERSION`, and `Build-Release.bat`; do not publish or merge.

## Decisions
- Poll `/props` for `is_sleeping` and avoid `/slots` while asleep because `/props` is explicitly sleep-safe while `/slots` may wake the model.
- When awake, use `/slots` `is_processing` fields for safe switching; keep optional `/metrics` as a fallback for older builds.
- Sleeping native-mode processes remain available for wake-on-demand but do not count against the ready-model limit. A restart applies new native idle-sleep settings to already-running children.

## Key files / sources
- `llama_server_controller.py:parse_active_slots`, `poll_metrics`, `_reconcile` — state probing and capacity decisions.
- `tests/test_llama_server_controller.py` — synthetic slot/sleep/metrics cases.
- `docs/architecture.md`, `README.md` — documented manager behavior.
- llama.cpp server docs via Context7 — `--sleep-idle-seconds`, `/props.is_sleeping`, and `/slots`.

## Done (verified)
- [x] Added loopback `/slots` parsing/polling independent of speed metrics, using `/props` sleep state without querying `/slots` for sleeping servers — verified by focused tests.
- [x] Switched capacity decisions to treat sleeping processes as non-consuming and to prefer `/slots` over potentially conflicting metrics — verified by idle, active-slot, and asleep-process tests.
- [x] Full repository tests and checks passed: 84 Python tests, `compileall`, JavaScript syntax/chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- Initial process-stop filter matched no process because Windows returned blank `ExecutablePath`; no process was stopped by that command. Avoid that filter.

## Next
None — complete.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
