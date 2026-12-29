# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — service power controls and the Momentum window fix are implemented and locally verified; PR pending.

## Goal
- **Objective:** Add Restart/Shutdown service controls to Settings and make the Momentum chart span the earliest available day when history is under 90 days.
- **Verify:** `python -m unittest discover -s tests`, `python -m compileall -q …`, `node --check static/js/site.js`, `node tests/test_charts.js`, `git diff --check` all pass; hosted PR CI passes.
- **Scope:** branch `feat/service-controls-and-momentum-fix` off `origin/master`. No manual VERSION bump; do not stage the pre-existing unstaged `VERSION` (1.2.0→1.2.6) or line-ending-noise files.

## Decisions
- Reuse the updater's exit pattern: encrypted response flushes, then `threading.Timer(1.5, os._exit)`; neither Waitress nor Hypercorn has a portable in-request hook (`app.py:service_control`).
- Restart hands off to new detached `scripts/service_control.py`, which waits for the parent PID to exit (reuses `apply_update.process_running`) and relaunches `run.py`; shutdown only exits. Sessions are memory-only, so both sign out tabs.
- Momentum window: new pure `trendDates(daily, today)` helper keeps the 90-day cap but anchors the left edge at the earliest available day; axis/subtitle/aria labels and hover indexing follow the real window; single-day window centers its point.
- Service panel styled via `update-settings.css` (`.service-actions`, `.danger` using existing `--danger` vars); buttons live in a new "06 / SERVICE" settings panel.

## Key files / sources
- `app.py:service_control`, `/api/service/restart`, `/api/service/shutdown` — authenticated endpoints (guard envelope applies).
- `scripts/service_control.py` — detached restart helper.
- `static/js/site.js:trendDates`, `chart`, `serviceControl` — window fix and button handlers.
- `templates/index.html` — 06 / SERVICE panel; `#trend-window`/`#trend-start` ids.
- `tests/test_app.py:test_service_restart_and_shutdown_endpoints`; `tests/test_charts.js` trendDates cases.

## Done (verified)
- [x] Restart/Shutdown endpoints + helper + Settings panel — Verified by: 26 Python tests pass (incl. new endpoint test covering restart helper argv, shutdown no-helper, 401/400 fail-closed), app boots and renders panel (smoke test).
- [x] Momentum window fix + dynamic labels — Verified by: `node tests/test_charts.js` (new trendDates cases), `node --check`, compileall, `git diff --check` clean.
- [x] Docs updated — `README.md` (Explore bullets), `docs/architecture.md` (chart + service control paragraphs).

## Failed / blocked (do not repeat)
- None.

## Next
1. Commit only the eight touched files + `scripts/service_control.py` (exclude VERSION and CRLF-noise files), push branch, open PR; confirm hosted CI passes.
2. After merge, confirm the release workflow publishes; optionally verify Restart/Shutdown against the live service.