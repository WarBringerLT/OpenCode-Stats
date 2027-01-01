# PROGRESS

## Status
active — checkpoint and host isolation merged; implementing agent-owned model controls on a fresh branch.

## Goal
- **Objective:** Deliver approved outbound agents and normal LLM management across local, Windows-agent and Ubuntu-agent hosts.
- **Verify:** Independent synthetic server/client tests, Windows/Ubuntu hosted checks, source-only release audit, and targeted UI checks; real GPU/service tests require an explicitly authorized host.
- **Scope:** Dashboard protocol/UI here; agent runtime/policy/releases in `../OpenCode-Stats-agent`. Preserve original dashboard checkout, local settings, models and secrets. Owner authorizes feature PRs; CI controls merge/release.

## Decisions
- Enrollment/operations and host isolation merged through owner CI; continue in `feat/agent-model-controls` from updated `origin/master`.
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

## Failed / blocked (do not repeat)
- Native GPU execution, installed services and full-dashboard browser acceptance are not yet verified.
- Initial full suite had an undiagnosed HTTPS startup exit; added captured startup output, then isolated TLS (9 tests) and full suite (148 tests) passed. A known interpreter-shutdown watchdog warning remains non-fatal.

## Next
1. Audit and publish the model-control feature PR; inspect hosted checks and CI-controlled merge.
2. Continue host-aware definition validation and remote editor/resource routing from the next tested merge.
3. Complete runtime lifecycle validation, background services and safe-update milestones in roadmap order.
