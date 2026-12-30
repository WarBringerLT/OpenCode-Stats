# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — native-sleep mode launches all desired managed servers and reports processing versus standby without stopping models to enforce a ready-process cap.

## Goal
- **Objective:** In native-sleep mode, keep every enabled/desired server process launched and let llama.cpp independently sleep/wake it; show active slot usage instead of stopping models to enforce a ready-process cap.
- **Verify:** Confirm all native desired models start with manager sleep settings, no in-flight/native processes are stopped by the target, processing/standby is reflected in the UI, switch mode keeps existing cap behavior, and run project checks.
- **Scope:** LLM manager scheduler, status UI, docs and focused tests. Preserve local `VERSION`, `SUPERVISOR_VERSION`, and `Build-Release.bat`; do not include those release edits.

## Decisions
- Native sleep's `--sleep-idle-seconds` loads a model at process startup, then unloads after idle; it is not cold/on-demand startup.
- `/slots` polling is observational for native mode because direct server endpoints can accept concurrent requests before the watchdog sees them. Never interrupt active inference to satisfy the target.
- Preserve Dashboard switch mode's safe idle-only ready-process cap.

## Key files / sources
- `llama_server_controller.py:LlamaServerController._reconcile` — native startup vs dashboard-switch capacity behavior.
- `static/js/site.js`, `templates/index.html`, `static/css/llm-servers.css` — concurrent processing and standby state.
- `docs/architecture.md`, `README.md` — native sleep and observational-target contract.
- `tests/test_llama_server_controller.py` — scheduler behavior.

## Done (verified)
- [x] Native mode now launches every enabled/desired server and leaves sleep/wake to each server's configured native idle timer; Dashboard switch retains its ready-process cap.
- [x] Managed cards show Processing, Standby, idle slot-clear, or unverified activity. The summary reports observed processing count and whether the target is exceeded.
- [x] Updated UI and docs to state that the native-mode target is observational for direct endpoints and does not interrupt in-flight requests.
- [x] Full checks passed: 89 Python tests, `compileall`, JavaScript syntax/chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
