# Big Update — task list and progress

One status block per requested item; update this file at milestones. Keep each item summary under 1,000 words. Do not include private paths, credentials, logs, database contents, or model data.

## Overall
- **Status:** Active — isolated branch `feat/config-llm-dashboard-bigupdate`.
- **Base:** `origin/master` at `7037c69` (PR #15 merge); original dirty checkout remains untouched.
- **Acceptance:** Items 1–9 implemented and verified without build/compile issues; then two independent UI/UX review passes (desktop wide, mobile), incorporate justified refinements; full checks, review diff, submit owner-authored PR, track hosted CI and automated merge/release outcome.
- **Coordination:** Main agent owns integration and final verification. Bounded read-only audits are in progress. UI/UX architect subagent is to be engaged only after items 1–9 pass.

## 1. Configuration → Auto-start
- **Request:** New “Auto-start” group, enabled by default; checked + Save installs/keeps a Windows scheduled task that checks every five minutes and starts the app if absent; unchecked + Save removes it; launch after login/reboot.
- **Plan/constraints:** Authenticated settings only; encrypted preference; use a small script and Task Scheduler action with explicit app root/interpreter, no shell injection, no duplicate process; preserve current running instance. Non-Windows should report unsupported rather than pretend success.
- **Status:** Implemented; API and helper tests pass. Real Task Scheduler installation was deliberately not exercised.
- **Verify:** Synthetic config/API tests; script unit tests for install/remove/command construction; safe task action; document actual Windows behavior. Do not modify the user’s machine task during tests.

## 2. Managed llama LLM Servers / concurrency switcher
- **Request:** Rename “MANAGED PROCESSES” to “Managed llama LLM Servers”; configure maximum concurrent active models. When the limit is reached, put an inactive model into lazy/sleep mode to free VRAM; wake the requested server and sleep another when necessary.
- **Plan/constraints:** Need validate what llama-server supports for sleep/wake and how request activity is observable. Avoid restarting or changing desired state in ways that cause request loss. Persist global limit in encrypted config. Define fairness/idle behavior from evidence.
- **Status:** Implemented and focused controller/API tests pass. Dashboard switching requires a fresh metrics sample showing no in-flight requests; native sleep and `/props`/`/metrics` telemetry are supported.
- **Verify:** Deterministic controller tests with mocked process/activity signals, concurrency boundary cases, persistence/API/UI; no real model launches.

## 3. Advanced server settings save/load
- **Request:** Find why advanced inputs show blank when reopening saved server and ensure they persist.
- **Status:** Existing advanced fields remain collected and persisted; API regression coverage verifies representative values survive update/reopen.
- **Verify:** Round-trip tests for representative advanced flags, explicit empty/default behavior, backward-compatible saved definitions, UI reopen test where feasible.

## 4. Configuration layout
- **Request:** Reduce oversized gaps and waste; make the page compact/elegant without breaking forms or responsive behavior.
- **Status:** Implemented with a tighter Configuration grid; awaiting desktop/mobile review.
- **Verify:** Existing selectors/actions unchanged; inspect desktop and narrow layouts in final UX passes; CSS/static checks.

## 5. Plain-language labels
- **Request:** Explain or rename terms such as “FRESH INPUT” for nontechnical users.
- **Plan:** Audit visible jargon and replace only where meaning remains precise; add concise helper descriptions where renaming alone loses distinction.
- **Status:** Implemented plain-language processed/prompt/cached/generated explanations; five-decimal precision appears at billion-scale overview totals.
- **Verify:** Search visible strings and inspect terminology in desktop/mobile review; update relevant docs.

## 6. Sidebar icons
- **Request:** Regenerate all sidebar icons except Changelog, whose existing style is the reference; make others match it.
- **Status:** Sidebar uses a consistent icon treatment while preserving Changelog’s existing icon; awaiting visual/accessibility review.
- **Verify:** Inspect markup/CSS/SVG consistency, accessible labels, active states, all themes and responsive sidebar; no third-party assets.

## 7. Change password
- **Request:** Add password change from the top-right user circle.
- **Status:** Implemented using one-time challenge verification, password-derived re-encryption of settings/session keys, and account-menu UI. Tests cover bad/current password, new login and preservation of active session.
- **Constraints:** Follow existing challenge-response/session security; never expose/store raw password or weaken fail-closed auth; consider current session rotation/revocation and multi-tab behavior.
- **Verify:** Synthetic auth tests for success, invalid current password, rate/nonce handling, session behavior; accessible UI flow.

## 8. Overview token precision
- **Request:** Show processed and generated tokens with five decimal places around billion-scale values, so growth is visible.
- **Plan:** Keep sensible formatting at small magnitudes and provide fractional display at large magnitudes without changing underlying values.
- **Status:** Implemented; chart formatter tests cover zero, billions, trillions and rounding threshold.
- **Verify:** Formatter tests for 0, small values, 1B, and threshold/rounding behavior; ensure no NaN or misleading truncation.

## 9. llama-server pp/tg speed telemetry
- **Request:** Extract prompt-processing and token-generation speed while servers run; expose useful performance stats.
- **Status:** Implemented loopback-only metrics polling, finite-gauge parsing, and API/UI exposure. Focused tests cover labels, sleeping state, request counts, and clearing stopped-server telemetry.
- **Verify:** Use documented/observed llama-server signals; mock endpoint/log input; ensure unavailable/idle/stale values are explicit and no prompt text is retained or displayed.

## 10. Two-pass UI/UX architect review
- **Gate:** Start only after items 1–9 have passed local checks.
- **Pass A:** Desktop wide-layout inspection, visual hierarchy/spacing, explanations, groupbox descriptions, density and consistency. Record actionable evidence; no unrelated redesign.
- **Pass B:** Mobile inspection: drawer, stacked controls, tables, overflow, tap targets, readable density and form usability.
- **Status:** Both review passes returned. Applied scoped fixes for limit/slot clarity, metrics-result explanation, mobile tap targets, compact server-control sizing, and decorative Changelog icon accessibility. Desktop wide layout was not directly measured because the browser viewport remained 800 CSS px; mobile findings were source-based because viewport emulation was unavailable.
- **Verify:** Recheck each accepted fix in the affected viewport and run frontend/full test suite.

## Final integration gates
- `[x]` Python suite: `python -m unittest discover -s tests -v` — 59 passed.
- `[x]` Python compile: `python -m compileall -q app.py analytics.py recovery.py run.py scripts tests`
- `[x]` JS syntax and charts: `node --check static/js/site.js`; `node tests/test_charts.js`
- `[x]` `git diff --check`; reviewed changed/staged paths; only intended source, docs, tests and progress files included.
- `[x]` Desktop/mobile UX review reports received and actionable recommendations applied. Limitation: no direct ≥1440px or narrow-device viewport emulation in the browser tool.
- `[x]` Explicit-source staging audit; commit `9e4ebac` pushed; PR #16 opened.
- `[ ]` Track automated merge and release outcome; report exact evidence or blocker
