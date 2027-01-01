# PROGRESS

## Status
active — remote model discovery/download UI verified; PR submission pending.

## Goal
- **Objective:** Browse GGUFs under agent-approved mounted model roots, create agent-hosted Hugging Face downloads into opt-in per-agent caches, and surface verified running status via refreshed snapshots.
- **Verify:** Dashboard API, UI, JS and full suite; companion policy/runtime tests, Python compile, diff audit and PR CI.
- **Scope:** Dashboard remote editor, validation and guidance; companion agent owns filesystem policy and execution. No direct SMB credentials, dashboard-to-agent model transfer, or unapproved paths.

## Decisions
- Each machine/container mounts its own NAS path; agent-local `--model-root` controls browsing and sharing. User chose per-agent download caches, not a NAS writer.
- Require explicit per-definition download checkbox and agent-local exact `--download-root`; preserve `-hf`, `LLAMA_CACHE`, and existing controller supervision. Reconcile is not readiness; agent snapshot probes HTTP health without proxies or redirects.
- Prior OTP PR #79 merged; this is a separate branch from updated `origin/master`, with companion worktree `stats-remote-model-agent`.

## Key files / sources
- `agent_definitions.py`, `static/js/site.js`, `templates/index.html` — remote definition validation and editor/browser.
- `tests/test_agents.py`, `tests/test_agent_ui.js` — dashboard checks.
- `README.md` — operational storage policy.

## Done (verified)
- [x] Remote HF wire validation and model browsing — 227 dashboard tests, 35 definition tests, JS suites and Python compile passed; diff whitespace clean.

## Failed / blocked (do not repeat)
- Real NAS mounting and actual large Hugging Face model download cannot be verified with synthetic local fixtures.

## Next
1. Audit staged files and submit dashboard PR; do not merge/publish manually.
