# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — native-sleep mode now tracks a max-awake-model limit and restarts excess models into short-delay standby.

## Goal
- **Objective:** Keep all enabled/desired native-sleep processes launched; when awake models exceed the limit, restart confirmed-idle excess models with short idle sleep.
- **Verify:** Cover idle excess restart, no interruption of active/unverified models, cooldown/no-loop behavior, all-server startup, visible processing/standby state, switch-mode behavior, and full project checks.
- **Scope:** LLM manager scheduler, status UI, docs and focused tests. Preserve local `VERSION`, `SUPERVISOR_VERSION`, and `Build-Release.bat`; do not include those release edits.

## Decisions
- Native sleep's `--sleep-idle-seconds` loads a model at process startup, then unloads after idle; it is not cold/on-demand startup.
- `/slots` polling is reactive because direct server endpoints can accept concurrent requests before the watchdog sees them. Never interrupt active inference; defer excess restarts when all candidates are active or activity is unverified.
- Preserve Dashboard switch mode's safe idle-only ready-process cap.

## Key files / sources
- `llama_server_controller.py:LlamaServerController._reconcile` — native startup vs dashboard-switch capacity behavior.
- `static/js/site.js`, `templates/index.html`, `static/css/llm-servers.css` — awake, processing and standby state.
- `docs/architecture.md`, `README.md` — native sleep and reactive max-awake contract.
- `tests/test_llama_server_controller.py` — scheduler behavior.

## Done (verified)
- [x] Native mode starts all desired processes, restarts confirmed excess-awake models with a five-second sleep timeout, and suppresses restart loops until sleep confirmation.
- [x] Unit tests prove idle excess restart without interrupting active models; switch mode retains its prior cap behavior.
- [x] Full checks passed: 90 Python tests, `compileall`, JavaScript syntax/chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
1. Publish the verified follow-up on the feature PR when authorized; preserve local release edits and exclude them from the PR.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
