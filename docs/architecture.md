# Architecture and data guide

## Layout and lifecycle

The dashboard CSP explicitly permits `manifest-src 'self'`. Without it, `default-src 'none'` blocks Chrome from loading the linked app manifest even when its URL returns HTTP 200 directly. Check the page in Chrome DevTools under Application → Manifest when diagnosing install failures.

Configuration uses five accessible tab panels—Data & refresh, Endpoint Monitoring, Site access, Appearance, and Updates & service—matching the LLM dashboard's tab navigation. The selected panel is remembered in per-tab sessionStorage; the endpoint monitor's Edit shortcut opens Endpoint Monitoring. Existing form fields remain mounted while hidden, so Save configuration still submits the same combined settings payload. Site access saves separately after a warning and asks again before restarting, and hosts the Device Trust card that downloads the public CA certificate. Appearance applies immediately in browser localStorage; CA download opens the same public-certificate instructions as the pre-sign-in entry point.

Site access lives in the existing encrypted app configuration as `{"site_access":{"host":…,"port":…}}`. `site_access.py` reads this payload from app SQLite in read-only mode before Hypercorn binds; it never touches OpenCode's source SQLite. Only loopback, wildcard, or currently assigned active IPv4 interfaces are selectable, including VPN addresses. The site-access API uses the authenticated encrypted session guard; saving preserves all other settings/history and does not restart the process. Explicit `OPENCODE_STATS_HOST`/`OPENCODE_STATS_PORT` override the saved values for emergency recovery and lock the UI editor. The Windows logon watchdog and stopped-service owner reset check use the configured bind and port. Generated `.tls/` credentials retain the same CA and key material when a new host needs SANs: on launch only the public leaf certificate is reissued and atomically replaced; wildcard bind covers currently assigned IPv4 interfaces. Custom certificates are never modified. IP-specific browser trust still requires that the address in the URL appear in the leaf's SAN; a new browser origin has its own tab session.

A dark, full-screen loading overlay covers initial session restoration, dashboard rendering and the window load event; the login handshake uses the same overlay. Its progress text follows real startup milestones (encrypted-session restoration is distinct from a fresh ECDH login), with a minimum 550 ms display, a further 300 ms after window load on initial navigation, and a 300 ms fade. The overlay does not modify the selected theme or store any session data.

`run.py` starts Hypercorn with HTTPS on `127.0.0.1:8787` by default; `OPENCODE_STATS_HOST`/`OPENCODE_STATS_PORT` override the bind address. `POST /api/setup` stays loopback-only regardless of the bind. `app.py` creates a Flask app, initializes `data/stats.sqlite3` and `data/secret.key`, and exposes the UI and API. `templates/index.html` is the single page; `static/css/site.css`, `static/css/monitor.css` and `static/js/site.js` supply UI, rendering, and Web Crypto login. On narrow screens the sidebar is an off-canvas drawer driven by a single `body.sidebar-open` class with a click-to-close backdrop; it closes on backdrop tap, Escape, navigation and resize past the breakpoint, so it can never render twice or stay stuck open. `analytics.py` opens the configured OpenCode database read-only on every refresh. `scripts/check_source.py` is a privacy-aware compatibility check; `scripts/reset_owner.py` stages local owner recovery; `tests/` contains self-contained tests with synthetic databases.

`tls_manager.py` creates the private CA and server certificate on first launch and reuses existing credentials; incomplete files fail closed. Both `OPENCODE_STATS_TLS_CERT` and `OPENCODE_STATS_TLS_KEY` can instead select existing credentials; a supplied certificate is never modified, and when its SAN list lacks an address the bind needs (the bind IP, or every assigned interface for a wildcard bind) the server prints a startup warning listing the missing addresses. Hypercorn serves TLS directly with the original client address; no proxy is involved. The WSGI body limit is 16 KiB. `scripts/create_tls.py` creates a private CA and a server certificate for the selected IP and loopback; it never overwrites an existing directory. Every new directory gets separate OS-random EC keys, random certificate serials and a random CA display-name suffix; existing installs are unchanged. `.tls/` and certificate extensions are git-ignored and rejected by the release builder, including public `.crt` files. CA and server private keys must remain private. Trust the CA only on intended client devices; it can authenticate other sites too. See the README for setup and renewal limitations.

Mobile installation uses `static/manifest.webmanifest` and local 192/512px PNG icons (plus a 180px Apple touch icon) matching `static/favicon.svg`. `scripts/generate_pwa_icons.py` regenerates them with Pillow when the logo changes; Pillow is not needed to run the dashboard. The manifest launches `/` in standalone display mode and never embeds an IP address. The pass-through service worker (`static/service-worker.js`) is served with `Service-Worker-Allowed: /` and registered with scope `/`, matching the manifest's start URL and scope even though the worker script is under `/static/`. It forwards every request to the network untouched and installs no cache, so HTML and API responses remain `no-store`, private stats are never cached for offline use, and launching the app requires the server to be reachable. A worker is not a current Chromium menu-install requirement, but matching scopes avoids a worker/start-URL mismatch in browsers that check it. Installability on a LAN address also requires a certificate trusted by the phone for that exact address. Firefox on Android may use a home-screen shortcut instead of a separate installed app.

