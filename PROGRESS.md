# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — Tab restructure shipped (PR #47 `badf91d`, v1.6.7). Android "Install app" still refused after the update; server side fully verified installable; service-worker hypothesis disproven. Blocked on owner device-side checks or the exact `chrome://inspect` reason.

## Goal
- **Objective:** Make the dashboard installable as an app on Android Chrome (owner has the CA installed, the site trusted, HTTPS working; Chrome shows "This app cannot be installed" and only offers a plain shortcut). The tab rename / Device Trust move is done and shipped.
- **Verify:** Server-side installability re-verified live (see Done); final evidence is Chrome installing the app, or the exact Installability failure string from `chrome://inspect`.
- **Scope:** No further code changes until the device-side exact reason is known. Any worker must never cache — private stats stay `no-store`.

## Decisions
- Rename is label-only (tab key stays `connectivity`); the Device Trust card is now a full-width row in Site access — shipped in v1.6.7.
- The service worker is not the fix: Chrome dropped the SW requirement for menu installs (Chrome 108 Android / 112 desktop; current Chromium source has no SW check), and the owner's own test — v1.6.7 deployed with the worker, still refused — disproved the June 2026 claim that Android still requires one. The pass-through worker stays (harmless, caches nothing) but is not the lever.
- "This app cannot be installed" (Install disabled, only "Create shortcut") is a WebAPK evaluation/mint refusal, not a manifest failure. Remaining documented causes are device-side: missing Google Play services or no signed-in account (Finsky `unknown_account` → shortcut fallback), unreachable minting server, "Desktop site" mode on (Chrome 158 tablet issue), or an outdated Chrome.
- Server side is proven correct, so no more speculative changes; the next change must be driven by the exact `chrome://inspect` failure string.

## Key files / sources
- `static/service-worker.js`, `static/js/site.js` — pass-through worker + guarded registration (shipped; not the fix).
- `.tls/` cert covers all 8 interface IPs + localhost, valid to 2029 (verified).
- Research: 2026 installability criteria (no SW check); WebAPK minting needs Play services + an account; `chrome://inspect` → Application → Manifest → Installability reports the exact reason.

## Done (verified)
- [x] PR #47 merged (`badf91d`), v1.6.7 published, tag contains the merge commit — Verified by: `git tag --contains`; live `/api/status` reports 1.6.7.
- [x] Live server verified fully installable — Verified by: live HTTPS checks: `/` 200 `text/html`; manifest 200 `application/manifest+json` with every required member; icons 200 `image/png`; worker 200 `text/javascript`; cert SANs cover every interface IP.
- [x] Owner removed old shortcuts, opened a fresh tab, retried on v1.6.7 — still "This app cannot be installed" (owner report).

## Failed / blocked (do not repeat)
- The service worker was not the Android blocker — do not re-add or alter SW criteria as a fix.
- Do not add a caching service worker: it would violate the no-store privacy contract for private stats.
- CA installs are per-device owner actions, verified out of band.

## Next
1. Owner runs the phone checklist: "Desktop site" off; Google Play services present and a Google account signed in; Chrome updated; normal internet at install time.
2. If it still refuses: USB debugging + `chrome://inspect` → Application → Manifest → Installability section; bring back the exact reason string and fix precisely that.
3. Close the effort once the app installs, or record the device limitation and stop.
<!-- When complete, set Status to complete and replace these steps with "None — complete." -->
