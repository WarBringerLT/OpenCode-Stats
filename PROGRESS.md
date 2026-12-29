# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — session persistence, auto-reload and the signed-out overlay are implemented and locally verified; PR pending.

## Goal
- **Objective:** Server restarts/updates no longer sign open tabs out (sessions survive the restart and the automatic hard refresh), updated builds are picked up without a manual cache reset, and an expired session returns the tab to sign-in with an inactivity overlay.
- **Verify:** `python -m unittest discover -s tests`, `python -m compileall -q …`, `node --check static/js/site.js`, `node tests/test_charts.js`, `git diff --check` all pass; hosted PR CI passes.
- **Scope:** branch `feat/session-survives-updates` off `origin/master`. No manual VERSION bump; do not stage the pre-existing unstaged `VERSION` (1.2.0→1.2.9) or line-ending-noise files.

## Decisions
- Server stores each session key encrypted at rest (`sessions` table: token HMAC + wall-clock expiry + AES-256-GCM blob keyed from `secret.key` + account verifier, domain-separated from config, AAD = token hash) so restarts resume without re-login; tokens are never stored verbatim. -> mirrors the config-vault pattern; fail-closed because owner reset deletes the account row and all session rows.
- Expiry switched from `time.monotonic()` to `time.time()` so persisted expiry is meaningful across restarts; renewed expiry persisted at most once per 60s (`SESSION_SAVE_INTERVAL`).
- Browser keeps token + raw session key in per-tab `sessionStorage` (cleared on tab close, sign-out, expiry); `sessionKeyFrom` now returns raw bytes alongside the non-extractable CryptoKey.
- Cache busting via content-hash `?v=` query params on static URLs (computed in `create_app`); `/api/stats/fingerprint` now carries `version`, and a version change under an open tab triggers `location.reload()` — covers restarts not initiated from the UI.
- 401s from the session guard carry `code:"session_expired"`; the client clears the stored session, shows the sign-in page and a `#session-lost-dialog` (styled after `.changelog-dialog`) that closes only via Ok.
- Docs (`README.md`, `docs/architecture.md`, `AGENTS.md`) updated to state the new model and the at-rest/XSS tradeoff transparently.

## Key files / sources
- `app.py` — `sessions` table, `token_digest`/`session_vault_key`/`save_session`/`delete_session`/`load_persisted_sessions`, wall-clock `guard()`, `fail(code=…)`, fingerprint `version`, `asset_versions()` template injection.
- `recovery.py:stage_recovery` — deletes persisted session rows in the reset transaction.
- `static/js/site.js` — `storeSession`/`clearStoredSession`/`restoreStoredSession`, `expireSession`, version-change reload in `pollFingerprint`, boot restore flow.
- `templates/index.html`, `static/css/site.css` — versioned asset URLs, `#session-lost-dialog`.
- `tests/test_app.py` — restart/logout/expiry persistence, at-rest encryption, `session_expired` code, fingerprint version + versioned assets.
- `docs/architecture.md` "Session persistence" — contract and accepted tradeoff.

## Done (verified)
- [x] Server session persistence + wall-clock expiry + fail-closed reset wiping — Verified by: new/updated tests (session survives restart; logout and expiry do not; key not readable at rest; unknown token returns `session_expired`), 31 tests pass.
- [x] Client sessionStorage restore + 401 overlay + auto-reload on version change — Verified by: `node --check`, `node tests/test_charts.js`, compileall, `git diff --check` clean.
- [x] Docs/AGENTS boundary updated to the new model — Verified by: grep for stale memory-only claims (only historical TASKS.md remains, marked historical).

## Failed / blocked (do not repeat)
- None.

## Next
1. Commit only the feature files (exclude VERSION and CRLF-noise files), push branch, open PR; confirm hosted CI passes.
2. After merge, confirm the release publishes and verify a live service restart keeps an open tab signed in.