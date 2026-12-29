# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete — CSS-only fix merged via PR #31 (`0f1cb32`); required CI passed, owner auto-merge ran, and release v1.5.1 was published by the dispatched release workflow.

## Goal
- **Objective:** Mobile sidebar keeps the Log out button fully on-screen (more bottom padding, dynamic-viewport height) and its nav list scrolls internally with no visible scrollbar when categories outgrow the panel.
- **Verify:** `git diff --check`, `node --check static/js/site.js`, `node tests/test_charts.js`, Python suite (66 tests), CSS brace-balance check, scoped diff audit, hosted PR CI/merge status.
- **Scope:** `static/css/site.css` only; no template/JS/Python changes; desktop behaviour must stay visually identical when content fits.

## Decisions
- The sidebar `<nav>` is the single scrollable flex region (`flex:1 1 auto;min-height:0;overflow-y:auto`): pinned bottom section (version + Log out) can never be pushed off-screen, and future nav categories simply extend the scrollable list -> rationale: minimal CSS-only change, no DOM/JS risk.
- Scrollbar hidden via `scrollbar-width:none` (Firefox) + `::-webkit-scrollbar{display:none}` (WebKit/Blink); touch/wheel/keyboard scrolling still work -> owner requested no visible vertical scrollbar.
- Mobile height uses the `100vh` -> `100dvh` fallback pattern (same as `.loading-screen`) plus `padding-bottom:calc(38px + env(safe-area-inset-bottom))`: root cause of the clipped button was `100vh` exceeding the visible viewport on mobile browsers -> fixes the real cause, not just extra padding.
- `overscroll-behavior:contain` on the nav so the page behind the drawer does not scroll when the list reaches its end.

## Key files / sources
- `static/css/site.css` — `.sidebar nav` scroll rules (base) and mobile `.sidebar` height/padding rules in the `max-width:760px` block.
- `templates/index.html:67-84` — sidebar DOM (unchanged; `nav` + `.sidebar-bottom` structure the CSS targets).

## Done (verified)
- [x] Added internal hidden-scrollbar nav scrolling and mobile bottom padding/`dvh` height — Verified by: diff review (2 hunks, `static/css/site.css` only).
- [x] Ran repository checks — Verified by: `node --check static/js/site.js`, `node tests/test_charts.js` (passed), `python -m unittest discover -s tests` (66 tests, OK), CSS brace balance OK, `git diff --check` clean.
- [x] Pushed `fix/mobile-sidebar-scroll`, opened PR #31, and tracked the hosted outcome — Verified by: required CI job passed; auto-merge commit `0f1cb32` merged 2026-12-29; release workflow run `52618170649` succeeded and published v1.5.1.

## Failed / blocked (do not repeat)
- None.

## Next
None — complete.
