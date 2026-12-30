# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — Site access implemented and locally verified; pushed as PR #45, awaiting CI auto-merge and the release workflow.

## Goal
- **Objective:** Let the owner choose the HTTPS bind address (loopback, one active IPv4 interface including VPN, or `0.0.0.0`) and port in a new Site access Configuration tab, with warnings before saving, a separate restart prompt, and a new site certificate under the same CA when the IP changes.
- **Verify:** Full Python suite, compileall, JS syntax/logic checks, browser preview of the two-step confirmation flow, and a staged-path audit that excludes certificates, keys and data.
- **Scope:** `site_access.py` (new), `app.py`, `run.py`, `tls_manager.py`, watchdog/owner-reset scripts, Configuration UI/CSS, tests, README, architecture docs. Do not touch OpenCode's source database; keep `.tls/` material out of Git.

## Decisions
- Site access lives in the existing encrypted app configuration (`site_access` key, v1 config AAD); explicit `OPENCODE_STATS_HOST`/`OPENCODE_STATS_PORT` env overrides win for recovery and lock the UI editor.
- Only loopback, wildcard, or currently assigned up IPv4 interfaces are selectable; saved values are validated against the live interface list on save and on the startup read.
- When the bind IP needs new SANs, reissue only the public leaf certificate under the existing local CA (CA cert/key and server key untouched, atomic replace); custom TLS certificates are never rewritten.
- Site access has its own reviewed save flow (confirm dialog → save → separate restart prompt), apart from the general Configuration save.
- IPv6 stays an env-override-only path (bracketed Hypercorn bind, family-aware probes); the UI lists IPv4.

## Key files / sources
- `site_access.py` — interface enumeration, validation, read-only encrypted startup read, env overrides.
- `app.py` — `/api/site-access` GET/PUT, settings normalization, active-bind status.
- `tls_manager.py` — `ensure_leaf_addresses` (SAN reissuance under the CA), hooked into `server_credentials`.
- `run.py`, `scripts/windows_autostart.py`, `scripts/reset_owner.py` — bind-aware launch, watchdog probe and stopped-service check.
- `templates/index.html`, `static/js/site.js`, `static/css/configuration.css` — tab, dialogs, responsive layout.
- `tests/test_tls.py`, `tests/test_app.py`, `tests/test_charts.js` — coverage.

## Done (verified)
- [x] Prior effort closed: guarded native `/slots` polling merged as PR #44 (`944f105`, `57ca96c`).
- [x] CA download onboarding, certificate/release exclusion, Configuration tabs and the snowfall card (`f7f1469`, `5cbe660`, `f3c3b51`, `2d33a64`).
- [x] Site access implemented: interface/port picker with per-address risk advice, encrypted save with availability pre-check, startup bind, leaf reissuance, watchdog/reset port awareness. 101 tests OK, `compileall`, `node --check`, chart/config logic tests and `git diff --check` pass; browser preview confirmed the review and restart dialogs, tab switching and responsive layout; staged-path audit found no certificates, keys or data files.
- [x] Branch pushed and PR #45 opened against `master` (owner approved); the auto-merge workflow merges it once CI passes, then dispatches the release.

## Failed / blocked (do not repeat)
- One earlier full-suite run hit a SQLite handle leak in a new test (fixed by closing the handle) plus an intermittent HTTPS startup failure; isolated and subsequent full runs pass.

## Next
1. Confirm PR #45's CI auto-merges and the release workflow publishes the merged version; if Actions cannot publish, use the `Build-Release.bat` fallback after checking existing tags.
<!-- When complete, set Status to complete and replace these steps with “None — complete.” -->