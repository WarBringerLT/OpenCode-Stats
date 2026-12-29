# TASKS — Historical dashboard upgrade (2026-12-28)

This is the completed checklist for the original dashboard-upgrade effort, kept
for historical traceability. It is **not** the current roadmap or agent
workflow. See `AGENTS.md` for contribution/release rules and `PROGRESS.md` for
the active task checkpoint and verified next step.

The UI/SRV owner labels below describe that historical effort only.

## 1. General quality pass
- [x] Site feels less clunky / more user-friendly: smooth interactions, consistent tooltips, no native browser tooltips on custom charts, works at mobile widths. (Umbrella item — delivered via items 2–11.)

## 2. Account box (top right) must work — UI
- [x] Replace decorative `.avatar` span with a real `<button id="account-menu">` that opens/closes a dropdown `#account-panel`.
- [x] Panel shows owner info (LOCAL OWNER / personal workspace / this tab), session note (expires after 30 min idle), data source note.
- [x] Panel contains a red **Sign out** button that performs the same logout flow as the sidebar lock (POST `/api/logout` → `lockTab()`).
- [x] Closes on outside click, Escape, and on lock; `aria-expanded` toggled.
- Accept: clicking the avatar opens the panel; sign out returns to the login screen; token revoked server-side. — *Verified in browser: panel opens/closes, `aria-expanded` toggles true→false.*

## 3. Side nav-bar must never duplicate or stay visible when it should hide — UI
- [x] Single source of truth `body.sidebar-open` (drop `#sidebar.mobile-open`).
- [x] Backdrop element `#sidebar-backdrop` on mobile; click closes the nav.
- [x] Closed mobile sidebar is fully off-screen **and** `visibility:hidden` (not focusable/ghosting).
- [x] Closes on: backdrop click, Escape, nav item click / view change, resize past 760px.
- [x] `#mobile-menu` gets `aria-expanded`.
- Accept: rapid toggling, resize mobile↔desktop, and view switching never show two nav bars or a stuck-open nav. — *Code-verified (site.js:311–316 single toggle, 670/707/715/718 close paths); backdrop present in live DOM. Embedded browser has no viewport resize, so 390px rendering is code-level evidence only.*

## 4. Sign out button is red — UI
- [x] Danger red token (`--danger`, ~`#e5484d`) works across dark/amoled/light.
- [x] Sidebar "Lock this tab" styled red; account-panel "Sign out" is a solid red button.

## 5. Contribution calendar on thin layouts starts scrolled right — UI
- [x] After render, when viewport ≤760px set `.calendar-scroll.scrollLeft = scrollWidth` (newest days visible).
- [x] Re-scroll to end when resizing from wide → narrow.
- Accept: on a 390px-wide window the calendar shows the most recent week on first paint. — *Code-verified (site.js:449 initial scroll-right, 718–724 wide→narrow re-scroll via `wasNarrow`); viewport resize unavailable in the embedded browser, so 390px rendering is code-level evidence only.*

## 6. Custom accent-coloured scrollbar — UI
- [x] `.calendar-scroll` (and `.table-wrap`) get a modern thin scrollbar: accent-tinted rounded thumb, transparent track, hover brightens; Firefox `scrollbar-width/color` + WebKit `::-webkit-scrollbar` rules.
- Accept: scrollbar follows the active accent in every theme. — *CSS rules confirmed (site.css:14).*

## 7. Stat numbers highlighted in accent colour — UI
- [x] `.stat-card strong` values render in `var(--accent)`.
- [x] "16 ACTIVE DAYS" / "365 SESSIONS" labels split so the **number** is accent-coloured (`<b>`), label text stays faint.
- Accept: numbers pop in all themes/accents. — *Verified in browser screenshot: 130, 73.3M… render in accent.*

## 8. "lifetime sessions" → "Total sessions" — UI
- [x] Project preview row reads "N total sessions". — *Verified: wording present in live DOM.*

