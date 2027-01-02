# PROGRESS

## Status
active — one-use enrollment token is embedded into the agent setup commands and locally verified; preparing feature PR.

## Goal
- **Objective:** Replace the `TOKEN_FROM_BELOW` placeholder in the Connect-a-machine setup commands with the real one-use enrollment token when an invitation is created.
- **Verify:** `node --check static/js/site.js`, the three JS suites (charts, agent UI, LLM browser), and `git diff --check`. No Python or API changes.
- **Scope:** Dashboard UI only. The token stays in command arguments by design (one-use, ~10-minute expiry) and is cleared on expiry, navigation, sign-out and tab lock.

## Decisions
- Branched from `origin/master` (`6eedf2c`, PR #83 merged); the docker-compose-tab note is closed as merged.
- `renderAgentCommands()` renders both commands from the listener host/port state plus the live `agentInvitationToken`; the placeholder is used when no invitation is active.
- The token is inserted via `textContent` only, never HTML; the legacy `--server`/`--ca` fallback for custom TLS is unchanged.
- The shell-history warning was removed from the panel copy: the token is single-use and short-lived (accepted tradeoff).
- A checkpoint summary claimed this feature was already implemented; it was not. Verified against the files, not the summary, before branching.

## Key files / sources
- `static/js/site.js` — `renderAgentCommands()`, invitation click handler, `clearAgentInvitation()`, `loadAgents()`.
- `templates/index.html` — Connect-a-machine panel copy.
- `tests/test_charts.js`, `tests/test_agent_ui.js` — clear/restore and end-to-end invitation-flow coverage.

## Done (verified)
- [x] Creating an invitation fills the real token into the Windows and Linux commands; clearing (expiry, navigation, sign-out, tab lock) restores the placeholder.
- [x] Verification — `node --check static/js/site.js`, three JS suites and `git diff --check` pass.

## Failed / blocked (do not repeat)
- Stale checkpoint summaries described work that was not in the tree; always confirm with `git status`/`git diff` against `origin/master` before committing.

## Next
1. Audit the source-only diff, commit/push `feat/agent-invitation-token-commands` and open the PR; let owner CI control merge.
2. After merge, confirm the token appears in the commands on a running dashboard.