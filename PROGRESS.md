# PROGRESS

## Status
Complete — Android installation confirmed and approved mobile previews added.

## Goal
- **Objective:** Show the approved overview, activity and model screenshots during installation.
- **Verify:** Check public PNG responses, dimensions and hashes against approved images.
- **Scope:** Fixed install images, manifest, tests and mobile instructions.

## Decisions
- Use static portrait captures only. Both tooltips appear together in the activity preview only.

## Key files / sources
- `static/manifest.webmanifest`, `static/screenshots/`, `tests/test_app.py`, `README.md`.

## Done (verified)
- [x] Owner confirmed successful Android installation after the CSP fix.
- [x] Three 824×1680 images match the approved files. All 102 Python tests, compileall and JS checks passed.

## Failed / blocked (do not repeat)
- Direct HTTP checks bypass page CSP. Worker registration and HTTPS trust alone cannot confirm manifest loading.

## Next
None — complete.
