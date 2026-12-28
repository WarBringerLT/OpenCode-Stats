# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete - Dashboard UX upgrade (TASKS.md items 1–15) and per-session transport encryption (§16) implemented, verified, and committed source-only on `master` (not pushed). Owner enrollment still pending.

## Goal
- **Objective:** Deliver the requested dashboard UX upgrade (account menu, non-sticky mobile sidebar, red sign-out, calendar scroll-right, accent scrollbars/numbers, LLM-servers card, hover-isolated tooltips, stacked cache/output trend chart, 15–120s DB-hash auto-refresh) **and** encrypt all browser↔server comms with public/private keys regenerated each session.
- **Verify:** `python -m unittest discover -s tests -v` green; `node --check static/js/site.js` clean; CSP greps clean; isolated browser smoke on :8791 (temp data dir, synthetic fixture DB) showing login, decrypted dashboard, ciphertext-only wire bodies, account menu, tooltips, and live auto-refresh; real `data/` and the live :8787 service untouched; source DB read-only.
- **Scope:** Existing `E:\HomeVault AI\Projects\OpenCode Stats` project. Preserve the source database and encrypted configuration. No password supplied in chat.

## Decisions
- **Encryption:** per-login/setup ephemeral ECDH P-256; client `enc_key` (uncompressed point) bound into the signed message `nonce:username:auth_pub:enc_key`; server returns a fresh `enc_pub {x,y}`; session key = HKDF-SHA256(salt `opencode-stats-salt-v1`, info `opencode-stats-session-v1:<token>`, ikm = ECDH secret) → AES-256-GCM envelopes `{"enc":1,"iv","ct"}` with AAD `token:method:path`. Handshake endpoints + unauth 401s stay plaintext; all other bodies must be envelopes (fail-closed 400). Keys memory-only, destroyed on logout/expiry/restart.
- **Honest limit (documented):** app-layer encryption over HTTP is not MITM-safe by itself (no server identity key); it is defense-in-depth against passive eavesdroppers/proxies, not a TLS replacement.
- **WebCrypto workaround:** browser derives the key via `deriveBits` + manual HKDF (HMAC) because ECDH `deriveKey` is broken in the app's Chrome 158 build; output is byte-identical to the server's. ECDH `generateKey` usages tried `[]` first, falling back to `["deriveKey","deriveBits"]`.
- Split of work: lead owned backend/tests/docs; one frontend subagent owned the four UI files per a fixed API contract; lead reviewed, fixed, and verified.
- Challenge-response auth, memory-only bearer token, encrypted config at rest, and read-only source DB are unchanged from the prior effort.

## Key files / sources
- `app.py` - guard/after_request encryption, ECDH handshake, session keys, `config_put` from `g.payload`.
- `static/js/site.js` - client ECDH→HKDF derivation, `api()` envelope encrypt/decrypt, login binding.
- `analytics.py` - `read_stats` daily `cache` aggregates; `db_fingerprint` (main DB + `-wal`).
- `tests/test_app.py` - `SessionClient` decrypting helper + encryption/isolation tests.
- `docs/architecture.md` / `README.md` - security boundary + transport-encryption limits.
- `TASKS.md` - the full requested checklist (§1–16) with acceptance criteria.

## Done (verified)
- [x] Backend encryption (handshake, envelopes, fail-closed bodies, `config_put`) - Verified by: 10/10 `python -m unittest discover -s tests -v`, incl. envelope round-trip, ciphertext-only raw bodies, plaintext/tampered/cross-session refusal, per-login key regeneration.
- [x] `db_fingerprint` + `refresh_interval` config + `cache` daily aggregates - Verified by: fingerprint/refresh tests and real-DB read-only sanity run (cache=17.7M on 2026-12-28).
- [x] Frontend UX items 2–12 - Verified by: subagent `node --check`/grep + lead DOM checks (account menu toggles, tooltip "00:00 – 01:00 UTC / 3 sessions started", accent stat numbers, LLM-servers card, stacked chart, refresh field).
- [x] Client encryption integration - Verified by: isolated :8791 browser login → dashboard renders 130 decrypted sessions; network `/api/stats` body is a pure ciphertext envelope.
- [x] Auto-refresh end-to-end - Verified by: set interval to 15s via encrypted config PUT, inserted a fixture session (130→131), dashboard self-updated to 131 with no manual refresh (8 fingerprint polls observed).
- [x] Mobile sidebar / calendar scroll-right logic - Verified by: code inspection (single `body.sidebar-open`, scrollRight at ≤760px, wide→narrow re-scroll, backdrop/close handlers).
- [x] Docs updated (architecture security boundary + README transport note) - Verified by: file edits.

## Failed / blocked (do not repeat)
- WebCrypto ECDH `deriveKey` fails in the app's Chrome 158 build ("Cannot create a key using the specified key usages" / sequence error) regardless of key generation; `deriveBits` works. Do not rely on `deriveKey` for ECDH here.

## Next
None for this effort — it is complete and committed source-only on `master` (not pushed). Remaining user actions: owner enrollment for the real account, and optionally discarding the isolated :8791 smoke instance and its temp data dir.