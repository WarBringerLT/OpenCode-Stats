# Architecture and data guide

## Layout and lifecycle

`run.py` starts Waitress on `127.0.0.1:8787` by default; `app.py` creates a Flask app, initializes `data/stats.sqlite3` and `data/secret.key`, and exposes the UI and API. `templates/index.html` is the single page; `static/css/site.css`, `static/css/monitor.css` and `static/js/site.js` supply UI, rendering, and Web Crypto login. `analytics.py` opens the configured OpenCode database read-only on every refresh. `scripts/check_source.py` is a privacy-aware compatibility check; `scripts/reset_owner.py` stages local owner recovery; `tests/` contains self-contained tests with synthetic databases.

Only `data/` is persistent app data and it is ignored by git. The app has no polling jobs, migration of the OpenCode database, CDN, third-party fonts, cookies or user account sync. Browser theme/accent are the only values in localStorage; auth tokens exist in JS memory and expire after 30 idle minutes server-side. Reload, close, or new tab => login again. The app uses restrictive CSP and no inline scripts.

## OpenCode V2 SQLite source

Default: `~/.local/share/opencode/opencode.db`. The exact location can vary per installation; set it in Configuration. The app uses SQLite URI `mode=ro` and `PRAGMA query_only=ON` so it reads committed transactions and the live WAL without mutating the source. Keep the original `-wal` file with the source; never copy just the main `.db` while OpenCode is running.

Relevant observed tables and fields (not a formal public schema contract):

| Table | Fields used | Interpretation |
|---|---|---|
| `session_v2` | `id`, `directory`, `title`, `time_created`, `tokens_input`, `tokens_output`, `tokens_reasoning`, `tokens_cache_read`, `tokens_cache_write` | Session metadata and recorded aggregate counters; timestamps are milliseconds since Unix epoch. `directory` groups projects. |
| `session_message` | `type`, `data`, `time_created` | Message type counts; JSON `data.text` gives user text length, `data.model.providerID/modelID` and `data.tokens.*` identify assistant-model usage. Assistant messages provide daily token activity. |
| `session_part` | `type`, `data` | Text, reasoning, and tool parts. Not read because it can contain private chat and tool output. |

`session_v2` counters are authoritative for overview totals. Model and daily totals from `session_message.data` may be lower, for example when message histories were compacted or omitted. **Input** means OpenCode's fresh-input counter; **cache read** is repeated context and is not unique text; **processed** is input + cached reads; **output** is assistant-generated tokens. **User-written tokens** are *not* a counter: estimate = total stored user message characters ÷ 4. JSON extraction uses SQLite JSON functions. Sessions started, not messages, drive the 365-day heatmap and hourly histogram; both use **UTC**. Hovering a calendar day uses daily message/token aggregates; selecting it requests `/api/day/YYYY-MM-DD` for up to 100 session summaries, without raw message bodies. Peak-hour bars are labelled every three hours; insights summarize the busiest weekday, sessions in the last 30 days and longest active-day streak. Project ranking uses sessions created in the last 30 UTC days, with lifetime sessions as secondary sort. Top sessions rank input + output + cache reads. Current work is inferred from recently *started* sessions, not actual live activity.

Before extraction the app checks for expected tables and session columns. If the schema changes, the API returns a visible error rather than guessing. A query reads the live database on each refresh; large histories can cost time. No stats snapshot is written to disk.

## Security boundary

At setup the client receives server-generated username/password salts and a one-time nonce. It hashes `salt || username` with SHA-256 and derives a 32-byte password verifier using PBKDF2-HMAC-SHA256 (310,000 iterations). It generates a fresh P-256 ECDSA keypair, signs `nonce:usernameHash:publicKey`, and HMACs the same string with the verifier. Setup sends the verifier **only on the local loopback connection**; later logins send only a one-use proof and ephemeral public key/signature. Server nonces expire after 90 seconds and are consumed, even for failed attempts. There is a per-IP 12-challenge/minute rate limit. The server stores only username digest, salts and verifier. Successful login issues a cryptographically random, per-tab bearer token (memory-only), with 30-minute idle expiry; logout revokes it.

