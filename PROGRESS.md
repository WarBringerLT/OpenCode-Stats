# PROGRESS

## Status
complete — implementation and local verification complete; owner chose to keep the feature branch local without a PR.

## Goal
- **Objective:** Improve managed server monitoring and cards, overview charts/copy, persistent release-check throttling, and supervisor error handling in one coherent branch.
- **Verify:** Focused synthetic API/UI tests, full Python tests/compile, JavaScript checks and diff audit.
- **Scope:** App, supervisor, UI, documentation and tests. Preserve local version edits in the original checkout. Do not submit a PR until the conflicting publication instructions are resolved.

## Decisions
- Worktree branched from `origin/master` and cherry-picked the current checkout's latest console-timing commit; original checkout and its local version edits are untouched.
- Owner confirmed **keep local** after the conflicting publication instructions; do not push or open a PR.
- Keep release lookup responses in a public-metadata-only atomic data-directory cache for 180 seconds, including failed attempts. Recompute available against the installed version after restart; `Check Now` does not bypass server throttling.
- Managed definitions synchronize into encrypted endpoint configuration using loopback addresses; the supervisor remains the sole process owner.

## Key files / sources
- `app.py` — encrypted settings, monitoring, updates and managed server routes.
- `llama_server_supervisor.py` — RPC error handling and detached supervisor ownership.
- `static/js/site.js`, `templates/index.html`, `static/css/` — chart and managed UI.
- `docs/architecture.md` — security and behavior contract.

## Done (verified)
- [x] Created isolated feature worktree from `origin/master` and included latest console-timing change — Verified by: successful worktree add and cherry-pick.
- [x] Implemented managed endpoint auto-tracking/card UI, charts and copy, release throttling, and HTTP 400 supervisor fallback — Verified by: 115 Python tests, JavaScript chart suite/syntax check, compileall and `git diff --check`.
- [x] Audited and committed in-scope files only; original checkout's version edits remain untouched — Verified by: staged path audit and clean feature worktree status. Owner selected local-only delivery.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete. Branch remains local; no PR was opened.
