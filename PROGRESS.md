# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — supervisor version is independently displayed and release-bumped; JavaScript initialization tolerates stale templates that lack newer editor controls.

## Goal
- **Objective:** Fix the dashboard startup regression caused by a stale template and expose a separately incremented supervisor version in Settings.
- **Verify:** Check stale-template controls are optional, status API returns the version, release archives roll `1.9 → 2.0`, and run the focused/full checks.
- **Scope:** Local supervisor process and authenticated loopback RPC, Flask controller integration, lifecycle tests/docs, existing LLM UI. Do not alter the user's existing `VERSION` edit.

## Decisions
- Use accessible tab semantics and keyboard arrow/Home/End navigation; preserve current endpoint and managed-server API operations.
- Supervisor binds only to loopback and uses TLS 1.2+ mutual authentication with a per-install certificate/private key derived from local `secret.key`, plus an HMAC bearer proof. Web process restart must not stop its children. Independent supervisor/host termination is not a dashboard-restart guarantee.
- Discover options by invoking only the user-selected executable with shell-free, 15-second `--version`/`--help`; surface high-impact/secret flags with warnings. Persist option arrays inside encrypted config.
- Keep theme colors token-driven so all existing accent/theme modes inherit the redesign.

## Key files / sources
- `templates/index.html` — three LLM dashboard panels and tab controls.
- `static/js/site.js` — tab state, navigation, conditional refresh and existing managed/monitor operations.
- `static/css/llm-servers.css` — responsive themed control-room presentation.
- `llama_server_controller.py`, `llama_server_supervisor.py` — child runtime ownership and local RPC boundary.
- `tests/test_llama_server_controller.py`, `tests/test_llama_supervisor.py` — option discovery, argv, mTLS and restart continuity tests.
- `docs/architecture.md` — documented service-restart boundary.

## Done (verified)
- [x] Added three themed, responsive tabs; moved the managed-server and endpoint-monitor surfaces into their own panels, added status summary and keyboard navigation, preserved existing routes/actions, and separated duplicate sleep-setting IDs. Verified by: HTMLParser check (3 matching tabs/panels, no duplicate IDs), `node --check`, chart tests, and diff review.
- [x] Documented the Python restart limitation. Verified by: `LlamaServerController` keeps process handles and console lines in memory and `create_app` creates a fresh controller each startup.
- [x] Added discovered binary options, exact context/reasoning controls, multi/repeated argument preservation, review warnings and stop/restart when saved settings change. Installed binary reported `1.2.0-dev (build 13710, commit 5090ef288)`; 277 options parsed from four sections.
- [x] Replaced plaintext supervisor RPC with loopback mTLS plus HMAC authentication; verified missing-client-certificate rejection and supervisor reuse continuity.
- [x] Repository checks passed: 77 Python tests, `compileall`, JS syntax/chart tests and `git diff --check`.
- [x] Made new LLM editor controls optional when an older/cached template is served, so a missing exact-context input no longer aborts page initialization.
- [x] Added a separate supervisor version (`1.1` starting value), Settings display, release-archive progression and rollover (`1.9 → 2.0`).

## Failed / blocked (do not repeat)
- None.

## Next
None — complete.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->