Trust onboarding on the sign-in page is available only after owner setup and only when the active TLS certificate has a neighboring `ca.crt` whose EC public key verifies the server certificate. `run.py` passes the exact active certificate and adjacent CA paths into `create_app`; the app never browses arbitrary paths or serves TLS keys. `GET /ca.crt` serves only that public PEM CA as a no-store attachment, without authentication because browser crypto/login can be unavailable before the device trusts the CA. `GET /api/status` exposes `ca_available` and the CA's SHA-256 certificate fingerprint so the UI can show the button and suggest OS instructions (with manual override). The sign-in button is hidden when the page is HTTPS and the browser reports a secure context; the Configuration download remains available. This is only a browser-context signal, not proof that the CA was installed: page JavaScript cannot inspect the device trust store, and a browser exception may still report a secure context. Nothing is published before owner setup or when no matching CA exists. The fingerprint on the same page is informational only; a newly joining device must verify it through a separate trusted channel. A publicly trusted custom certificate without a local CA file does not offer a CA download.

Persistent app data resides in `data/`; private HTTPS keys reside in `.tls/`. Both are ignored by git. The app has no migration of the OpenCode database, no CDN, no third-party fonts, no cookies or user account sync. Browser theme, accent, and the snow-effects preference are non-sensitive appearance values stored in localStorage; snow is enabled by default and can be toggled in Configuration. The bearer token and its session key live in the tab's JS heap plus that tab's sessionStorage, so a reload — or a server restart/update — continues the same session instead of forcing a sign-in; the session still expires after 30 idle minutes server-side, and sign-out, session expiry or closing the tab ends it (new tab => login again). The app uses restrictive CSP and no inline scripts. The dashboard auto-refreshes: the browser polls `GET /api/stats/fingerprint` at the configured interval (15–120 seconds, `refresh_interval` in Settings) and silently re-reads and re-renders the stats whenever the source database's content hash changes. The fingerprint also carries the server version; when it changes underneath an open tab the tab hard-reloads itself, and static assets are served from content-hash-versioned URLs, so an updated build is always picked up without a manual cache reset. Auto-refresh never rewrites the Configuration form, so in-progress edits are not clobbered; polling pauses while the tab is hidden.

## OpenCode V2 SQLite source

Default: `~/.local/share/opencode/opencode.db`. The exact location can vary per installation; set it in Configuration. The app uses SQLite URI `mode=ro` and `PRAGMA query_only=ON` so it reads committed transactions and the live WAL without mutating the source. Keep the original `-wal` file with the source; never copy just the main `.db` while OpenCode is running.

Relevant observed tables and fields (not a formal public schema contract):

| Table | Fields used | Interpretation |
|---|---|---|
| `session_v2` | `id`, `directory`, `title`, `time_created`, `tokens_input`, `tokens_output`, `tokens_reasoning`, `tokens_cache_read`, `tokens_cache_write` | Session metadata and recorded aggregate counters; timestamps are milliseconds since Unix epoch. `directory` groups projects. |
| `session_message` | `type`, `data`, `time_created` | Message type counts; JSON `data.text` gives user text length, `data.model.providerID/modelID` and `data.tokens.*` identify assistant-model usage. Assistant messages provide daily token activity. |
| `session_part` | `type`, `data` | Text, reasoning, and tool parts. Not read because it can contain private chat and tool output. |

`session_v2` counters are authoritative for overview totals. Model and daily totals from `session_message.data` may be lower, for example when message histories were compacted or omitted. Model usage groups by the recorded provider/model IDs, without a top-12 truncation; missing IDs are grouped as Unattributed rather than guessed. Display names come from the saved provider catalog described below; removed config entries retain their names, but deleted source messages cannot be reconstructed. **Prompt input** means OpenCode's fresh-input counter (newly processed prompt tokens); **cached context** is context read again and is not unique new text; **processed** is prompt input + cached reads; **output** is assistant-generated tokens. **User-written tokens** are *not* a counter: estimate = total stored user message characters ÷ 4. JSON extraction uses SQLite JSON functions. Sessions started, not messages, drive the 365-day heatmap and hourly histogram; both use **UTC**. Hovering a calendar day uses daily message/token aggregates; selecting it requests `/api/day/YYYY-MM-DD` for up to 100 session summaries, without raw message bodies. Peak-hour bars are labelled every three hours; insights summarize the busiest weekday, sessions in the last 30 days and longest active-day streak. Project ranking uses sessions created in the last 30 UTC days, with lifetime sessions as secondary sort. Top sessions rank input + output + cache reads. Current work is inferred from recently *started* sessions, not actual live activity. The calendar panel also renders a lightweight trailing-31-day recap (word estimate from input tokens, output tokens converted to 300-page books, sessions, active days, busiest day, messages and cached reads) from the same daily series — no extra database reads.

Before extraction the app checks for expected tables and session columns. If the schema changes, the API returns a visible error rather than guessing. A query reads the live database on each refresh; large histories can cost time. No stats snapshot is written to disk. Daily activity rows aggregate assistant **input**, **output** and **cache-read** tokens per UTC day. The Momentum chart plots the last 90 days of these rows as an unstacked log10 overlay (cache typically dwarfs input+output); when the source holds fewer days of history, the window starts at the earliest available day instead of leaving empty floor space, and the axis labels follow the actual window. To keep auto-refresh cheap, `GET /api/stats/fingerprint` hashes the main database file **and its `-wal` file** with a size+mtime short-circuit cache, then combines that hash with the saved model catalog hash so config model edits also refresh the page. Every successful call also returns `checked_at` (UTC epoch milliseconds); the browser counts up the time since that last read and colours the header's health bubble — lime while fresh, yellow after a missed poll cycle, red when the server stops answering. The endpoint reveals the hash value only — never database content — and requires the same bearer token as every private API.

## Security boundary

