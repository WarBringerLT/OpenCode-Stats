# PROGRESS

## Status
complete — dashboard UI/UX polish and live llama-server timing are merged; working tree synced to master.

## Goal
- **Objective:** Ship the interactive Overview dashboard and live LLM speed stats, then merge all outstanding work into master.
- **Verify:** `node tests/test_charts.js`, full Python suite, `compileall`, `git diff --check`; merged PRs and published release tags.
- **Scope:** Frontend plus `llama_server_controller` timing parsing only; OpenCode's database stays read-only; no manual `VERSION` bumps.

## Decisions
- Interactive stat cards reuse the delegated `[data-view]` handler; the tokens stat toggles billions/millions in JS state -> smallest diff, keyboard-accessible via `role`/`tabindex`.
- Sidebar icons are inline `currentColor` SVGs -> follow the accent colour in every theme, unlike emoji.
- Live rates are parsed from llama-server log lines (`parse_llama_timing_logs`) and merged into metrics snapshots -> speed stats work even when the metrics endpoint is disabled.
- `VERSION`/`SUPERVISOR_VERSION` stay at master values; published tags are the version source.

## Key files / sources
- `static/js/site.js:llmSpeedText,formatProcessedTokens` — live speed text states and the tokens scale toggle.
- `llama_server_controller.py:parse_llama_timing_logs` — log-line rate extraction merged into snapshots.
- `static/js/llm-console.js:renderLogs` — initial console scroll pinned to the latest log.
- `docs/architecture.md` — auth/session and data-handling contract honoured throughout.

## Done (verified)
- [x] Interactive overview stat cards, SVG sidebar icons and workspace tag move merged as PR #55 — Verified by: CI pass, auto-merge `06f3753`, tag v1.7.4.
- [x] Live llama-server timing rates, "waiting for timing" states and console scroll/wrap fixes merged — Verified by: 103 Python tests OK, `node tests/test_charts.js`, `node --check`, `compileall`.
- [x] Outstanding WIP reconciled against master; stale local `VERSION`/`SUPERVISOR_VERSION` bumps dropped per repo rules.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete.