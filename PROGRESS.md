# PROGRESS

## Status
active — requested changes verified; ready to publish the PR.

## Goal
- **Objective:** Hide redundant HTTPS onboarding on secure HTTPS login pages and tighten the managed LLM card layout.
- **Verify:** Browser-context logic tests, JavaScript syntax/chart tests, Python tests/compile, diff and staged-file audit, then PR checks.
- **Scope:** Login trust-onboarding UI, managed-card controls and typography, related tests and architecture note. Leave the original checkout's uncommitted work intact.

## Decisions
- Created a fresh worktree from current `origin/master` after PR #71 merged and applied only the four files relevant to these requests.
- Browser secure-context detection is an approximation, not proof of an installed CA; the Configuration download remains available.
- Keep Edit/Open Console/Delete in a distinct lower row, with reduced spacing and a smaller waiting label.

## Key files / sources
- `static/js/site.js` — login onboarding and managed-card rendering.
- `static/css/llm-servers.css` — compact card and timing typography.
- `tests/test_charts.js` — browser-context logic coverage.
- `docs/architecture.md` — certificate-trust boundary.

## Done (verified)
- [x] Isolated requested edits on `origin/master` without touching original checkout — Verified by: clean-base worktree and four-file diff.
- [x] Verified implementation and diff — Verified by: 115 Python tests, compileall, Node syntax/chart tests and `git diff --check`.

## Failed / blocked (do not repeat)
- None.

## Next
1. Audit staged paths, commit and push this feature branch.
2. Open the PR and inspect CI/merge status.