At setup the client receives server-generated username/password salts and a one-time nonce. It hashes `salt || username` with SHA-256 and derives a 32-byte password verifier using PBKDF2-HMAC-SHA256 (310,000 iterations). It generates a fresh P-256 ECDSA keypair, signs `nonce:usernameHash:publicKey`, and HMACs the same string with the verifier. Setup sends the verifier **only on the local loopback connection**; later logins send only a one-use proof and ephemeral public key/signature. Server nonces expire after 90 seconds and are consumed, even for failed attempts. There is a per-IP 12-challenge/minute rate limit. The server stores only username digest, salts and verifier. Successful login issues a cryptographically random, per-tab bearer token, with 30-minute idle expiry; logout revokes it.

**Per-session transport encryption.** Every login (and initial setup) performs a fresh ephemeral ECDH P-256 exchange: the browser generates a new encryption keypair, commits its public point into the signed login message (`nonce:usernameHash:publicKey:encKey`, so substituting the point breaks both the HMAC proof and the signature), and the server answers with its own fresh public point. Both sides derive a 32-byte session key with HKDF-SHA256 (salt `opencode-stats-salt-v1`, info `opencode-stats-session-v1:<token>`, input key material = the ECDH shared secret); the token binding means one session's key can never be reused by another. After the handshake every API message is sealed in an AES-256-GCM envelope `{"enc":1,"iv":…,"ct":…}` with a per-message nonce and `token:method:path` as additional authenticated data. Non-handshake request bodies **must** be envelopes (plaintext is refused before parsing, fail closed) and authenticated JSON responses are encrypted on the way out. The handshake endpoints (`/api/status`, `/api/challenge`, `/api/login`, `/api/setup`, `/api/trust/login`) and unauthenticated 401s stay plaintext because no session key exists yet. Session keys live in server memory and in the browser tab's heap and sessionStorage, and (unlike earlier versions) are additionally stored **encrypted at rest** so a restart does not sign open tabs out — see “Session persistence” below. Every login regenerates them, so one leaked session cannot decrypt another. The browser derives the key with `deriveBits` + manual HKDF rather than WebCrypto's ECDH `deriveKey`, which is broken in some builds; the output is byte-identical to the server's.

**Session persistence.** Each active session's derived key is stored in `data/stats.sqlite3` (`sessions` table), encrypted with AES-256-GCM under a key derived from `data/secret.key` and the account verifier (domain-separated from the config key) and bound to an HMAC of the bearer token, which is never stored verbatim. At startup only unexpired rows are restored; expiry is wall-clock, so idle expiry keeps applying across restarts, and a renewed expiry is persisted at most once per minute per session. Logout deletes the row; owner recovery/reset deletes the account and every session row, after which no old token authenticates (fail closed). The browser stores the token plus the raw session key in the tab's **sessionStorage**: it survives reloads and server restarts, never crosses tabs, is never sent to the server, and is cleared on tab close, sign-out and session expiry. An unauthenticated session check returns 401 with `code:"session_expired"`; the client then clears the stored session, returns to the sign-in page and shows a “logged out for inactivity” notice. **Tradeoff:** an attacker who can read both `data/stats.sqlite3` and `data/secret.key` — or run script in the tab (XSS reading sessionStorage) — can revive or impersonate an unexpired session. That is the accepted cost of surviving restarts without re-login; `secret.key` secrecy and file permissions remain the root of trust.

**Trusted devices.** The login form offers an opt-in **Trust this device** checkbox. When ticked, the server additionally issues a distinct 32-byte random auto-login credential valid for at most 72 hours (absolute wall-clock expiry, `TRUST_TTL`). Only an HMAC-SHA256 digest of it — keyed with `data/secret.key`, domain `trusted-device:` — and its expiry are stored in the `trusted_devices` table; the credential itself is never stored server-side, so a database leak alone reveals nothing usable. The browser keeps the credential in **IndexedDB** (never localStorage or sessionStorage, never sent to third parties). A page load that holds a credential but no active session POSTs it to `/api/trust/login` with a fresh ephemeral ECDH public key; the server checks the digest row's absolute expiry and issues a completely fresh 30-minute session through the normal handshake, so trusted sign-in never reuses or extends a previous session key. Anything missing, malformed, expired or revoked fails closed with 401 `code:"trusted_expired"`; the client deletes the stored credential only on that explicit rejection, never on transient network errors. Revocation is immediate: **Log Out** carries the credential in its encrypted payload and deletes the row, owner password changes and recovery/owner resets delete every row, and expired rows are cleaned at the next trusted login. Inactivity expiry does **not** revoke the trusted device — only explicit logout, password change or reset does. **Tradeoff:** anyone who can use the trusted browser profile can obtain an authenticated session without a password for up to 72 hours; that window is bounded by the absolute expiry and the immediate revocation paths above, and `secret.key` secrecy remains the root of trust.

**Encryption limits:** this is application-layer encryption *over* the HTTP connection, not TLS. The server has no identity key the browser can verify, so an active man-in-the-middle present at the exact moment of the exchange can impersonate the server and establish its own session. The design therefore protects against **passive** eavesdroppers, proxies and traffic loggers, and provides per-session confidentiality with key regeneration — it is **not** a replacement for TLS and does not stop active MITM. HTTPS provides server authentication only when the client trusts the intended CA and verifies the certificate hostname; never bypass certificate warnings on untrusted networks. This encrypts API traffic in transit only; the source `opencode.db` and the app's SQLite payload are covered by the separate at-rest mechanisms described below.

