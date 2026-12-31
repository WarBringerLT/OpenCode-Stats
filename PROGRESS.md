# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active - Compared the working GTABase map PWA with OpenCode Stats and found a concrete scope mismatch: GTABase's worker controls its app path, while ours defaulted to `/static/` and could not control manifest start URL `/`. Root scope alignment is implemented on `fix/pwa-service-worker-scope`; verification and PR pending.

## Goal
- **Objective:** Make the dashboard installable as an app on Android Chrome (owner has the CA installed, the site trusted, HTTPS working; Chrome shows "This app cannot be installed" and only offers a plain shortcut). The tab rename / Device Trust move is done and shipped.
- **Verify:** Server-side installability re-verified live (see Done); final evidence is Chrome installing the app, or the exact Installability failure string from `chrome://inspect`.
- **Scope:** Align the service worker scope with the manifest's root start URL, without caching. Do not claim this is the confirmed Android blocker; if it still fails after release, continue with device-side diagnostics.

## Decisions
- Rename is label-only (tab key stays `connectivity`); the Device Trust card is now a full-width row in Site access — shipped in v1.6.7.
- Chrome dropped the service-worker requirement for menu installs (Chrome 108 Android / 112 desktop; current Chromium source has no SW check), and the owner's v1.6.7 retry still refused. Therefore the worker's presence is not proven to be the blocker. New comparison found its effective `/static/` scope did not cover `/`; align it as a concrete configuration mismatch, not a guaranteed fix.
- GTABase map PWA comparison: map's manifest scope/start URL are `/gta-6/map/`, and its active worker registration controls that path. Its manifest also has a separate maskable icon, while OpenCode Stats currently declares only regular icons. GTABase is publicly hosted on a normal DNS hostname; OpenCode Stats is LAN-hosted behind a user-installed CA, which remains another device/browser difference.
- "This app cannot be installed" (Install disabled, only "Create shortcut") is a WebAPK evaluation/mint refusal, not a manifest failure. Remaining documented causes are device-side: missing Google Play services or no signed-in account (Finsky `unknown_account` → shortcut fallback), unreachable minting server, "Desktop site" mode on (Chrome 158 tablet issue), or an outdated Chrome.
- Server side is proven correct, so no more speculative changes; the next change must be driven by the exact `chrome://inspect` failure string.

## Key files / sources
- `static/service-worker.js`, `static/js/site.js`, `app.py` - worker registration scope `/` and the per-script `Service-Worker-Allowed: /` response header.
- `.tls/` cert covers all 8 interface IPs + localhost, valid to 2029 (verified).
- Research: 2026 installability criteria (no SW check); WebAPK minting needs Play services + an account; `chrome://inspect` → Application → Manifest → Installability reports the exact reason.

## Done (verified)
- [x] PR #47 merged (`badf91d`), v1.6.7 published, tag contains the merge commit — Verified by: `git tag --contains`; live `/api/status` reports 1.6.7.
- [x] Live server verified fully installable — Verified by: live HTTPS checks: `/` 200 `text/html`; manifest 200 `application/manifest+json` with every required member; icons 200 `image/png`; worker 200 `text/javascript`; cert SANs cover every interface IP.
- [x] Owner removed old shortcuts, opened a fresh tab, retried on v1.6.7 - still "This app cannot be installed" (owner report).
- [x] GTABase public map inspected: manifest and actual active service-worker registration both scoped to `/gta-6/map/`; regular plus maskable PNG icons.

## Failed / blocked (do not repeat)
- The worker itself is not proven to be the Android blocker. Do not claim scope alignment guarantees installability; if the retry still fails, seek more specific device/browser evidence.
- Do not add a caching service worker: it would violate the no-store privacy contract for private stats.
- CA installs are per-device owner actions, verified out of band.

## Next
1. Verify the new worker response header and root-scope registration in tests; run the full prescribed checks and open a PR.
2. Owner updates to the new release, reopens the site and retries install (no cable needed).
3. If it still refuses, check Desktop site off, Play services/account, Chrome update and internet; then use a phone-only diagnostic if available or record exact remaining device evidence. Do not assert the scope fix is proven until install succeeds.
<!-- When complete, set Status to complete and replace these steps with "None — complete." -->
