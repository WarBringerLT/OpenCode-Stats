# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
blocked — feature branch and PR are ready with passing CI; waiting for the user’s manual merge before the first release can be published.

## Goal
- **Objective:** Add Never/12H/24H update scheduling, manual checks/install controls, and publish releases only after merged PRs pass CI.
- **Verify:** Local and hosted tests/compile/JS checks; service restart and HTTPS response; PR and release workflow state.
- **Scope:** Work on `feat/update-check-settings-release-pipeline`; do not merge or publish before user merge; preserve local `data/` and `.tls/`.

## Decisions
- Baseline is `1.2.0`; every passing merge to `master` publishes the next decimal odometer version. The generated release ZIP contains that release’s `VERSION`.
- Default update schedule is 12 hours; “Never” disables automatic checks but leaves Check Now usable.
- GitHub Actions validates PRs and publishes only after a passing push to merged `master`; `Build-Release.bat` is the clean-master fallback.
- Repository is public by user choice. The installed HTTPS service was restarted with its existing LAN/TLS configuration.

## Key files / sources
- `app.py`, `templates/index.html`, `static/js/site.js`, `static/css/update-settings.css` — persisted setting and update UX.
- `.github/workflows/ci-release.yml`, `scripts/next_version.py`, `scripts/release.py`, `Build-Release.bat` — CI, versioning and release publication.
- `AGENTS.md`, `README.md`, `docs/architecture.md` — PR-first/release policy and operator docs.
- `tests/test_app.py`, `tests/test_release.py` — settings, release metadata, version rollover and archive safety coverage.
- PR: https://github.com/WarBringerLT/OpenCode-Stats/pull/1

## Done (verified)
- [x] 23 Python tests pass; compileall, `node --check`, and chart tests pass locally.
- [x] GitHub PR CI run `52427914409` passes tests, compilation and JavaScript checks.
- [x] Restarted app PID 19072; HTTPS `/api/status` responds with version `1.2.0`; root page serves the new Settings controls.
- [x] Changes committed and pushed on the feature branch; PR #1 is open and unmerged.

## Failed / blocked (do not repeat)
- First hosted CI run failed because one setup test used the host’s default OpenCode database. Updated the test to point to its synthetic fixture; the next hosted run passed.
- No published release exists yet. Publishing before the user’s PR merge would violate the requested release gate.

## Next
1. User manually merges PR #1.
2. The `master` push workflow reruns checks and, on success, publishes `v1.2.1` with `OpenCode-Stats_1.2.1.zip`; the running `1.2.0` app can then find it via Check Now or its 12-hour schedule.
