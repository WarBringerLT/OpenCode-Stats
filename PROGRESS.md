# PROGRESS

## Status
complete — prompt/generation rates are parsed client-side from a gated compact model-output endpoint.

## Goal
- **Objective:** Parse prompt and generation timing in the client from recent model output, with no live-output polling when no enabled model is desired-running.
- **Verify:** Exact prompt-processing regression, compact authenticated output endpoint, no-model poll suppression, and full Python/compile/JavaScript/diff checks.
- **Scope:** `app.py`, `llama_server_controller.py`, `static/js/site.js`, architecture docs, and focused tests. Preserve local version-file edits and keep them out of the change.

## Decisions
- Treat the detached supervisor as the sole owner of child process state, logs, and metrics; verify every web-process snapshot against supervisor replies.
- Keep polling safe for llama.cpp native idle timers: do not use `/slots` in Native sleep mode unless required to enforce the awake target.
- Keep task activity parsing in the supervisor for lifecycle decisions; move throughput parsing to the client.
- Reuse one gated live-output request that returns the last 20 lines for enabled, desired-running models; client-side rates persist across polls without a new sample.

## Key files / sources
- `llama_server_controller.py:build_command,start,poll_metrics,reconcile` — CLI arguments, process state, sleep and task-activity detection.
- `llama_server_supervisor.py:SupervisorClient,_dispatch,run_supervisor` — RPC transport and detached process ownership.
- `app.py:/api/llm-servers/live-output` — authenticated compact recent-output API.
- `static/js/site.js:loadLlmMetrics,parseManagedTiming,renderManagedCard` and `static/js/llm-console.js` — browser parsing and display.
- `docs/architecture.md:Managed llama-server processes` — lifecycle and security contract.

## Done (verified)
- [x] Existing live speed card persistence follow-up merged as PR #68 — Verified by: GitHub CI success; current branch starts from updated `origin/master`.
- [x] Native sleep and lazy-tensor CLI behavior, output-derived task activity, timeout reporting for unconfirmed sleep, and structured console timing summaries — Verified by: PR #69 merge.
- [x] Client-side prompt/generation extraction from the latest 20 lines, with polling only for enabled desired-running models — Verified by: 112 Python tests, compileall, JavaScript syntax/chart tests, and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
None — implementation complete. Changes are uncommitted; local `VERSION` and `SUPERVISOR_VERSION` edits were preserved and excluded.
