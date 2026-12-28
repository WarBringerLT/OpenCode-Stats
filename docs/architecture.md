# Architecture and data guide

## Layout and lifecycle

`run.py` starts Waitress on `127.0.0.1:8787` by default; `app.py` creates a Flask app, initializes `data/stats.sqlite3` and `data/secret.key`, and exposes the UI and API. `templates/index.html` is the single page; `static/css/site.css` and `static/js/site.js` supply UI, rendering, and Web Crypto login. `analytics.py` opens the configured OpenCode database read-only on every refresh. `scripts/check_source.py` is a privacy-aware compatibility check; `tests/` contains self-contained tests with synthetic databases.

Only `data/` is persistent app data and it is ignored by git. The app has no polling jobs, migration of the OpenCode database, CDN, third-party fonts, cookies or user account sync. Browser theme/accent are the only values in localStorage; auth tokens exist in JS memory and expire after 30 idle minutes server-side. Reload, close, or new tab => login again. The app uses restrictive CSP and no inline scripts.

## OpenCode V2 SQLite source

Default: `~/.local/share/opencode/opencode.db`. The exact location can vary per installation; set it in Configuration. The app uses SQLite URI `mode=ro` and `PRAGMA query_only=ON` so it reads committed transactions and the live WAL without mutating the source. Keep the original `-wal` file with the source; never copy just the main `.db` while OpenCode is running.

Relevant observed tables and fields (not a formal public schema contract):

| Table | Fields used | Interpretation |
|---|---|---|
| `session_v2` | `id`, `directory`, `title`, `time_created`, `tokens_input`, `tokens_output`, `tokens_reasoning`, `tokens_cache_read`, `tokens_cache_write` | Session metadata and recorded aggregate counters; timestamps are milliseconds since Unix epoch. `directory` groups projects. |
| `session_message` | `type`, `data`, `time_created` | Message type counts; JSON `data.text` gives user text length, `data.model.providerID/modelID` and `data.tokens.*` identify assistant-model usage. Assistant messages provide daily token activity. |
| `session_part` | `type`, `data` | Text, reasoning, and tool parts. Not read because it can contain private chat and tool output. |

`session_v2` counters are authoritative for overview totals. Model and daily totals from `session_message.data` may be lower, for example when message histories were compacted or omitted. **Input** means OpenCode's fresh-input counter; **cache read** is repeated context and is not unique text; **processed** is input + cached reads; **output** is assistant-generated tokens. **User-written tokens** are *not* a counter: estimate = total stored user message characters ÷ 4. JSON extraction uses SQLite JSON functions. Sessions started, not messages, drive the 365-day heatmap and hourly histogram; both use **UTC**. Project ranking uses sessions created in the last 30 UTC days, with lifetime sessions as secondary sort. Top sessions rank input + output + cache reads. Current work is inferred from recently *started* sessions, not actual live activity.

Before extraction the app checks for expected tables and session columns. If the schema changes, the API returns a visible error rather than guessing. A query reads the live database on each refresh; large histories can cost time. No stats snapshot is written to disk.

## Security boundary

At setup the client receives server-generated username/password salts and a one-time nonce. It hashes `salt || username` with SHA-256 and derives a 32-byte password verifier using PBKDF2-HMAC-SHA256 (310,000 iterations). It generates a fresh P-256 ECDSA keypair, signs `nonce:usernameHash:publicKey`, and HMACs the same string with the verifier. Setup sends the verifier **only on the local loopback connection**; later logins send only a one-use proof and ephemeral public key/signature. Server nonces expire after 90 seconds and are consumed, even for failed attempts. There is a per-IP 12-challenge/minute rate limit. The server stores only username digest, salts and verifier. Successful login issues a cryptographically random, per-tab bearer token (memory-only), with 30-minute idle expiry; logout revokes it.

**Limits:** This is challenge-response, **not PAKE**. A stolen stored verifier is sufficient to authenticate and should be considered a credential. On initial setup the verifier crosses the loopback channel. A compromised host, malicious browser extension, in-process script, or unprotected remote HTTP link can defeat the protections. The user-selected password is not recoverable from the database but can be guessed offline from the stored verifier. Use a long unique password, keep the host protected, and use real HTTPS before any remote access. The ephemeral signature binds the proof to a new key but does not substitute for TLS or protect against active MITM. The username digest does not hide low-entropy names from offline guessing.

The app's configuration object is encrypted using AES-256-GCM with a new random nonce each save. The encryption key is HMAC-SHA256 of `data/secret.key` and the stored verifier (domain separated). This encrypts **app configuration in `data/stats.sqlite3`**, not source `opencode.db`, app code, or the salts/verifier. The separate key file must be backed up securely, with OS permissions restricted. File-level disk encryption is recommended for the original OpenCode database and backups. In memory the service can read the key/config; host compromise is out of scope. Encrypting settings is not equivalent to encrypted SQLite pages, WAL or backups—ciphertext only is stored in the app's SQLite payload.

The site requires a bearer token for every private API. No cookie implies no ambient-auth CSRF; write requests also reject mismatched `Origin`, and responses have a restrictive same-origin CSP. No prompts or session body text leave the source database; user text is counted by length only. Configured probe URLs reject credentials, arbitrary paths, public IPs and redirects and cap timeouts to 2.5 seconds. Only literal local/private IPs or `localhost` are accepted; `localhost` resolution depends on host configuration. Monitoring a private server is still a network request from the web service—configure only trusted endpoints.

## Troubleshooting and extension

- If the dashboard shows “could not read database,” visit Configuration, check the absolute path and source database permissions. The app accepts `.db`, `.sqlite`, `.sqlite3`.
- If app settings cannot decrypt, restore **both** `data/stats.sqlite3` and its matching `data/secret.key`. There is deliberately no silent key regeneration when a malformed key exists.
- For new OpenCode schema versions: inspect a **synthetic or securely local** database first; update `analytics.py` adapters and tests, then review confidentiality effects.
- To add more data: aggregate in SQL or Python and return only necessary summaries; never expose raw `data` blobs or filenames outside intended project labels.

Sources: [OpenCode V2 docs](https://opencode.ai/docs/), [Flask documentation](https://flask.palletsprojects.com/), [Waitress documentation](https://docs.pylonsproject.org/projects/waitress/), [cryptography AES-GCM reference](https://cryptography.io/en/latest/hazmat/primitives/aead/).