**Limits:** This is challenge-response, **not PAKE**. A stolen stored verifier is sufficient to authenticate and should be considered a credential. On initial setup the verifier crosses the loopback channel. A compromised host, malicious browser extension, in-process script, or unprotected remote HTTP link can defeat the protections. The user-selected password is not recoverable from the database but can be guessed offline from the stored verifier. Use a long unique password, keep the host protected, and use real HTTPS before any remote access. The ephemeral signature binds the proof to a new key but does not substitute for TLS or protect against active MITM. The username digest does not hide low-entropy names from offline guessing.

The app's configuration object is encrypted using AES-256-GCM with a new random nonce each save. The encryption key is HMAC-SHA256 of `data/secret.key` and the stored verifier (domain separated). This encrypts **app configuration in `data/stats.sqlite3`**, not source `opencode.db`, app code, or the salts/verifier. The encrypted configuration includes endpoint history, managed llama-server definitions, the Windows auto-start preference, and global model-manager settings. Owner password changes verify the current password with a one-use challenge, then atomically re-encrypt the configuration and active session keys under the new verifier; raw passwords never reach the server. The separate key file must be backed up securely, with OS permissions restricted. File-level disk encryption is recommended for the original OpenCode database and backups. In memory the service can read the key/config; host compromise is out of scope. Encrypting settings is not equivalent to encrypted SQLite pages, WAL or backups—ciphertext only is stored in the app's SQLite payload.

The app reads `~/.config/opencode/opencode.json` on authenticated settings/stats/server reads. It accepts `providers`/`settings.baseURL` and `provider`/`options.baseURL`, saving only provider IDs/names, model IDs/names and validated private/local server roots in its encrypted settings. API keys, arbitrary provider settings and external endpoints are never saved; malformed or missing config leaves the last saved catalog intact. New model names are merged, not pruned, so removed model definitions remain identifiable while the source message database still holds usage. Eligible roots or `/v1` URLs become monitored endpoints (up to 64 configured servers, including managed definitions); `/health` is the only monitored path. Removing an imported endpoint manually while it remains in the config causes it to reappear on the next read.

### Local owner recovery

Stop the web service first: a concurrent configuration update could race the reset. `python scripts/reset_owner.py` checks that port 8787 is closed (override `--port` if needed), decrypts the current configuration using the existing stored verifier and local `secret.key`, and **atomically** replaces the old account/config rows with a recovery row. The preserved configuration is encrypted under the local secret with a separate recovery AAD. A 256-bit random one-use recovery code is placed in `data/recovery-code.txt` (local-only, git-ignored); only its SHA-256 digest is stored in SQLite. The setup API remains local-only and requires that code; when a new browser-derived verifier is enrolled, the preserved settings/history are re-encrypted under the new key in the same SQLite transaction, the recovery row is deleted, and the code file is removed. The reset also deletes every persisted session row, so all previous tabs fail closed on their next request and must restore access with the new account. The code is a powerful recovery credential while present: protect the local file and delete it after completion if the process fails to do so. Losing both code and matching `secret.key` prevents this recovery path.

### Monitoring history

The server probes configured local/private endpoints at launch and every five minutes while the server process runs. Manual **Ping all servers** triggers an immediate check. Each sample records a timestamp, elapsed milliseconds and either a 2xx healthy result, a non-2xx unhealthy response, or no response. Up to 320 samples per endpoint are retained for the rolling last 24 hours; settings changes keep history only for still-configured URLs. Samples live *inside the encrypted configuration payload* and are committed atomically to the app's SQLite database. The API exposes per-server history only to an authenticated tab. The chart's Y axis is response time in milliseconds; yellow marks an unhealthy HTTP response, red marks no response. The heartbeat animation is visual feedback for a browser-initiated ping (or a changed sample on refresh), not a real-time push from the server. Downtime while the service is stopped has no synthetic samples.

The site requires a bearer token for every private API. No cookie implies no ambient-auth CSRF; write requests also reject mismatched `Origin`, and responses have a restrictive same-origin CSP. No prompts or session body text leave the source database; user text is counted by length only. Configured probe URLs reject credentials, arbitrary paths, public IPs and redirects and cap timeouts to 2.5 seconds. Only literal local/private IPs or `localhost` are accepted; `localhost` resolution depends on host configuration. Monitoring a private server is still a network request from the web service—configure only trusted endpoints.
Health probes ignore ambient `HTTP_PROXY`/`HTTPS_PROXY` settings so private URLs cannot accidentally be sent through a configured proxy.

### Managed llama-server processes

