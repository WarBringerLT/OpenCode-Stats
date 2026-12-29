# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — adding selectable automatic update checks, deterministic release automation, and a PR-first workflow.

## Goal
- **Objective:** Add Never/12H/24H update scheduling, manual checks and install controls; publish releases only after merged PRs pass CI.
- **Verify:** Full Python tests, compileall, JavaScript checks, version rollover tests, workflow/static validation, service restart and post-restart response.
- **Scope:** Work on `feat/update-check-settings-release-pipeline`; do not merge PR or publish a release before user merge; preserve local `data/` and `.tls/`.

## Decisions
- Baseline is `1.2.0`; each passing merge to `master` publishes the next decimal odometer version. `VERSION` in release ZIPs carries the generated release version.
- Default update schedule is 12 hours; “Never” disables automatic checks but leaves Check Now usable.
- GitHub Actions tests PRs and releases only from merged `master`; `Build-Release.bat` is the manual clean-master fallback.
- Repository is public by user choice. Current local server is PID 35904 on port 8787; `/api/status` returned an empty reply, so restart/health verification remains required.

## Key files / sources
- `app.py`, `templates/index.html`, `static/js/site.js`, `static/css/update-settings.css` — persisted update frequency, controls, toast, and update flow.
- `.github/workflows/ci-release.yml`, `scripts/next_version.py`, `scripts/release.py`, `Build-Release.bat` — CI, versioning, release automation and fallback.
- `AGENTS.md`, `README.md`, `docs/architecture.md` — PR/release policy and operation docs.
- `tests/test_app.py`, `tests/test_release.py` — preference, release and update-safety coverage.

## Done (verified)
- [x] First implementation test pass: `python -m unittest discover -s tests -v` (22 OK), compileall, `node --check`, and chart tests.
- [x] New feature branch created; no PR or release published yet.

## Failed / blocked (do not repeat)
- `http://127.0.0.1:8787/api/status` returned an empty reply while PID 35904 still held the listener; restart it once the branch work is ready.

## Next
1. Finish reviewing workflow/settings behavior and rerun checks.
2. Restart PID 35904 with this branch and verify `/api/status` plus app response.
3. Commit/push this branch, open PR, verify GitHub CI; leave it for the user to merge.
