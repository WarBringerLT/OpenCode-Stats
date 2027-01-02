# PROGRESS

## Status
complete — both Managed LLM UI tasks implemented in parallel worktrees, merged into `feat/managed-llm-ui-refresh`, fully verified, and pushed; PR against `master` with owner CI controlling the merge.

## Goal
- **Objective 1 (console):** Overhaul `/llm-console`: remove the Close-window button; pin the status tag right; replace the wrap checkbox + font controls with a gear-button overlay settings modal (Word Wrap, Show Timestamps, Auto-scroll, font size with 50% minimum, Save); show the model name in the toolbar; page never scrolls — only `#console-lines` scrolls.
- **Objective 2 (cards):** Center "View Uptime & Response (ms)" in managed server cards; add `REASONING <budget>` rounded to 1K on the CONTEXT line; state badge `Active, Idle` when ready/idle and `Active, Sleeping` when asleep (PROCESSING unchanged).
- **Verify:** `node --check` on both changed JS files, `python -m unittest discover -s tests -v`, `python -m compileall -q app.py analytics.py recovery.py run.py scripts tests`, the three JS suites, `git diff --check`. — all done, see Done.

## Decisions
- Orchestrated via two isolated worktrees off `origin/master` (`eb2d927`): `feat/console-settings-modal` (console) and `feat/managed-cards-tweaks` (cards); merged into integration branch `feat/managed-llm-ui-refresh` — disjoint file sets, clean merges.
- Console: status tag moved into the toolbar as the last item (rightmost on desktop and mobile); `#console-status` id unchanged so `setStatus()` keeps working.
- Console display settings persist as one non-sensitive JSON key `stats.console-display` (`{wrap,timestamps,autoScroll,font}`); font is an index into `[50,65,80,90,100,115,130,150]` (default 4 = 100%, minimum 50%); loaded values type-validated, defaults on invalid/absent storage.
- Modal edits are staged and only applied/persisted on Save; Escape/backdrop/X discard. Focus moves in, is Tab-trapped, and restores to the opener; `role="dialog"`, `aria-modal="true"`, `aria-labelledby`. Timestamps toggle via a `console-hide-times` CSS class (no re-render); auto-scroll off disables all auto-scroll in `renderLogs()` including first render. Font classes `console-font-0..7` = 6/8/10/11/12/14/16/18px; template default `console-font-4`.
- Console viewport fit: header grid `auto minmax(0,1fr) auto` (mobile `auto minmax(0,1fr)` so the model name ellipsizes instead of pushing the brand off-screen); `min-width:0` on toolbar; model name capped `min(38vw,420px)`; safe-area insets on header/main padding; body keeps `100dvh; overflow:hidden`.
- Cards: `LLM_STATUS.running.label` → `Active, Idle`, `standby.label` → `Active, Sleeping`; `cls` values unchanged so badge colors apply; `processing` ("PROCESSING"), `standby_pending` ("Going to sleep") and the remote-agent branch untouched. `reasoningBudgetLabel()`: missing/non-numeric → `—`, `-1` → `Unlimited`, else `Math.round(budget/1024)` + `K tokens` (string args coerced). Context line renders `64K ctx · ` + muted `REASONING 16K tokens` span; effort row and Context formatting unchanged. Monitor link centered via `width:100%; text-align:center`.
- `tests/test_app.py` console assertion updated (settings button/modal/model name present, `console-close` absent). No other tests asserted the changed labels/markup.

## Key files / sources
- `templates/llm_console.html`, `static/js/llm-console.js`, `static/css/llm-console.css` — console toolbar, settings modal, font scale, viewport fit.
- `static/js/site.js` (`LLM_STATUS`, `reasoningBudgetLabel()`, `renderManagedCard()`), `static/css/llm-servers.css` — card labels, context line, centered monitor link.
- `tests/test_app.py` (~line 353) — console markup assertion.

## Done (verified)
- [x] Console reqs 1–6 (close button removed, status pinned right, settings modal with Save + persistence + a11y, 50% font minimum, model name in toolbar, no page scroll, test updated).
- [x] Card reqs 1–3 (centered monitor link, REASONING budget on the CONTEXT line with edge cases, `Active, Idle` / `Active, Sleeping` labels).
- [x] Integration-branch verification — `node --check static/js/site.js` + `static/js/llm-console.js` pass; `python -m unittest discover -s tests` 228 tests OK; `python -m compileall -q ...` pass; `node tests/test_charts.js`, `node tests/test_agent_ui.js`, `node tests/test_llm_browser.js` pass; `git diff --check` clean; diff limited to the seven intended files (no `data/`, no VERSION/SUPERVISOR_VERSION bumps).

## Failed / blocked (do not repeat)
- None. (Note: `tail` does not exist in this Windows shell — use `Select-Object -Last N`.)

## Next
1. Confirm the PR merges via owner CI (auto-merge job); after merge, optionally spot-check the console at ~360px and desktop across the three themes (modal, auto-scroll off, timestamps off, 50% font) and a card's state badges on a running dashboard.