# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — update staging is fixed and the owner-only automatic merge/release path is being added to PR #3.

## Goal
- **Objective:** Fix Settings update staging and automatically merge only the owner's tested PRs, while keeping release publication reliable.
- **Verify:** Regression test passes; hosted PR CI passes; owner-PR merge is head-SHA guarded and dispatches release after merge.
- **Scope:** PR #3 (`fix/update-staging-response`); do not install or restart the live service before the resulting release is published.

## Decisions
- Reuse the release-check response correctly whether it is a Flask `Response` or a `(Response, status)` error tuple.
- Keep the existing archive validation, protected-path handling, and separate-process installer unchanged.
- Auto-merge only PRs authored by `WarBringerLT`, from a branch in this repository, targeting `master`, after CI succeeds; other authors remain manual.
- Merge only the exact head SHA tested by CI. Dispatch release explicitly after an Actions-token merge because token-generated pushes do not start a new workflow.
- GitHub currently has release `v1.2.2`; the live local service still runs `1.2.0`.

## Key files / sources
- `app.py:create_app.update_apply` — release check and staging endpoint.
- `scripts/apply_update.py` — validated staged installation and restart helper.
- `tests/test_app.py` — authenticated API/update regression coverage.
- `tests/test_release.py` — archive safety and helper behavior.
- `.github/workflows/ci-release.yml` — PR checks, owner-only auto-merge and post-merge release.

## Done (verified)
- [x] PR #2 merge workflow `52432016757` passed and published `v1.2.2` with `OpenCode-Stats_1.2.2.zip`.
- [x] Confirmed local `/api/status` reports installed version `1.2.0`.
- [x] Diagnosed the live error from server logs: `'Response' object is not subscriptable` at the staging endpoint’s handling of a successful release check.
- [x] Added a regression test for a successful authenticated release-stage request; all 24 Python tests, compileall, JavaScript syntax/chart checks, and `git diff --check` pass.
- [x] Confirmed the `master` ruleset requires PRs and `Tests and compile`; only `WarBringerLT`'s same-repository PRs will reach the merge job.

## Failed / blocked (do not repeat)
- The live app’s staging attempts returned “Could not stage the update” because the endpoint indexed a successful Flask response as a tuple. Do not retry the old live installer; it cannot be fixed without a new merged release.
- The install/restart path has not yet been exercised against an actually running updated service; the regression test mocks download and process restart safely.

## Next
1. Verify all tests and hosted CI after the workflow update. PR #3 is owner-authored and may auto-merge once its checks pass.
2. Confirm the merge-triggered workflow dispatch publishes the next release, then verify **Check Now** and the install/restart path against it.
