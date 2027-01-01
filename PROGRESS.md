# PROGRESS

## Status
active — Milestone 1 (host-aware backend definitions and routing) implemented, verified and proposed in PR #76; the normal remote editor is next.

## Goal
- **Objective:** Deliver approved outbound agents and normal LLM management across local, Windows-agent and Ubuntu-agent hosts.
- **Verify:** Independent synthetic server/client tests, Windows/Ubuntu hosted checks, source-only release audit, and targeted UI checks; real GPU/service tests require an explicitly authorized host.
- **Scope:** Dashboard protocol/UI here; agent runtime/policy/releases in `../OpenCode-Stats-agent`. Preserve original dashboard checkout, local settings, models and secrets. Owner authorizes feature PRs; CI controls merge/release.

## Decisions
- Stats PRs #73/#74/#75 merged through owner CI. Next implementation starts on a fresh branch from updated `origin/master`; this worktree preserves the original dashboard checkout.
- Keep remote editor targeting gated until validation, asynchronous routing and host-specific discovery are complete.
- Approval never expands agent-local executable/model-root policy. No remote shell, arbitrary filesystem access, model deletion or host power control.
- Preserve outbound-only verified HTTPS, operation ID/deadline/journal semantics and fail-closed host routing.
- Track the longer acceptance checklist in `docs/agent-roadmap.md`; do not claim hardware or service validation from synthetic tests.

## Key files / sources
- `agent_control.py`, `agent_protocol.py`, `agent_operations.py`, `agent_listener.py` — server boundary.
- `app.py`, `static/js/site.js`, `templates/index.html` — owner controls and LLM integration.
- `llm_targets.py`, `tests/test_llm_targets.py` — fail-closed local execution partition.
- `docs/agent-protocol.md`, `docs/architecture.md` — wire/security contracts.
- `docs/agent-roadmap.md` — ordered implementation and acceptance checklist.
- `../OpenCode-Stats-agent/PROGRESS.md` — independent runtime checkpoint.

## Done (verified)
- [x] Companion bootstrap/separation — prior hosted matrix, PRs #1/#2 and release `v0.1.3`; current dashboard source has no runtime imports/bundle.
- [x] Located existing dashboard checkpoint — clean starting branch base `9063a31`, source-only modified/untracked paths; no open dashboard PR at inspection.
- [x] Enrollment checkpoint: 148 Python tests, compile, Node syntax/chart suite and whitespace checks pass.
- [x] PR #73 passed hosted checks and auto-merged — Verified by: run `53071009626`, merge `504bef3d`.
- [x] Host isolation covers supervisor entry points, stale monitoring, bulk actions and unavailable cards — Verified by: 156 Python tests, compile and JS checks. Companion baseline: 29 tests, one Windows symlink-permission skip.
- [x] Stats #74 merged as `94c385eb`; companion lifecycle fix #3 passed Windows/Ubuntu and merged as `bb65a784` (33 tests, one local permission skip).
- [x] Synthetic browser check of model controls at 430px — dark/AMOLED/light have no horizontal overflow, offline controls disabled, snapshot refresh works, no console errors. This is not real-agent execution or full-page acceptance.
- [x] Model controls verified locally — 156 Python tests, Node syntax, chart and new async agent UI suites, compileall and whitespace checks pass.
- [x] Model-control PR #75 passed hosted checks and auto-merged — Verified by: run `53073081133`, merge `acc0e5ac`.
- [x] Milestone 1 host-aware backend definitions and routing — validated remote targets (64-hex agent identity, never IP) in encrypted definitions, string-shape-only remote path validation (no dashboard filesystem access), per-host port scoping, persist-before-effect full-set reconcile routing with pending/applied/failed/unknown sync semantics, fail-closed offline/revoked/blocked handling (409, no local fallback), restart pending→unknown with no replay. Remote editor targeting stays gated (`remote_execution: false`) until roadmap section 3. Verified by: 225 Python tests (up from the 156 baseline), compileall, Node syntax/chart/agent-UI suites and `git diff --check`.

## Failed / blocked (do not repeat)
- Native GPU execution, installed services and full-dashboard browser acceptance are not yet verified.
- Initial full suite had an undiagnosed HTTPS startup exit; added captured startup output, then isolated TLS (9 tests) and full suite (148 tests) passed. A known interpreter-shutdown watchdog warning remains non-fatal.

## Next
1. Milestone 1 checkpoint PR #76 (host-aware backend definitions and routing) is open on `feat/host-aware-definitions`; let CI verify and auto-merge on the tested head.
2. Route normal editor resources/save/lifecycle by target (roadmap section 3), preserving unavailable targets and suppressing stale cross-host responses.
3. Complete runtime lifecycle validation, background services and safe-update milestones in roadmap order.

## Handoff (2027-01-01, pre-implementation) — executed
- Full inspection/design cache for Milestone 1 ("Host-aware backend definitions and routing",
  roadmap section 2): `C:\Users\WarBringerLT\AppData\Local\Temp\opencode\host-definitions-handoff.md`.
  It contains repo/branch state, contract essentials, traps (Windows path semantics for remote
  paths, full-set reconcile rule, fail-closed tests to preserve), the agreed design
  (`agent_sync.py` SyncTracker, `agent_definitions.py`, app.py routing), the 12 test scenarios,
  verification commands and doc updates. Implementation completed in this worktree on branch
  `feat/host-aware-definitions` (from `acc0e5a`); see Done above. Baseline was 156 tests; the
  milestone brings the suite to 225.
