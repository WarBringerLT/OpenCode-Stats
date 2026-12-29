# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — implementation, tests and docs complete; committed `6003dca`, merged latest master (loading screen, `e22c74b`), PR #30 opened; tracking required CI and auto-merge/release.

## Goal
- **Objective:** Add an opt-in "Trust this device" checkbox to the OpenCode Stats login with a themed tooltip (hover on desktop, tap on mobile); ticking it issues a persistent auto-login credential valid for at most 72 hours, and "Log Out" invalidates it.
- **Verify:** Synthetic Python tests for the trusted-device lifecycle; compileall; JS syntax/charts checks; `git diff --check`; scoped diff/security audit; hosted PR CI and merge/release status.
- **Scope:** Work on `feat/trusted-device-login` from `origin/master` (`fffa990`) in a separate worktree; preserve the dirty main checkout; no cookies, no secrets, raw bearer/session keys never in localStorage.

## Decisions
- Trusted credential is a distinct 32-byte random token; the server stores only an HMAC digest keyed with `data/secret.key` (domain `trusted-device:`) plus an absolute 72h expiry (`TRUST_TTL`) in `trusted_devices` — never the token itself.
- Browser stores the credential in IndexedDB (not localStorage/sessionStorage); each auto sign-in performs a fresh ECDH handshake and receives a new 30-minute session, so trusted login never reuses or extends session keys.
- Revocation: logout (credential carried in the encrypted payload), owner password change, and recovery/owner reset delete rows; inactivity expiry does not. Rejection is 401 `code:"trusted_expired"`; the client drops the stored credential only on that explicit rejection, never on network errors.
- Tooltip is themed via `--accent`, shown on hover/focus (desktop) and click/tap (mobile), and hidden in setup/recovery modes.

## Key files / sources
- `app.py` — `trusted_devices` table, `TRUST_TTL`, `issue_session`, `/api/trust/login`, `/api/trust/revoke`, login/logout/password-change/setup changes.
- `recovery.py` — owner reset deletes `trusted_devices` rows.
- `static/js/site.js` — `trustStore` (IndexedDB), `restoreTrustedDevice`, tooltip handlers; `templates/index.html` + `static/css/site.css` — form option and themed tooltip.
- `tests/test_app.py` — trusted-device lifecycle tests.
- `docs/architecture.md` — "Trusted devices" security contract; `README.md` — user-facing summary.

## Done (verified)
- [x] Implemented server and client trusted-device flow with themed tooltip — Verified by: full diff review; consistent wiring across app.py, site.js, index.html and site.css.
- [x] Added synthetic tests (login issues credential; trust login yields a working fresh session; absolute 72h expiry; flag validation; logout/password-change/reset revocation; raw credential never stored) — Verified by: `python -m unittest discover -s tests -v` (66 tests, OK).
- [x] Ran repository checks — Verified by: `compileall`, `node --check static/js/site.js`, `node tests/test_charts.js`, and `git diff --check` all clean.
- [x] Updated `README.md` and `docs/architecture.md` — Verified by: diff review.
- [x] Audited the staged diff (9 in-scope files, no secrets/data), committed `6003dca`, pushed, and opened PR #30 — Verified by: `gh pr create` output and clean pre-commit audit.
- [x] Merged `origin/master` (`9f785c4`, PR #29 loading screen) and resolved the `site.js` login/restore-flow conflicts by combining `acceptSession`/`unlockDashboard` with master's `loadingStage`/`authenticated` handling — Verified by: re-run of 66 Python tests, compileall, `node --check`, chart and loading-screen JS tests, `git diff --check`.

## Failed / blocked (do not repeat)
- `python -m unittest tests.test_app` fails (tests directory is not a package); use `python -m unittest discover -s tests -p test_app.py -k <name>` instead.

## Next
1. Track PR #30 required CI, automatic merge, and release status; fix branch-caused CI failures if any.
2. Close this task checkpoint after the hosted outcome is verified.