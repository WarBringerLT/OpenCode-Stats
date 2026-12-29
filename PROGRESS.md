# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — diagnosed and fixed the release-staging response handling bug; regression tests pass locally, awaiting review and manual merge.

## Goal
- **Objective:** Make the dashboard reliably stage a published GitHub release from Settings without breaking the service or touching local data/TLS.
- **Verify:** A synthetic authenticated install request downloads/stages a valid release response and schedules restart; full local and hosted checks pass.
- **Scope:** Fix `POST /api/updates/apply` on `fix/update-staging-response`; do not install or restart the live service before the user merges and a fixed release is published.

## Decisions
- Reuse the release-check response correctly whether it is a Flask `Response` or a `(Response, status)` error tuple.
- Keep the existing archive validation, protected-path handling, and separate-process installer unchanged.
- GitHub currently has release `v1.2.2`; the live local service still runs `1.2.0`. The fix will become a subsequent release only after a manual merge and passing CI.

## Key files / sources
- `app.py:create_app.update_apply` — release check and staging endpoint.
- `scripts/apply_update.py` — validated staged installation and restart helper.
- `tests/test_app.py` — authenticated API/update regression coverage.
- `tests/test_release.py` — archive safety and helper behavior.
- `.github/workflows/ci-release.yml` — PR checks and post-merge release.

## Done (verified)
- [x] PR #2 merge workflow `52432016757` passed and published `v1.2.2` with `OpenCode-Stats_1.2.2.zip`.
- [x] Confirmed local `/api/status` reports installed version `1.2.0`.
- [x] Diagnosed the live error from server logs: `'Response' object is not subscriptable` at the staging endpoint’s handling of a successful release check.
- [x] Added a regression test for a successful authenticated release-stage request; all 24 Python tests, compileall, JavaScript syntax/chart checks, and `git diff --check` pass.

## Failed / blocked (do not repeat)
- The live app’s staging attempts returned “Could not stage the update” because the endpoint indexed a successful Flask response as a tuple. Do not retry the old live installer; it cannot be fixed without a new merged release.
- The install/restart path has not yet been exercised against an actually running updated service; the regression test mocks download and process restart safely.

## Next
1. Commit/push the fix and open a PR; wait for CI and the user’s manual merge.
2. After CI publishes the fixed release, verify **Check Now** and the install/restart path against that release.
