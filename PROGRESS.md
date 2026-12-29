# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — DB read-liveness indicator and Momentum log-scale chart fix implemented and verified.

## Goal
- **Objective:** Header shows time since the server last read/hashed opencode.db (client count-up) with a green/yellow/red health bubble; fix the Momentum chart collapsing all token series onto each other.
- **Verify:** Python unittest suite, node chart tests, `node --check`, real-data read-only reproduction evidence, scoped diff.
- **Scope:** Preserve all concurrent uncommitted work (HTTPS, provider-catalog feature from a separate session); no service restart; never write the OpenCode source DB.

## Decisions
- Liveness uses the client's receive time as source of truth; server `checked_at` on `/api/stats/fingerprint` is informational — clock skew can never make the count-up negative.
- Health thresholds in pure `dbHealth()`: good ≤ interval+3s (network grace), warn ≤ 3·interval+3s, bad beyond; unit-tested at both 60s and 15s intervals.
- Momentum chart: unstacked per-series overlay on a log10 axis. Linear stacking was rejected: cache is ~95% of daily totals and input/output sit ~2 orders of magnitude below cache, so linear crests collapsed to 1–2px bands even unstacked. Verified on real 90-day data (read-only): input/output crests now ~12–15px apart.
- Concurrent "provider catalog" workstream was preserved; both efforts coexist in the tree and all tests pass together.

## Key files / sources
- `app.py` — fingerprint `checked_at` stamp.
- `static/js/site.js` — liveness state/rendering (`dbHealth`, `markDbCheck`, `renderDbAge`) and chart (`trendScale`, `chart`).
- `templates/index.html`, `static/css/site.css` — header bubble markup + health colors (light-theme variants included).
- `tests/test_app.py`, `tests/test_charts.js` — coverage for both changes.

## Done (verified)
- [x] Fingerprint endpoint stamps `checked_at` on every successful DB read (stat-cache hit or full re-hash); auth/422 behavior unchanged.
- [x] Header bubble repurposed: neon-lime + glow healthy, yellow degraded, red stale; "Time since last .db check: N second(s)/minute(s) ago" counts up every second; neutral pre-check; reset on lock/logout.
- [x] Momentum chart redrawn: each visible series drawn from the axis floor to its own value on log10 gridlines; axis matches plotted data; legend toggles and tooltip preserved.
- [x] Orchestrator independently re-ran: `python -m unittest discover -s tests` (15 OK), `node tests/test_charts.js`, `node --check static/js/site.js`; throwaway diagnostic scripts confirmed deleted; DB only opened `mode=ro`.

## Failed / blocked (do not repeat)
- None. Service was restarted on user approval (new PID, same TLS/LAN config, 0.0.0.0:8787) and verified serving the new template/site.js; account and encrypted config intact (setup=true, 1 account row). User should hard-refresh the browser.

## Next
None — complete. User to eyeball the liveness bubble and Momentum chart in the browser after restart/hard refresh.