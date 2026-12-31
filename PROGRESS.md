# PROGRESS

## Status
active — owner now requests a PR; rebased implementation onto current `origin/master` and verifying before publication.

## Goal
- **Objective:** Improve managed server monitoring and cards, overview charts/copy, persistent release-check throttling, and supervisor error handling in one coherent branch.
- **Verify:** Focused synthetic API/UI tests, full Python tests/compile, JavaScript checks and diff audit.
- **Scope:** App, supervisor, UI, documentation and tests. Preserve local version edits in the original checkout. Publish the requested PR from this feature branch, letting CI control the merge.

## Decisions
- Worktree branched from `origin/master` and cherry-picked the current checkout's latest console-timing commit; original checkout and its local version edits are untouched.
- Owner initially chose local-only delivery, then explicitly requested a PR. The latest request authorizes push and PR creation; the repository's owner workflow may merge after CI passes.
- `origin/master` now includes the previously cherry-picked timing change; `git rebase origin/master` skipped that duplicate commit.
- Keep release lookup responses in a public-metadata-only atomic data-directory cache for 180 seconds, including failed attempts. Recompute available against the installed version after restart; `Check Now` does not bypass server throttling.
- Managed definitions synchronize into encrypted endpoint configuration using loopback addresses; the supervisor remains the sole process owner.

## Key files / sources
- `app.py` — encrypted settings, monitoring, updates and managed server routes.
- `llama_server_supervisor.py` — RPC error handling and detached supervisor ownership.
- `static/js/site.js`, `templates/index.html`, `static/css/` — chart and managed UI.
- `docs/architecture.md` — security and behavior contract.

## Done (verified)
- [x] Created isolated feature worktree and rebased on current `origin/master` — Verified by: successful rebase, with already-merged console-timing commit skipped.
- [x] Implemented managed endpoint auto-tracking/card UI, charts and copy, release throttling, and HTTP 400 supervisor fallback — Verified by: 115 Python tests, JavaScript chart suite/syntax check, compileall and `git diff --check`.
- [x] Audited and committed in-scope files only; original checkout's version edits remain untouched — Verified by: staged path audit and clean feature worktree status before rebase.
- [x] Reverified rebased branch including the follow-up that hides completed-request speeds — Verified by: 115 Python tests, compileall, Node syntax/chart tests, and `git diff --check origin/master`.

## Failed / blocked (do not repeat)
- Python test process emitted a supervisor watchdog warning during interpreter shutdown after all 115 tests passed; no test failed.

## Next
1. Re-run required checks after rebase, audit the diff and commit this publication checkpoint.
2. Push the feature branch, create the PR and inspect its CI/merge result.