## 9. Overview shows LLM Servers Online / Total Tracked — UI + SRV data
- [x] 5th stat card: "LLM SERVERS", value `N / T` from `GET /api/servers` (`latest.healthy` count / total), foot "Online / total tracked"; "—" when nothing tracked. — *Verified: card renders "No servers tracked yet" with nothing tracked.*
- [x] `.stat-grid` switches to `auto-fit minmax(180px,1fr)` (2 cols ≤480px); Models-view token cards still look right.
- [x] Card updates on login, manual refresh, and auto-refresh.

## 10. Peak-hours chart: hover isolation + custom tooltip — UI
- [x] Hovering anywhere on `#hours-chart` dims all bars; only the hovered bar glows full accent; non-hover state keeps current peak styling.
- [x] Remove native `title` tooltips; show a sleek `#calendar-tooltip`-style tooltip: "14:00 – 15:00 UTC" + "N sessions started"; works on pointer and keyboard focus. — *Verified in browser: hover shows "00:00 – 01:00 UTC / 3 sessions started".*

## 11. Activity-over-time chart: cache series, deep-blue output, value tooltip — UI + SRV data
- [x] SRV: `read_stats` daily rows include `cache` (assistant `tokens.cache.read` per UTC day) — verified shape exists in real DB (12,216/12,330 messages).
- [x] UI: stacked area chart (cache values are ~10–25× input+output, lines would be unreadable): bottom→top cache **gray** `--chart-cache`, input **accent**, output **deep blue** `--chart-output` (`#5b7cf0` dark / `#3b5bdb` light). — *Verified: 6 chart paths render.*
- [x] Legend updated to Input / Output / Cache with matching dots. — *Verified: legend reads "Input tokens / Output tokens / Cache tokens" with legend-accent/output/cache dots.*
- [x] Hover: vertical guideline + dots at each band top + custom tooltip (date, Input, Output, Cache, Total) in the sleek accent style — no browser-default tooltip. — *Verified in browser: tooltip "Tuesday, December 1, 2026 · Input 31,990 · Output 13,036 · Cache 216,616 · Total 261,642".*

## 12. Auto-update every 15–120s via database hash — SRV + UI
- [x] SRV: `GET /api/stats/fingerprint` (authenticated) → `{"hash": "<sha256 hex>"}` of the OpenCode DB **plus its `-wal`** (content hash; stat short-circuit cache so unchanged files cost O(1)); 422 when unreadable.
- [x] SRV: config gains `refresh_interval` (int 15–120, default 60) — GET returns it, PUT validates it, absent = keep current.
- [x] UI: Settings panel "04 / AUTO-REFRESH" with `<select id="refresh-interval">` (15/30/45/60/90/120 s); saved with the config PUT; settings grid becomes 2×2. — *Verified: options 15–120 present, interval persisted.*
- [x] UI: polling loop at the configured interval — fetch fingerprint; hash changed → silently re-read `/api/stats` + `/api/servers` and re-render the live session's data (never clobbering settings inputs being edited); fingerprint error surfaces in `#db-alert`. — *Verified end-to-end: set 15s via encrypted config PUT, inserted fixture session (130→131), dashboard self-updated to 131; 8 fingerprint polls, 11 stats fetches observed.*
- [x] Loop pauses when tab hidden (polls on visibility return), stops on lock, guards against overlap; manual ↻ refresh still full-refreshes and re-syncs the hash.

## 13. Tests — SRV
- [x] Fixture: assistant message tokens include `cache.read`; assert `daily[].cache`.
- [x] Fingerprint tests: 401 unauthenticated; stable hash when unchanged; changes after DB write; 422 on missing file.
- [x] `refresh_interval` tests: default 60; rejects 14/121/"60"/60.5/bool; persists; absent keeps current.
- [x] Update existing config-equality assertions for the new `refresh_interval` key.
- [x] Full suite green: `python -m unittest discover -s tests -v` (10 tests pass incl. the encryption suite).

## 14. Docs & housekeeping — SRV
- [x] `docs/architecture.md`: fingerprint endpoint + stat short-circuit, `refresh_interval`, cache in daily aggregates, client auto-refresh, mobile sidebar behaviour, transport-encryption design + honest limits.
- [x] `README.md`: auto-refresh + new settings entry; transport-encryption note.
- [x] `PROGRESS.md` updated at completion (verified evidence only).
- [x] No `data/` ever staged; source-only commit at the end (no push unless asked). — *Staged diff audited: 11 source/doc files, zero data/secret/db matches.*