The LLM Servers page also manages llama.cpp `llama-server` child processes.
Every managed definition also adds a monitored `127.0.0.1:<port>` endpoint,
labelled with its model filename/ID and provider **This machine**. Editing its
port updates the tracked endpoint; deleting it removes that entry. Monitoring
history for other endpoints is unaffected. The card's **View Uptime & Response
(ms)** action selects the corresponding endpoint in the monitoring tab.
Definitions (display name, executable, model source, host, argument map,
environment variables, enabled state and desired-running state) are stored in the same encrypted application
configuration as the rest of the settings; process handles and the newest 1,000
console lines are memory-only. Older log lines are retained in bounded
zlib-compressed chunks with a short uncompressed tail for recent output; logs
are never written to disk. Authenticated CRUD and lifecycle endpoints are
handled by `llama_server_controller.py`. It builds an argv list and never uses a
shell. Model sources may be local GGUF files or Hugging Face repository IDs;
bad paths, invalid arguments and launch/runtime failures are shown with captured
console output. The watchdog reconciles desired state every five seconds and
retries failed launches after a 30-second backoff. Disabling or deleting a
definition stops its child process but never removes a model file or download.
**Dashboard restart boundary:** `llama_server_supervisor.py` runs as a detached,
loopback-only process and owns llama child handles, stdout readers, bounded
console buffers and metrics polling. The web process talks to it through
mutually authenticated TLS 1.2+ RPC: both peers validate the same per-install
self-signed identity, whose P-256 private key is derived from `data/secret.key`
and the canonical data path. An HMAC bearer proof remains as application-layer
authentication. The public certificate is local to `data/`; the private key is
re-derived in memory and only materialized briefly for OpenSSL to load it. Its
port is stable per data directory and binds only to loopback. Dashboard restart
and the staged updater restart the web
process only, so the supervisor and its child processes remain alive; the new
web process authenticates to the same supervisor and reconciles encrypted
desired state without launching a duplicate. Console output and current metrics
remain available because their readers and process handles never leave the
supervisor. The supervisor itself is intentionally not stopped on dashboard
shutdown/update. If the supervisor or host is independently terminated, this
implementation does not adopt arbitrary orphaned child PIDs; do not treat that
separate failure as covered by dashboard-restart continuity. Throughput values
remain live in-memory gauges, not durable historical measurements. The
web client reads a structured error from supervisor HTTP 400 replies, so an
older detached supervisor without batch snapshots falls back to individual
snapshot RPCs instead of repeatedly failing on the live-output route. The
managed-server card's **Open Console** action opens a read-only, responsive
same-origin window. It polls the authenticated, encrypted logs endpoint every
two seconds, displays up to the newest 1,000 lines, and offers font-size and
word-wrap controls. Closing the window stops polling; it cannot send process
commands.
The separately displayed supervisor component version is stored in
`SUPERVISOR_VERSION` in the release package and advances once per published
application release (`1.9` rolls to `2.0`).

