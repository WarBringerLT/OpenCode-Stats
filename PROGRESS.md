# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — guarded native `/slots` polling is implemented and local checks pass; hosted PR checks are next.

## Goal
- **Objective:** Let native idle timers expire by avoiding sleep-resetting `/slots` polls except while awake count exceeds the target.
- **Verify:** Confirm the supervisor polls `/props` continuously but `/slots` only for over-target Native sleep and never on a standby-transition process; preserve Dashboard switch polling and all existing safety checks.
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
- [x] Prior max-awake scheduler change merged as PR #43; screenshots confirmed `--sleep-idle-seconds 5` reached the standby child while `/props` remained awake.
- [x] Native mode now skips `/slots` at/below the awake limit and for standby-transition children; `/props` and optional `/metrics` remain polled.
- [x] Added regression coverage; full checks pass: 92 Python tests, `compileall`, JavaScript syntax/chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
1. Publish the verified polling fix on a follow-up PR from current `origin/master`.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