## 15. Verification
- [x] `node --check static/js/site.js` clean; grep: no `innerHTML`, no inline `style=`/`<style>`, no external URLs (CSP). — *Greps: 0/0/0; the 3 `http://` hits are SVG-namespace strings and a placeholder, not loaded resources.*
- [x] Unit tests green. — *10/10 pass.*
- [x] Isolated instance (temp data dir, separate port, synthetic fixture DB — real `data/` and the live 8787 service untouched): browser smoke of items 2–11 incl. 390px mobile sidebar + calendar scroll-right, tooltips, auto-refresh on fixture DB change. — *Smoke on :8791 passed for login, decrypted rendering, ciphertext-only wire bodies, account menu, tooltips, auto-refresh; 390px is code-level evidence (browser tool cannot resize viewport).*
- [x] `read_stats` sanity run against the real OpenCode DB (read-only) confirming `cache` aggregates (16 daily rows, cache=17.7M on 2026-12-28, 0.4s).

## 16. Session encryption — all browser↔server comms (requested 2026-12-28) — SRV now, UI after frontend lands
- [x] SRV: per-login/setup ephemeral ECDH P-256 exchange. Client sends `enc_key` = b64url of the uncompressed point (`0x04‖x‖y`), bound into the signed message `nonce:username:auth_pub:enc_key` (HMAC proof + ECDSA signature → tamper-evident client key commitment). Server generates a fresh pair per login, validates the client point is on P-256, and returns `enc_pub {x,y}` in the plaintext handshake response.
- [x] SRV: session key = HKDF-SHA256(salt=`opencode-stats-salt-v1`, info=`opencode-stats-session-v1:`+token, ikm=ECDH shared secret) → AES-256-GCM; held in memory only, destroyed on logout/expiry/restart; sessions store expiry+key, expired entries swept.
- [x] SRV: every authenticated `/api/*` JSON response encrypted as `{"enc":1,"iv":b64url,"ct":b64url}` (after_request hook) with AAD `token:method:path`; every non-handshake request body must be a matching envelope (plaintext/malformed/tampered → 400, fail-closed). Handshake = `/api/status`, `/api/challenge`, `/api/login`, `/api/setup` (plaintext; client derives the key from the login response). Unauthenticated 401s stay plaintext (no key exists).
- [x] SRV: `config_put` reads the decrypted body from `g.payload`; 16KB raw request cap still applies (bounds plaintext ≈12KB).
- [x] SRV: tests — envelope round-trip; raw bodies are ciphertext; plaintext body refused; tampered envelope refused; cross-session envelope refused (token-bound AAD+key); handshake endpoints plaintext; per-login key regeneration; existing tests migrated to a decrypting test-session helper.
- [x] SRV: docs — architecture.md security boundary (design + honest limits: server has no identity key → an active MITM at the exchange can still substitute keys; defense-in-depth against passive eavesdroppers/proxies, NOT a TLS replacement; loopback-only stands), README note.
- [x] UI (after frontend subagent): site.js generates a fresh ECDH pair per login, signs `nonce:user:pub:enc_key`, imports the server JWK, derives the AES-GCM key via WebCrypto, wraps `api()` to encrypt bodies/decrypt responses (plaintext for handshake/401s), and drops the key in `lockTab()`. — *Deviation from spec: key derived via `deriveBits` + manual HKDF-SHA256 (HMAC) because ECDH `deriveKey` is broken in the app's Chrome 158 build; output byte-identical to the server's. `generateKey` usages `[]` with fallback to `["deriveKey","deriveBits"]`.*
- [x] Verify: full test suite green; browser smoke on :8791 (login → network responses show only ciphertext envelopes). — *Login succeeded; `/api/stats` wire body is a pure `{"enc":1,…}` envelope; dashboard renders 130 decrypted sessions.*
