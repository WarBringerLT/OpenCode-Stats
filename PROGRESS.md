# PROGRESS

## Status
active — Portainer/Docker agent setup tab implemented and locally verified; preparing feature PR.

## Goal
- **Objective:** Add a "Linux (Portainer/Docker)" tab to the Connect-a-machine group box that shows the agent repository's `compose.yaml` verbatim in a code box, loaded on first click.
- **Verify:** Proxy endpoint tests (session fail-closed, raw passthrough, size cap, 503), lazy-load/cache/retry UI tests, full Python/JS/compile checks, hosted CI.
- **Scope:** Dashboard UI and a read-only GitHub proxy only. The agent repository is untouched; no Docker control or deployment from the dashboard.

## Decisions
- Branched from `origin/master` (`7e4399a`, PR #82 merged); the previous host-aware-editor note is closed as merged.
- The agent repo already keeps `compose.yaml` at its root (user-confirmed); no duplicate `docker-compose.yml` is created there.
- The browser never calls GitHub directly (CSP `connect-src 'self'`): authenticated `GET /api/agents/docker-compose` proxies the raw file server-side, the same pattern as `/api/changelog`.
- The tab fetches once per page and caches; a failed load retries on the next click; compose text is inserted via `textContent` only.

## Key files / sources
- `app.py` — `AGENT_COMPOSE_URL`, `github_raw_text`, `/api/agents/docker-compose`.
- `templates/index.html`, `static/js/site.js` — docker tab/panel and `loadAgentCompose()`.
- `tests/test_app.py`, `tests/test_agent_ui.js` — proxy and lazy-load coverage.
- `README.md`, `docs/architecture.md` — user guide and contract notes.

## Done (verified)
- [x] Server proxy — raw `compose.yaml` fetch with 64 KiB cap, 503 on GitHub trouble/oversize; 401 without a session.
- [x] UI — third tab reuses the existing tablist/keyboard handling; panel links to the file on GitHub and explains `AGENT_SERVER`/`AGENT_ENROLLMENT_TOKEN`.
- [x] Verification — 228 Python tests, three JS suites, JS syntax, compileall and whitespace checks pass.

## Failed / blocked (do not repeat)
- First JS test draft asserted call counts against mocks that did not record calls; fixed with a single mode-switching mock.

## Next
1. Audit the source-only diff, commit/push `feat/docker-compose-tab` and open the PR; let owner CI control merge.
2. After merge, confirm the tab loads the live compose file from a running dashboard.