# OpenCode Stats — agent guide

OpenCode Stats is a locally hosted Flask dashboard for aggregate OpenCode V2
SQLite data. The **source repository is public**; user databases, settings,
credentials and TLS keys stay local. Read `PROGRESS.md` and
`docs/architecture.md` before substantial work. Use `docs/agent-workflow.md` for
the repository map, codebase-memory workflow, verification and PR/release steps.

## Non-negotiable boundaries

- Never stage or publish `data/`, `.tls/`, `AI_MODELS/`, GGUF weights, OpenCode databases, message text,
  credentials, keys, logs, recovery codes or `.env` files. Audit status and the
  staged diff before every commit/push.
- Open OpenCode's source SQLite database read-only (`mode=ro`); never migrate,
  vacuum, attach/write or modify it. Validate tables/columns before adapting to
  schema changes and return a useful error when unsupported.
- App configuration and monitor history live in the separately encrypted
  payload. Preserve history on settings changes. Stop the service before owner
  recovery and preserve settings in the recovery transaction.
- Keep auth fail-closed: one-time challenges, rate limits, no cookies, restrictive
  CSP, safe text insertion and no third-party scripts/fonts. Per-tab bearer/session
  keys live in the tab's JS heap and its sessionStorage (cleared on tab close,
  sign-out and session expiry) and the server stores each session key encrypted at
  rest, so restarts do not sign open tabs out; never store the raw bearer token or
  key in localStorage or send either to a third party. Local storage (localStorage)
  is only for non-sensitive appearance and dismissed-UI preferences. See
  docs/architecture.md "Session persistence" for the accepted tradeoff.
- Probes remain limited to configured local/private endpoints; never follow
  redirects or send credentials. Keep localhost as default. Do not describe
  challenge-response as PAKE or HTTP as safe for untrusted LAN access.
- Keep dark, AMOLED and light themes responsive. Never hardcode user stats.
- Remote agent runtime/tests/releases belong to `WarBringerLT/OpenCode-Stats-agent`. Keep only server protocol, approval, queue/listener and UI here; never import a sibling checkout or bundle agent runtime/build/export tooling. See `docs/agent-protocol.md`.

## Repo map

- `app.py` — Flask routes, auth/session crypto, encrypted settings, stats API,
  local endpoint monitor and GitHub release/update endpoints.
- `analytics.py` — read-only OpenCode SQLite extraction and schema checks.
- `recovery.py`; `scripts/reset_owner.py` — recovery cryptography and local
  owner reset; service must be stopped before reset.
- `run.py`, `tls_manager.py` — Hypercorn HTTPS on loopback by default; automatic local TLS or explicit certificates.
- `agent_protocol.py`, `agent_control.py`, `agent_operations.py`, `agent_listener.py` — remote-agent server boundary, not the separately released runtime.
- `templates/index.html`; `static/js/site.js`; `static/css/` — single-page UI,
  encrypted API client and theme/component styles.
- `scripts/check_source.py`, `scripts/create_tls.py`, `scripts/next_version.py`,
  `scripts/release.py`, `scripts/apply_update.py` — compatibility, TLS,
  versioning, package creation and staged update/restart.
- `tests/` — synthetic SQLite/API/security/release tests; never add real user
  database content.
- `.github/workflows/ci-release.yml` — PR checks and post-merge release job.
- `README.md` is the user guide; `docs/architecture.md` is the technical
  contract; `docs/brief.md` is product scope; `TASKS.md` is historical only.

## Default agent workflow

- **Use codebase-memory first for structural questions.** Check index status,
  then use graph search/trace/architecture for symbols, callers and routes.
  Refresh a stale index with full repository indexing. Follow the result with
  source reads/grep for exact behavior, especially flagged or partially parsed
  files. Treat the graph as a navigation aid, never proof. If the MCP tool is
  unavailable, continue with targeted `grep`/`read`.
- Before coding, inspect the active branch, working tree, `PROGRESS.md` and
  relevant contracts. Preserve all user work. New tasks start on a fresh branch
  from current `origin/master`; a continuation may stay on its still-open PR
  branch.
- Make the smallest coherent change and focused tests. Verify Python with
  `python -m unittest discover -s tests -v` and
  `python -m compileall -q app.py analytics.py recovery.py run.py scripts tests`;
  verify frontend with `node --check static/js/site.js` and
  `node tests/test_charts.js`. Run `git diff --check`.
  Agent-operation UI changes also require `node tests/test_agent_ui.js`.
  Selected-host picker/runtime changes also require `node tests/test_llm_browser.js`.
- Commit and push only the feature branch, then open/update its PR. For an
  in-repository PR authored by `WarBringerLT` against `master`, the workflow
  merges it only after the required test job passes and the PR head still
  matches the tested commit. Other PRs remain manual. Do not merge or publish
  unmerged work by hand.
- The owner auto-merge job uses `GITHUB_TOKEN`, so it explicitly dispatches the
  release workflow after merging; token-created pushes do not trigger another
  workflow run. On a normal user merge, the `master` push workflow publishes
  after checks pass. The published tag is the version source; releases advance
  the base-10 odometer from baseline `1.2.0` (`1.2.9` → `1.3.0`,
  `1.9.9` → `2.0.0`). Do not bump source `VERSION` manually. If Actions cannot
  publish, `Build-Release.bat` is the clean, up-to-date `master` fallback;
  check existing releases/tags to avoid duplicates.
- Update `PROGRESS.md` at meaningful boundaries using the canonical template
  structure. It is a concise active-task checkpoint/roadmap, not a diary; close
  completed work and leave no misleading next step.

Run locally: create `.venv`, install `requirements.txt`, then `python run.py`.
