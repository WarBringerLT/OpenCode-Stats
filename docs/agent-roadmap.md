# Remote agents implementation checklist

Dashboard/server work belongs to OpenCode Stats; runtime/policy/installers belong
to OpenCode-Stats-agent. Each milestone gets focused tests and a tested feature
PR. Checked implementation items are not claims of real-machine acceptance.

## 1. Publish the existing checkpoint

- [x] Separate runtime into its independently released public repository.
- [x] Dedicated opt-in high-port HTTPS listener with no dashboard routes.
- [x] Single-use enrollment invitation and fingerprint approval/deny/block.
- [x] Bounded presence, operation queue, per-agent result isolation and deadlines.
- [x] Agents navigation, Windows/Ubuntu instructions and resource inspection.
- [x] Gate unfinished remote targets; never execute them locally.
- [x] Publish the dashboard checkpoint PR and verify CI-controlled merge (#73).

## 2. Host-aware definitions and routing

- [x] Add explicit validated agent target identity to encrypted definitions
      (string-shape path rules, no dashboard filesystem access; agent re-validates).
- [x] Partition local reconciliation, snapshots, discovery, lifecycle and bulk actions;
      saved non-local targets stay unavailable in the local UI while their desired
      state routes through the operation queue.
- [x] Keep IDs stable and isolate ports/model-manager state by host (same port on two
      hosts is fine; a duplicate enabled port on one host is refused).
- [x] Handle offline, revoked, blocked and incompatible agents without local fallback
      (fail closed 409; no save, no queue, no silent host move).
- [x] Validate all affected definitions before configuration effects (persist-before-effect;
      a queue refusal records failed, never stuck pending).
- [x] Define restart/recovery behavior for queued, dispatched and uncertain work
      (restart and dispatched expiry surface unknown; never replay).
- [x] Cover migration of existing local definitions and mixed-host regressions.

## 3. Normal LLM editor and cards

- [x] Interim Agents controls for agent-owned model snapshots and fixed lifecycle
      actions, with explicit confirmation, no replay and offline gating.
- [x] Load approved agent choices when opening the editor, not only after Agents.
- [x] Enable eligible targets with agent name/IP and retain unavailable saved targets.
- [x] Route resource discovery, folder/model browsing and executable inspection by host.
- [x] Clear host-specific paths/catalog/results when switching target.
- [x] Prevent stale asynchronous responses from changing the new target.
- [x] Label storage by host, keep Up first, offer approved-root shortcuts/filtering,
      and refuse selection during loading/failure or before a typed path is opened.
- [x] Use reported approved Linux runtimes without a manual executable path;
      auto-select one, require a deliberate choice for several, and never guess
      or silently replace an unavailable saved runtime.
- [x] Save/edit remote definitions through policy-restricted reconciliation.
- [x] Show accurate Hosted on, connection state, pending and uncertain actions.
- [x] Route start/stop/restart/disable/remove to the selected host only.
- [x] Route bounded console/activity snapshots without persisting output.
- [x] Keep local-only bulk actions and monitoring from touching remote hosts.

## 4. Agent runtime resilience

- [ ] Verify definition persistence and restart reconciliation without duplicate models.
- [ ] Cover lost replies, journal replay, expiry and supervisor reconnect.
- [ ] Report protocol/runtime versions and supported features explicitly.
- [ ] Implement process-only shutdown/restart under explicit local permission;
      never host power control.
- [ ] Clarify whether models keep running after agent/control connection loss.

## 5. Background installation and updates

- [ ] Provide opt-in Windows background startup with unprivileged execution.
- [ ] Provide opt-in Ubuntu service setup with a dedicated unprivileged user.
- [ ] Document start/status/stop/uninstall and preservation of local state.
- [ ] Add read-only companion release availability checks.
- [ ] Design explicit, validated update staging/rollback before enabling install.
- [ ] Do not present source ZIP releases as signed automatic updates.
- [ ] Improve download/setup guidance without piping network content into a shell.

## 6. Acceptance and release gates

- [ ] Full independent Python suites, compile checks and dashboard JS tests.
- [ ] Hosted Windows/Ubuntu checks for each affected repository.
- [ ] Browser check for dark/AMOLED/light, mobile layout and keyboard navigation.
- [ ] Synthetic end-to-end mixed-host enrollment → approval → create → lifecycle.
- [ ] Authorized Windows real-model/GPU validation.
- [ ] Authorized Ubuntu real-model/GPU validation; HomeVault deployment requires
      its separate approval flow.
- [ ] Verify source-only release contents and tested merged commit.
- [ ] Update operator docs with actual limitations; close progress only against evidence.
