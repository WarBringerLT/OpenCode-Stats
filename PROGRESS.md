# PROGRESS

## Status
active — Milestone 2 editor/card/console host routing verified; dashboard PR pending CI.

## Goal
- **Objective:** Manage local and approved agent-hosted LLM definitions from the normal dashboard editor and cards.
- **Verify:** 225 Python tests, compileall, JS syntax/chart/agent-UI checks, diff audit and CI PR matrix; actual remote GPU/service validation remains a later milestone.
- **Scope:** Dashboard/server/UI only. Agent runtime is in `OpenCode-Stats-agent` and its required operations are already merged (PR #3). No remote path interpretation on dashboard OS, no local fallback, no replay or model-file deletion; preserve original checkout and private data.

## Decisions
- Milestone 1 backend PR #76 merged (`b9a36b6`) and tracker PR #77 merged (`6e28f69`); this branch `feat/editor-target-routing` starts from current `origin/master`.
- `remote_execution: true` reports dashboard support; per-agent eligibility still requires approved, online `operations_v1` presence.
- Remote start/stop/enable/disable update persisted desired definitions and enqueue full-host reconcile; restart uses an operation; delete uses the saved-definition endpoint. Queued is not applied.
- Resource discovery and console use existing bounded agent operations. Editor generations suppress stale cross-host results; remote console samples ten recent lines/server in memory.

## Key files / sources
- `docs/agent-roadmap.md` §3 — acceptance checklist.
- `docs/architecture.md` — host-aware routing and delivery semantics.
- `static/js/site.js`, `static/js/llm-console.js` — editor, cards and console.
- `agent_definitions.py`, `agent_sync.py`, `app.py` — validation and delivery contracts.

## Done (verified)
- [x] Milestone 1 merged/released; 225-test backend baseline.
- [x] Backend capability and stale 409 text updates; 44 targeted agent tests and 9 target tests pass.
- [x] Normal editor, cards and console target routing implemented; `node --check` for both scripts and `node tests/test_agent_ui.js` pass, including remote target retention, stale discovery, persisted stop and Agents-view host mismatch rejection.
- [x] Full 225-test Python suite, compileall, chart suite and `git diff --check` pass. Interpreter-shutdown watchdog warning remains non-fatal.

## Failed / blocked (do not repeat)
- Remote hardware/service acceptance is not validated by synthetic tests; roadmap §4 and later milestones remain open.

## Next
1. Let owner CI verify and auto-merge the tested dashboard PR head. Do not manually merge or publish.
2. Continue roadmap §4 runtime resilience in a separate milestone after this PR.
