# PROGRESS

## Status
complete — managed llama-server output, live speed metrics, and sleep/wake reporting now stay consistent across supervisor, API, and browser.

## Goal
- **Objective:** Make managed llama-server lifecycle state and live console/speed reporting consistent and responsive from child process through supervisor, API, and WebUI.
- **Verify:** Focused regressions plus full Python, compile, JavaScript, and diff checks.
- **Scope:** `llama_server_controller.py`, `llama_server_supervisor.py`, relevant `app.py` routes, managed-server/console frontend, and tests. Keep OpenCode source DB read-only; preserve local version edits; no release/version changes.

## Decisions
- Treat the detached supervisor as the sole owner of child process state, logs, and metrics; verify every web-process snapshot against supervisor replies.
- Keep polling safe for llama.cpp native idle timers: do not use `/slots` in Native sleep mode unless required to enforce the awake target.
- Use captured console output as the throughput source of truth when available, and keep gauges stable when a poll has no newer sample.

## Key files / sources
- `llama_server_controller.py:build_command,start,poll_metrics,reconcile` — CLI arguments, process state, sleep detection, and output-derived rates.
- `llama_server_supervisor.py:SupervisorClient,_dispatch,run_supervisor` — RPC transport and detached process ownership.
- `app.py:/api/llm-servers/metrics,/api/llm-servers/{id}/logs` — authenticated API boundary.
- `static/js/site.js:loadLlmMetrics,renderManagedCard` and `static/js/llm-console.js` — live card/console updates.
- `docs/architecture.md:Managed llama-server processes` — lifecycle and security contract.

## Done (verified)
- [x] Existing live speed card persistence follow-up merged as PR #68 — Verified by: GitHub CI success; current branch starts from updated `origin/master`.
- [x] Native sleep and lazy-tensor CLI behavior, output-derived task activity/rates, timeout reporting for unconfirmed sleep, compact batched metrics snapshots, and structured console timing summaries — Verified by: `python -m unittest discover -s tests -v` (111 tests), `python -m compileall -q app.py analytics.py recovery.py run.py scripts tests`, `node --check static/js/site.js`, `node --check static/js/llm-console.js`, `node tests/test_charts.js`, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete. Local `VERSION` and `SUPERVISOR_VERSION` edits remain untouched and uncommitted.
