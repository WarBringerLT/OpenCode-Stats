# AI contributor workflow

Use this alongside the short guardrails in `AGENTS.md`. It is a repeatable
process for small, reviewable changes; avoid broad refactors unless requested.

## 1. Orient before editing

1. Read `AGENTS.md`, the current `PROGRESS.md`, and the relevant sections of
   `docs/architecture.md`. Read `README.md` for user-facing behavior and
   `TASKS.md` only as a historical checklist.
2. Inspect `git status --short --branch`, the current branch, recent commits and
   any related PR. Do not overwrite, reset or silently absorb someone else's
   work. If this is a new task, branch from the latest `origin/master`; if it
   continues an open PR, continue on that PR branch.
3. For structural code discovery, use codebase-memory before broad file reads:
   - Check `index_status` for the repository and identify its current project
     name.
   - Use `search_graph` to locate symbols and `trace_path` for callers/callees;
     use `get_architecture` for module boundaries and route maps.
   - If the index is missing or stale, run `index_repository` in `full` mode
     against this checkout. The MCP index is auto-watched; do not add generated
     graph artifacts to the repository.
   - Confirm all findings in source with targeted `read`/`grep`. Indexing is
     best-effort: templates can be partially parsed, unresolved calls exist,
     and generated/private directories are intentionally excluded.

Use codebase-memory for symbol relationships and broad structure. Use text
search for exact strings, configuration values, comments and test assertions.
Never cite a graph result as proof of runtime behavior.

## 2. Keep changes narrow and safe

- Put backend routes/config validation in `app.py`; keep source extraction in
  `analytics.py`. Do not make the OpenCode database writable.
- Keep markup in `templates/`, behavior in `static/js/`, and styles in
  `static/css/`. Preserve the encrypted API wrapper, restrictive CSP, safe
  `textContent` rendering, responsive layouts and three themes.
- Add or adjust synthetic tests in `tests/`. Do not use real database contents,
  credentials, host keys or recovery material as fixtures.
- If a setting changes, preserve existing encrypted settings and monitor
  history. If an update mechanism changes, test archive traversal, protected
  paths and failure/rollback behavior.
- Update `README.md` for user instructions, `docs/architecture.md` for
  implementation/security contracts, and this guide only when the durable
  workflow changes.

## 3. Verify, commit and review

Run from the project root:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q app.py analytics.py recovery.py run.py scripts tests
node --check static/js/site.js
node tests/test_charts.js
node tests/test_agent_ui.js
node tests/test_llm_browser.js
git diff --check
```

Inspect the full diff and status. Stage explicit source/doc/test paths only;
confirm the staged diff contains no `data/`, `.tls/`, database, key, log or
`.env` files. Commit on the feature branch, push it, and open/update the PR.
Watch hosted CI through completion. PRs authored by `WarBringerLT` from a
branch in this repository, targeting `master`, are automatically merged only
after `Tests and compile` passes. The workflow matches the exact tested head
SHA when merging. Other authors' PRs are never auto-merged and remain for the
user to merge manually.

## 4. Release lifecycle

The `.github/workflows/ci-release.yml` workflow runs tests, compile and chart
checks on PRs. A passing owner-authored PR is merged by the workflow, which
then dispatches the release workflow explicitly because pushes made with
`GITHUB_TOKEN` do not start another workflow. A normal user merge to `master`
runs the workflow from the push event. In both cases the release job depends on
successful checks. On success it:

1. Reads the latest published GitHub release tag, or `VERSION` (`1.2.0`) when
   no release exists.
2. Calls `scripts/next_version.py` to advance one decimal-odometer position:
    `1.2.8 → 1.2.9 → 1.3.0`; `1.9.9 → 2.0.0`.
3. Reads the latest release ZIP's `SUPERVISOR_VERSION` and advances that
   separate one-decimal version (`1.8 → 1.9 → 2.0`); the first packaged
   supervisor starts at `1.1`.
4. Calls `scripts/release.py` to package Git-tracked files as
    `OpenCode-Stats_<version>.zip`, putting that generated version in the
    archive along with `SUPERVISOR_VERSION`. It keeps the root README but
    excludes nested READMEs, local data, TLS secrets, virtual environments,
    databases, keys and build outputs.
5. Creates the `v<version>` tag and publishes the ZIP plus generated release
    notes with GitHub CLI.

The checked-in `VERSION` is the sequence baseline, not a file CI bumps on each
release; the tag and ZIP are authoritative once releases exist. Do not manually
create tags/releases before checking GitHub, or the automated version sequence
can be duplicated.

`Build-Release.bat` is the fallback if Actions cannot publish. Run it only from
a clean, up-to-date `master` checkout with `.venv` and an authenticated GitHub
CLI. It selects the next version from the latest published release, asks for
confirmation, builds the ZIP and publishes the release. If publishing fails,
inspect the existing tag/release before retrying.

The installed app checks public release metadata using the selected
`Never`/`12H`/`24H` preference (or the optional three-minute aggressive
schedule); `Check Now` bypasses the schedule, not the persistent three-minute
server-side GitHub lookup throttle. Once an asset
exists, **Download & Install Update** stages it, exits the server, validates and
installs files while preserving local data/TLS state, then restarts `run.py`.
Release downloads rely on GitHub HTTPS and repository maintainers; this is not
a signed-update system. After publishing, verify the tag, asset name and
download URL before declaring the update path ready.

## 5. Keep progress useful

Keep `PROGRESS.md` in the canonical template structure. One active effort per
file: compare its Goal/Next with the current request, update only at meaningful
milestones, record exact verification and blockers, then close completed work.
Do not turn it into a command log or a speculative feature wishlist. Use the
Next section for the smallest evidence-backed next action; user-owned merge and
release gates must remain explicit.