The managed-server editor can inspect the explicitly selected local executable
with bounded, shell-free `--version` and `--help` calls. It builds a per-binary
option catalog from the help output rather than assuming a fixed llama.cpp
release. Option values remain in the encrypted application configuration;
array values support multi-token options and nested arrays support repeated
flags. High-impact tool/network options are marked for review. This inspection
executes the selected binary as the local owner, so only select an executable
you trust. The CLI help text is a human-facing format and can change between
builds; discovery errors leave custom argument entry available.
The global manager allows a 1–32 max-awake-model limit. In **Native sleep**
mode every enabled, desired server process is launched normally with
`--sleep-idle-seconds`; llama.cpp first loads the model, then releases model and
context memory after that server's idle delay and wakes on a new inference
request. The CLI does not launch directly into sleep. `--lazy-mode` is a
separate tensor-loading option and does not control server sleep. Every enabled
child remains launched. When more awake models than the target are observed,
the controller restarts the lowest-priority process with a five-second native
sleep delay so it can return to standby. If all over-target models have
in-flight requests, or activity cannot be verified, it defers the restart
rather than interrupting inference. Clients call each server's direct endpoint,
so requests can overlap until activity is observed; this is not a global request
lock. **Dashboard switch** retains the ready-process cap and only stops an older
process after activity is confirmed idle. The controller reads `is_sleeping`
from `/props`; sleeping children remain available to wake on demand. A
requested standby transition is cleared when sleep is confirmed; if the
supervisor cannot confirm it before its bounded transition window, the UI
reports that explicitly and does not keep displaying “Going to sleep” or
repeatedly restart the child. Changing the global idle delay affects newly
started children and does not silently restart a running model; use **Restart**
to apply the new sleep configuration.
The controller polls the managed child's fixed loopback `/props` endpoint.
Because `/slots` can count as model activity and reset llama.cpp's native idle
timer, it is polled in native mode only while awake models exceed the target;
the standby-transition child is not polled. Dashboard switch continues polling
`/slots` to verify idle requests. The supervisor reads task-start/release events
from child output for processing state, but does not parse throughput rates.
When at least one model is enabled and desired-running, the browser requests
`/api/llm-servers/live-output` once per second. That one response contains each
running model's latest 20 log lines and compact activity/sleep state; the client
extracts prompt and generation rates and retains the latest parsed values across
polls with no new timing line. A `task ... | stop processing:` release clears
both displayed rates and hides the speed panel until a new request starts. The
site sends no live-output request when no
model is enabled and desired-running. The separate console window continues to
request its own output once per second. `/metrics` is polled only when **Collect
speed stats** is enabled, for request-activity fallback rather than throughput.
Requests use no proxies or redirects and have short timeouts. Only latest
numeric rates, task activity, and confirmed sleep state are retained in memory;
prompts and metrics history are not retained. The `--metrics` flag and
`/metrics` endpoint are documented in
[llama.cpp's server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md).
The **Kill all llama-server.exe** action requires an explicit modal acknowledgement.
It persists every managed definition as disabled/not-desired, synchronizes that
state with the supervisor, then invokes Windows `taskkill.exe` by fixed image
name without a shell to stop managed and unmanaged matches. Definitions remain
disabled across dashboard/supervisor restarts; an owner must explicitly enable
a managed definition to re-arm it. If supervisor acknowledgement or the
system-wide kill fails, the endpoint reports failure and leaves managed
definitions disabled rather than risking an autorestart loop. After a successful
kill, the detached supervisor is shut down so a later explicit start lazily
loads the current scheduler code rather than reusing a stale process that
survived a dashboard update.
Hugging Face IDs use `-hf`; dedicated UI controls map to the corresponding
short/long CLI flags, and remaining arguments retain the free-form editor.
The authenticated server list suggests an executable from saved definitions,
PATH or a fixed set of nearby/home install folders without recursive scanning.
The budget slider retains an exact numeric input so editing an existing
non-step-aligned budget does not change it unexpectedly.
The authenticated folder/model endpoints enumerate only server-local paths
requested by the owner. Model discovery scans filenames and sizes (not GGUF
contents), with bounded depth/entries/results, ignores cache blobs and
incomplete multi-file GGUFs, skips symlinked directories and external file
symlinks, and offers first-of-N splits and nearby mmproj files separately.
The browser folder chooser is a server-side directory browser, not a file
upload; the saved folder preference and each server's source, projector and
download consent are encrypted with other application settings. Local models
use `--model` (plus `--mmproj` if selected) and never invoke Hugging Face.
`-hf` requires explicit persisted download consent; existing definitions
without it fail closed until edited. On an authorized launch only, the selected
directory is created if missing and set as `LLAMA_CACHE` for that child process
so llama.cpp downloads there rather than its user-profile default. An existing
nearby `AI_MODELS` is suggested first; otherwise the installation's `AI_MODELS`
is used. The latter is git-ignored, excluded from release archives and protected
against in-app update writes. This does not migrate or delete previous caches.
Only create servers you trust: their executable and model run with the same OS
permissions as the dashboard process, and choosing a non-loopback host can
expose inference to the network.

`scripts/import_llama_ps1.py` is an optional static converter for existing
PowerShell launch commands. It reads simple assignments and llama-server
arguments and simple `$env:` assignments but never executes PowerShell. Its JSON output is local-only and can
be imported from the LLM Servers page. Imported definitions start disabled so
multiple memory-heavy models are not launched at once; review executable/model
paths and arguments before enabling them.

### Remote agents: server boundary

The opt-in listener (`agent_listener.py`, `run.py`) binds a distinct high-numbered
HTTPS port selected with `OPENCODE_STATS_AGENT_PORT` and optionally
`OPENCODE_STATS_AGENT_HOST`. It is disabled by default and defaults to loopback
when only a port is provided. The separate Flask app in `agent_control.py` has
only `/agent/v1/challenge` and `/agent/v1/check-in`; no dashboard/static/API routes
are exposed on that listener. Both listeners share the selected TLS credentials;
generated leaf certificates cover both configured addresses without rotating
the CA. A shared shutdown event stops the sibling listener if either terminates.
No reverse proxy headers are trusted.

The outbound client, local filesystem/executable policy, process runtime and
agent releases live exclusively in
[OpenCode-Stats-agent](https://github.com/WarBringerLT/OpenCode-Stats-agent).
Stats keeps the independent server verifier in `agent_protocol.py`, not a runtime
import from that repository. See [the wire boundary](agent-protocol.md) for
compatibility requirements. Agent private identity/supervisor keys never leave
the agent machine.

The server issues a 60-second, single-use challenge bound to the public-key
fingerprint and observed source IP. A domain-separated signed check-in binds the
nonce, identity, protocol version, display metadata and optional invitation.
Challenges are consumed even on invalid proofs. Bounded per-IP/global request
rates, challenge storage, pending requests, registry records and live invitations
limit unauthenticated resource use. This is enrollment authentication, not a new
encryption scheme or a replacement for TLS.

The owner creates a ten-minute, single-use invitation through the existing
authenticated/encrypted dashboard API. Its displayed `os1` token contains the
random invitation and SHA-256 fingerprint of the dashboard's public CA. The
agent's first unauthenticated HTTPS GET retrieves only that public CA; it
compares the fingerprint from the owner-delivered token before sending any
secret or check-in data. Normal traffic uses verified TLS chain and hostname
validation with the pinned CA stored in agent-local connection settings.
CA mismatch or rotation fails closed; no trust-on-first-use or silent key
replacement. The token is a bearer secret visible in process arguments when
passed by CLI; keep shell histories/container definitions private. Only its
invitation digest and expiry enter the encrypted application configuration.
Valid enrollment creates a pending record, never authorization to receive work.
The owner approves, denies or blocks the pending identity, optionally comparing
its full fingerprint with the agent's logs. Approval requires a matching
fingerprint in the API request and an unexpired pending request. Denial/expiry requires a
fresh invitation; blocked/revoked identities cannot re-enroll. IP addresses are
display metadata, not authority. A stolen token can request approval, so the
owner must confirm the pending machine before approving; the API cannot prove
physical-machine identity without independent fingerprint comparison.

`agent_control` records live in the existing encrypted configuration and share
its lock/read-modify-write transaction, preserving monitor history and other
settings. Agent public keys and membership state survive restart; pending
nonces/rate limits and presence do not. An approved signed check-in establishes
presence for 45 seconds. Pending clients check in every 15 seconds; approved
clients poll every five seconds.
Heartbeat metadata is transient, not a disk-write every poll. Remote metadata is
untrusted and rendered with safe text nodes. Invitations are never saved in
browser storage and are hidden on navigation, expiry or session end.

The normal LLM editor enables approved, online agents advertising `operations_v1`;
`remote_execution: true` reflects this dashboard capability, not per-agent
authorization. Saved offline targets remain visible but cannot be saved or acted
on until eligible. Legacy definitions normalize to `execution_target: local`;
local execution and command construction reject non-local targets without fallback.

`llm_targets.py` additionally partitions all local supervisor entry points,
including watchdog reconciliation, start-neighbor lists, manager changes,
metrics, logs and executable suggestions. Only an absent legacy target or the
exact string `local` is local; explicit null/unknown targets are not. A saved
non-local definition gets an unavailable snapshot, never an inferred local PID,
console or metrics. Its local mutation routes still fail before effects for
non-local targets; a saved remote definition's desired state routes through the
operation queue instead (next section). Windows image-name kill disables/counts local definitions only and
preserves remote desired state. Automatic loopback monitoring includes only local
managed definitions and removes stale remote managed entries. Remote cards do not
offer a misleading local monitoring shortcut or edit-to-local conversion.

The wire format includes optional
signed `capabilities` and `results` fields. A client advertises `operations_v1`
only after a local `policy.json` validates. Pending/unapproved agents never
receive operations. Approved, online, capable agents can receive one operation
per check-in and return one signed result. Approved clients now poll every five
seconds (pending clients remain at fifteen). The dedicated transport permits up
to 256 KiB; the dashboard request/body limit remains 16 KiB.

`agent_operations.py` is a bounded, in-memory queue, isolated by agent identity.
Only fixed discovery/model-management verbs are accepted; there is no shell,
host power action or arbitrary HTTP proxy. Every operation has a random ID,
deadline and explicit queued/dispatched/terminal state. Retried delivery retains
the same ID. Dispatched timeouts become unknown, not successful or silently
retried. Dashboard restart drops outstanding work and memory-only results.
Results from another agent cannot mutate an operation, and terminal results
cannot be overwritten. Queue/result sizes and outstanding per-agent work are
bounded.

Agent-local policy is enforced by the companion runtime, not expanded by a
dashboard request. This is not a sandbox: approved binaries run with the agent
OS account's permissions. Resource inspection is exposed in Agents, and
authenticated `/api/agents/<id>/operations` endpoints support bounded resource
discovery, executable inspection and sampled console output by selected host.
The editor suppresses stale cross-host responses. Connection loss,
revocation or client shutdown does not guarantee that running models stop.
Server output may contain sensitive text; bounded results stay in main-server
memory and are available only to the authenticated owner.

The folder picker binds each listing to the editor generation, request sequence
and execution target. A successful listing supplies the selectable path; the
editable path field alone is never selection authority. Pending/failed requests
invalidate the previous location and disable selection. Up is row zero: at an
agent-approved root it returns to the virtual approved-root list, and at that
virtual list (or a local filesystem root) it is disabled. Root shortcuts are
outside the folder rows. Folder filtering is bounded to the returned listing,
names/paths are text-only, and host changes close the picker and clear old model,
projector and environment data. A newly selected folder clears model/projector
choices belonging to the previous folder.

Linux-agent executable UI uses existing `describe` results, not a new runtime
operation. One approved executable is automatic; several require a selection
from the reported list. Saved executables no longer reported as approved remain
unavailable rather than silently changing. Discovery and form readiness are
target/generation bound, with no local fallback. This is ordinary child-process
management under the agent account, independent of whether that account runs
inside an operator-created container. It neither manages Docker nor requests
elevated privileges. Existing agent-local policy is still the execution authority.

Agents exposes on-demand model snapshots and fixed owned-model lifecycle
controls through that same operation API. It does not introduce a command proxy
or bypass local policy. Each action submits once, requires confirmation, clears
the old snapshot and reports terminal failure/uncertainty without automatic
retry. A subsequent explicit snapshot is required before more model controls are
shown. Snapshot timestamps remain visible offline and their controls are disabled.
Navigation/session generations suppress late operation-result rendering; leaving
the view does not cancel already accepted work. Sign-out clears resource/model
caches, operation messages and busy state. The async UI regression suite is
`node tests/test_agent_ui.js`.

Stats does not build, export or bundle the agent. The dashboard links to the
companion's public GitHub Releases page using a normal external navigation
(`noopener noreferrer`), without bearer/session keys or credential query strings.
The former `/agent-client.zip` preview route is removed. Versions, CI, artifacts
and runtime tests are owned by the companion repository; its protected master
requires Windows and Ubuntu checks and releases its own tested merged SHA.
Stats tests use synthetic wire peers and a shared serialization fixture, never
cross-checkout imports. Existing root-level local controller/supervisor modules
remain here because Stats still owns locally hosted LLMs.

### Remote agents: host-aware definitions and routing

Saved LLM definitions carry an explicit `execution_target`. An absent legacy
target or the exact string `local` is local; a 64-character lowercase-hex value
is an approved agent identity. An IP address is display metadata, never the
authority. `agent_definitions.py` validates a remote body by string shape alone:
a POSIX `/...` or Windows drive-letter absolute path, no UNC, `~`, relative,
null-byte or control characters, a 2048-character bound, and `.gguf` required for
model/projector files. It never resolves, stats or normalizes a remote path with
the dashboard's filesystem semantics; the agent re-validates authoritatively on
its own OS and refuses nonconforming definitions with a failed result. The port
lives only in `args["port"]` and a top-level `port` is ignored, matching the
local validator.

State is scoped per host. The same port on two different hosts is not a conflict,
but a duplicate enabled port within one host is refused (400), and definition IDs
are preserved when valid. A desired-state change for a remote target is delivered
as the FULL per-host set — every saved definition with that `execution_target`,
never a single edited model — through the existing operation queue. No reconcile
verb deletes a remote model file, and an oversized host set fails cleanly (400)
instead of splitting. Moving a saved definition between execution hosts is not
enabled yet (409); a local definition may move to an agent, and same-host edits
proceed.

Routing is persist-before-effect and fail-closed. A change is validated, saved to
the encrypted config (bumping that agent's generation and marking the definitions
pending) and only then queued; a queue refusal records the delivery as failed
rather than leaving it pending. Queued or dispatched is never proof of applied
state: `agent_sync.py` records pending/applied/failed/unknown, gated by the
agent's current generation so a stale result cannot overwrite a newer edit. An
offline, revoked, blocked, unknown or incompatible target fails closed (409) with
no save and no queue — never a local fallback and never a silent host move.
Restart never replays: pending work becomes unknown, and a dispatched delivery
whose window elapses also surfaces as unknown. Connection loss or revocation does
not stop models already running on the agent.

The normal editor uses agent-local path discovery and string-shape validation
for remote definitions, without interpreting remote paths on the dashboard OS.
Remote edits and desired start/stop/enable/disable changes use persisted
definition updates and full-host reconcile; restart submits an operation and
delete uses the definition route. Cards show delivery and connection state, not
inferred remote process state. The popup console samples bounded agent snapshots
(ten log lines per server); output is memory-only and never persisted.

## Troubleshooting and extension

- If the dashboard shows “could not read database,” visit Configuration, check the absolute path and source database permissions. The app accepts `.db`, `.sqlite`, `.sqlite3`.
- If app settings cannot decrypt, restore **both** `data/stats.sqlite3` and its matching `data/secret.key`. There is deliberately no silent key regeneration when a malformed key exists.
- For new OpenCode schema versions: inspect a **synthetic or securely local** database first; update `analytics.py` adapters and tests, then review confidentiality effects.
- To add more data: aggregate in SQL or Python and return only necessary summaries; never expose raw `data` blobs or filenames outside intended project labels.

## Version checks and releases

The checked-in `VERSION` (`1.2.0`) is the release-sequence baseline. Published
release tags are authoritative after the first release; `scripts/next_version.py`
increments the current version as a three-digit base-10 odometer (`1.2.9` →
`1.3.0`, `1.9.9` → `2.0.0`). `scripts/release.py` writes the generated version
into the ZIP’s root `VERSION`. Authenticated `GET /api/updates`
queries the public GitHub Releases API for `WarBringerLT/OpenCode-Stats`; it
returns release notes, the commit subjects from the GitHub compare API (between
the latest and previous non-draft, non-prerelease release), and the exact named
ZIP asset URL. No GitHub token or user data is sent. Release checks fail
non-blockingly when GitHub is unavailable. Authenticated `GET /api/changelog`
serves the sidebar changelog page: it proxies paginated public releases
(`per_page` clamped to 1–20, five per page by default), filters drafts and
prereleases, caps bodies at 8 000 characters, and reports `has_more` from the
raw batch size. The browser never calls GitHub itself — the site CSP keeps
`connect-src 'self'` — and the client renders each body with the same
release-notes parser the update dialog uses, loading further pages lazily as
the scroll sentinel enters the viewport. Likewise, authenticated
`GET /api/agents/docker-compose` proxies the agent repository's public
`compose.yaml` raw file (size-capped, 503 on failure) so the Portainer/Docker
setup tab shows the current upstream stack definition verbatim as text.

Settings persist the automatic update frequency (`never`, `12h`, or `24h`) and
optional aggressive three-minute browser schedule in the encrypted config.
`Never` disables automatic checks even when aggressive is selected. `Check Now`
bypasses the browser schedule, but **all** update lookups (including manual
ones) share a server-side 180-second minimum. The public release metadata and
last-check time live in an atomically replaced `data/release-check.json` file;
cached availability is recalculated against the currently installed version
after a restart/update. Failed lookups are also throttled, and the update
notice is read afresh on each response. The changelog feed remains a separate
user-triggered request. On Windows, the
checked-by-default auto-start preference installs a per-user Task Scheduler
logon trigger repeated every five minutes. Its helper probes the app's local
`/api/status` endpoint and starts `run.py` if this installation is absent.
Unchecking and saving removes the task; tests mock Task Scheduler and do not
create or remove a real task. The merged-PR workflow
runs the test and compile checks, calculates the next version, builds the
archive, and publishes a tagged GitHub release. `Build-Release.bat` is the
manual fallback and requires a clean, up-to-date `master` checkout plus the
authenticated GitHub CLI. Both package paths use `scripts/release.py`: it
packages Git-tracked files, includes only the root README, and filters local
state, databases, keys and build directories.

An authenticated update request downloads only the matching release asset over
HTTPS and starts `scripts/apply_update.py` as a separate process. After allowing
the encrypted response to flush, the current server process exits so the helper
can continue. The helper waits for that exit, rejects unsafe archive paths,
oversized archives and protected local directories, stages the contents,
preserves `data/` and `.tls/`, records a one-time update notice in the configured
data directory, and restarts `run.py`. A failed file copy restores files already
replaced. This is a convenience updater, not a cryptographic signature scheme:
it trusts GitHub’s HTTPS delivery and the public repository’s release
maintainers. Back up local app state before updates and run the service with
normal least-privilege OS permissions.

Authenticated `POST /api/service/restart` and `POST /api/service/shutdown`
(Settings → 06 / Service) relaunch or stop the running service. Like the
updater they let the encrypted response flush, then exit the process; `restart`
additionally spawns `scripts/service_control.py` as a detached helper that
waits for the exit and relaunches `run.py` with the same interpreter and
environment. Sessions are persisted encrypted (see “Session persistence”), so a
restart keeps open tabs signed in; each tab notices the version change in its
next fingerprint poll and hard-reloads into the new build. If the service is
supervised by the OS (a scheduled task with restart-on-failure, for example),
shutdown only stops the current process.

Sources: [OpenCode V2 docs](https://opencode.ai/docs/), [Flask documentation](https://flask.palletsprojects.com/), [Waitress documentation](https://docs.pylonsproject.org/projects/waitress/), [cryptography AES-GCM reference](https://cryptography.io/en/latest/hazmat/primitives/aead/).
