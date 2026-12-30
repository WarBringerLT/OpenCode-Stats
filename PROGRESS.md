# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — Configuration tab restructure (Endpoint Monitoring rename, Device Trust moved to Site access) plus a pass-through service worker for Android "Install app" implemented on `fix/config-tab-endpoint-monitoring`; verification pending, then PR/auto-merge/release.

## Goal
- **Objective:** Rename the "Connectivity & trust" Configuration tab to "Endpoint Monitoring", move the Device Trust (CA download) card into the Site access tab, and make the PWA installable as an app on Android Chrome (owner has the CA installed and the site trusted, but Chrome offers no "Install app").
- **Verify:** Full Python suite, compileall, `node --check`, chart tests, `git diff --check`; live check that `/static/service-worker.js` is served and the manifest/icons still pass.
- **Scope:** `templates/index.html`, `static/css/configuration.css`, `static/service-worker.js` (new), `static/js/site.js`, tests, docs, PROGRESS.md. The service worker must never cache — private stats stay `no-store`. Keep internal tab keys unchanged (saved sessionStorage state must not break).

## Decisions
- Rename is label-only: the tab key stays `connectivity` (site.js valid list, `data-config-tab`, test fixtures) so remembered tab state and tests survive; panel heading/eyebrow follow the new label and the card eyebrow becomes "MODEL ENDPOINTS" to avoid duplication.
- Device Trust card moves into `.site-access-layout` as a full-width (`grid-column:1/-1`) third row; IDs `config-ca-open`/`config-ca-unavailable` move with it, so no JS rewiring is needed.
- Android install fix: Chrome's install-prompt algorithm still expects a real fetch handler (empty no-op handlers are ignored; Chrome 108+ removed the SW requirement only for menu installs, but a June 2026 real-device report shows Android still falls back to a plain shortcut without one). Mitigation: `static/service-worker.js` forwards every request untouched (`respondWith(fetch(request))`), installs no cache, registered only in a secure context with a silent catch. CSP needs no change (`script-src 'self'` covers worker-src fallback); `/static/` is already public so registration works pre-sign-in.

## Key files / sources
- `templates/index.html` — tab label, panel intro, card relocation.
- `static/service-worker.js`, `static/js/site.js` — pass-through worker + guarded registration.
- `tests/test_app.py` — panel control expectations moved; PWA test now asserts the worker is served, has a fetch handler, no `caches.`, and is registered by site.js.
- `docs/architecture.md` — tab list, Device Trust placement, service-worker paragraph.

## Done (verified)
- [x] Prior effort closed: cert-coverage hardening shipped as PR #46 (`aa03647`), released v1.6.6; owner confirmed the phone trusts the site over the LAN — Verified by: tag containing the merge commit; owner report.
- [x] Tab rename + card move implemented — Verified by: grep shows no stale "Connectivity" labels; pending full test run.
- [x] Pass-through service worker + registration + tests + docs implemented — Verified by: pending full test run.

## Failed / blocked (do not repeat)
- An earlier CA install never reached this machine's stores -> treat CA installs as per-device owner actions, verified out of band.
- Do not add a caching service worker: it would violate the no-store privacy contract for private stats.

## Next
1. Run the verification suite; fix anything red; commit, push, open the PR, confirm auto-merge + release.
2. Owner follow-up after release: update the live install, reopen the site on the phone and retry Chrome ⋮ menu → "Install app" (a previously installed home-screen shortcut may need removing first); if Chrome still offers only a shortcut, the blocker is device-side (check `chrome://inspect` installability via remote debugging or try a hostname origin).
<!-- When complete, set Status to complete and replace these steps with "None — complete." -->