# PROGRESS

## Status
active — selected-host picker and approved Ubuntu runtime UI implemented and locally verified; preparing feature PR.

## Goal
- **Objective:** Make remote model setup unambiguous: browse the selected host's storage, choose its GGUFs, and select an approved Ubuntu runtime without entering an executable path.
- **Verify:** Synthetic Linux/Windows host-routing, root/up navigation, failed/loading selection and stale-response tests; full Python/JS/compile checks; responsive three-theme browser checks and hosted CI.
- **Scope:** Dashboard editor/browser only; preserve runtime/policy boundaries, existing user changes and other worktrees. No deployments, Docker control, privilege escalation, implicit installs or model transfers.

## Decisions
- Current `origin/master` (`67c4a60`) already contains remote editor/discovery and snapshot console PRs #77–#81. Verify/extend those sources rather than reconstructing old checkpoints.
- The previous console task is merged in #81; its source/history remains intact. The older local continuation note was preserved in a named Git stash before branching.
- Use `feat/host-aware-agent-editor` from current master.
- User prefers ordinary agent-owned child processes: no Docker dependency or sudo for normal model operation. Existing approved binaries/GPU permissions remain local setup prerequisites.
- Ubuntu editor uses agent-local `describe` executable approvals; one runtime is automatic, several use an approved-runtime selector, none/unavailable fail closed.
- Folder browser is server/agent-side, not a native browser file picker. No NAS is required. Private-address outbound control can cross a VPN; do not silently enable public endpoints.
- Up is the first folder row. Approved-root boundaries remain enforced by the agent; no arbitrary filesystem browsing or local fallback.

## Key files / sources
- `static/js/site.js`, `templates/index.html`, `static/css/llm-servers.css` — editor/runtime and folder browser.
- `tests/test_agent_ui.js`, `tests/test_agents.py` — asynchronous UI and host routing coverage.
- `agent_definitions.py`, `agent_sync.py`, `docs/agent-protocol.md` — existing routing boundary.
- `docs/agent-roadmap.md` — broader acceptance checklist.

## Done (verified)
- [x] Located current implementation and merged console checkpoint — git history through #81, selected-host discovery source and OS-agnostic remote validation.
- [x] Inspected current agent master: approved process executables/model roots, separate container installer option and captured supervisor output already exist.
- [x] Host-labelled browser, first-row Up, roots/filter controls and fail-closed selection — new `node tests/test_llm_browser.js` covers routing, stale/out-of-order responses, failed/loading/unopened paths and safe text.
- [x] Ubuntu approved-runtime discovery and host-bound form readiness — automatic single runtime, deliberate multiple choice, missing/unavailable fail closed; no runtime or permission change.
- [x] Verification — 227 Python tests, three JS suites, JS syntax, compileall and whitespace checks pass.
- [x] Synthetic browser — 430px in dark/AMOLED/light and a 1100px frame: no horizontal overflow, footer controls visible, filter/root selection works, runtime path hidden, no console errors. Fixed clipped mobile footer; temporary fixtures removed.

## Failed / blocked (do not repeat)
- Local checkout switch initially conflicted only with our old progress note; preserved it with a named stash, then branched successfully.
- Real remote hardware/network/GPU acceptance is not yet verified; no host changes authorized here.

## Next
1. Audit the source-only diff, commit/push this feature branch and open the PR; let owner CI control merge.
2. Inspect hosted checks/merge, then record the checkpoint. Real machine/GPU/VPN acceptance remains separate.
