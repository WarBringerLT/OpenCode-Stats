# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — contributor docs and the default codebase-memory workflow are in place; awaiting an owner smoke test of the newly published update.

## Goal
- **Objective:** Give future agents a compact, reliable repo map, PR/release process, active roadmap and codebase-memory-first lookup workflow.
- **Verify:** Documentation matches current GitHub state; index is ready and watched; release tag/asset exists; local app responds at its installed version.
- **Scope:** Docs and progress tracking only on `docs/agent-guide-roadmap-codebase-index`; no merge, install, or service changes in this task.

## Decisions
- `AGENTS.md` stays concise and routes to `docs/agent-workflow.md` for repeatable contributor/release steps; `docs/architecture.md` remains the technical/security contract.
- `TASKS.md` is explicitly historical; `PROGRESS.md` follows the canonical template as the active checkpoint, with no speculative roadmap.
- Codebase-memory is used through the MCP index (no generated graph artifact in Git); graph findings remain discovery aids and source files are authoritative.
- The merged update pipeline published `v1.2.1`; the running server remains on `1.2.0` until the owner chooses to install it.

## Key files / sources
- `AGENTS.md` — core safety rules, compact structure map and agent defaults.
- `docs/agent-workflow.md` — codebase-memory, test, branch/PR and release procedures.
- `docs/architecture.md`, `docs/brief.md`, `README.md` — implementation contract, product scope and user guide.
- `TASKS.md` — historical checklist only.
- Codebase-memory project: `E-HomeVault-AI-Projects-OpenCode-Stats`.

## Done (verified)
- [x] PR #1 merged; GitHub Actions release run `52428349411` succeeded and published `v1.2.1` with `OpenCode-Stats_1.2.1.zip` (91,254 bytes).
- [x] Local HTTPS service responds at `/api/status` with installed version `1.2.0`.
- [x] Codebase-memory full index is ready and watched: 33 files, 408 nodes, 1,474 edges; no graph artifact written into the repository.
- [x] Python/frontend code from the merged PR passed local checks and hosted CI before merge.
- [x] Stale product and historical-task documentation clarified; contributor workflow and release lifecycle documented.

## Failed / blocked (do not repeat)
- Full in-app download/install against the published asset has not been exercised yet. It is intentionally waiting for the owner to use the running dashboard.
- Index is best-effort: `templates/index.html` has partial parse ranges 56–57, 71 and 113; 11 unresolved calls remain. Read those source ranges directly when relevant. Private data/TLS and `static/favicon.svg` are intentionally not indexed.

## Next
1. Sign in to the running v1.2.0 dashboard and use **Settings → Check Now** to confirm it reports v1.2.1.
2. If desired, use **Download & Install Update** and confirm restart plus the one-time changelog overlay. Record the observed result before closing this checkpoint.