**Limits:** This is challenge-response, **not PAKE**. A stolen stored verifier is sufficient to authenticate and should be considered a credential. On initial setup the verifier crosses the loopback channel. A compromised host, malicious browser extension, in-process script, or unprotected remote HTTP link can defeat the protections. The user-selected password is not recoverable from the database but can be guessed offline from the stored verifier. Use a long unique password, keep the host protected, and use real HTTPS before any remote access. The ephemeral signature binds the proof to a new key but does not substitute for TLS or protect against active MITM. The username digest does not hide low-entropy names from offline guessing.

The app's configuration object is encrypted using AES-256-GCM with a new random nonce each save. The encryption key is HMAC-SHA256 of `data/secret.key` and the stored verifier (domain separated). This encrypts **app configuration in `data/stats.sqlite3`**, not source `opencode.db`, app code, or the salts/verifier. The separate key file must be backed up securely, with OS permissions restricted. File-level disk encryption is recommended for the original OpenCode database and backups. In memory the service can read the key/config; host compromise is out of scope. Encrypting settings is not equivalent to encrypted SQLite pages, WAL or backups—ciphertext only is stored in the app's SQLite payload.

### Local owner recovery

Stop the web service first: otherwise old in-memory bearer tokens remain valid and a concurrent configuration update could race the reset. `python scripts/reset_owner.py` checks that port 8787 is closed (override `--port` if needed), decrypts the current configuration using the existing stored verifier and local `secret.key`, and **atomically** replaces the old account/config rows with a recovery row. The preserved configuration is encrypted under the local secret with a separate recovery AAD. A 256-bit random one-use recovery code is placed in `data/recovery-code.txt` (local-only, git-ignored); only its SHA-256 digest is stored in SQLite. The setup API remains local-only and requires that code; when a new browser-derived verifier is enrolled, the preserved settings/history are re-encrypted under the new key in the same SQLite transaction, the recovery row is deleted, and the code file is removed. A server restart revokes all previous tab sessions. The code is a powerful recovery credential while present: protect the local file and delete it after completion if the process fails to do so. Losing both code and matching `secret.key` prevents this recovery path.

### Monitoring history

The server probes configured local/private endpoints at launch and every five minutes while the Waitress process runs. Manual **Ping all servers** triggers an immediate check. Each sample records a timestamp, elapsed milliseconds and either a 2xx healthy result, a non-2xx unhealthy response, or no response. Up to 320 samples per endpoint are retained for the rolling last 24 hours; settings changes keep history only for still-configured URLs. Samples live *inside the encrypted configuration payload* and are committed atomically to the app's SQLite database. The API exposes per-server history only to an authenticated tab. The chart's Y axis is response time in milliseconds; yellow marks an unhealthy HTTP response, red marks no response. The heartbeat animation is visual feedback for a browser-initiated ping (or a changed sample on refresh), not a real-time push from the server. Downtime while the service is stopped has no synthetic samples.

The site requires a bearer token for every private API. No cookie implies no ambient-auth CSRF; write requests also reject mismatched `Origin`, and responses have a restrictive same-origin CSP. No prompts or session body text leave the source database; user text is counted by length only. Configured probe URLs reject credentials, arbitrary paths, public IPs and redirects and cap timeouts to 2.5 seconds. Only literal local/private IPs or `localhost` are accepted; `localhost` resolution depends on host configuration. Monitoring a private server is still a network request from the web service—configure only trusted endpoints.
Health probes ignore ambient `HTTP_PROXY`/`HTTPS_PROXY` settings so private URLs cannot accidentally be sent through a configured proxy.

## Troubleshooting and extension

- If the dashboard shows “could not read database,” visit Configuration, check the absolute path and source database permissions. The app accepts `.db`, `.sqlite`, `.sqlite3`.
- If app settings cannot decrypt, restore **both** `data/stats.sqlite3` and its matching `data/secret.key`. There is deliberately no silent key regeneration when a malformed key exists.
- For new OpenCode schema versions: inspect a **synthetic or securely local** database first; update `analytics.py` adapters and tests, then review confidentiality effects.
- To add more data: aggregate in SQL or Python and return only necessary summaries; never expose raw `data` blobs or filenames outside intended project labels.

Sources: [OpenCode V2 docs](https://opencode.ai/docs/), [Flask documentation](https://flask.palletsprojects.com/), [Waitress documentation](https://docs.pylonsproject.org/projects/waitress/), [cryptography AES-GCM reference](https://cryptography.io/en/latest/hazmat/primitives/aead/).
