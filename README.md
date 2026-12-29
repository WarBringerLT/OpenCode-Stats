# OpenCode Stats

A private, local-first dashboard for OpenCode V2. Live summaries of sessions, projects, models, token usage and activity; optional private-server health checks. Dark, AMOLED and light themes with eight accents.

## Start

From this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python run.py
```

Visit **http://127.0.0.1:8787**. Create the owner username and a unique password of at least 12 characters in the browser. The default source database is `~/.local/share/opencode/opencode.db`; change it under **Configuration** if needed. Start the service again with `python run.py`; settings and owner account persist in `data/`.

To run tests: `.\.venv\Scripts\python -m unittest discover -s tests -v`.

### Private HTTPS on your network

For remote browsers use HTTPS, not the plain HTTP LAN mode. Install the updated requirements, then generate a private CA and server certificate once. Replace the IP if your server's address is different:

```powershell
$python = ".\.venv\Scripts\python"
& $python -m pip install -r requirements.txt
& $python scripts/create_tls.py --ip 192.168.0.102
$env:OPENCODE_STATS_HOST = "0.0.0.0"
$env:OPENCODE_STATS_TLS_CERT = "$PWD\.tls\server.crt"
$env:OPENCODE_STATS_TLS_KEY = "$PWD\.tls\server.key"
& $python run.py
```

Transfer **only `.tls/ca.crt`** to each device through a trusted channel and install it as a trusted CA in the device's settings; verify the certificate fingerprint through a separate trusted channel first. Android versions and Firefox settings differ: Firefox may need its own certificate trust configuration. Browser warning bypass alone may not enable Web Crypto. Then visit **https://192.168.0.102:8787**. The IP in the URL must match the certificate; reserve the address on your router. Initial owner setup remains local-only: use `https://127.0.0.1:8787` on the host after trusting the same CA there, or complete setup on loopback HTTP before starting HTTPS.

The `.tls` directory holds **private keys**, including the CA key. Never share, serve, or commit them. On Windows the generator removes inherited permissions and grants access to the generating account and SYSTEM; existing explicit permissions, administrators, owner rights and a compromised host may also allow access. Verify permissions and back them up securely. Trusting this CA allows it to issue certificates for other sites too; remove its trust on each device if compromised. The server certificate expires after 825 days; this generator does not yet renew it while preserving the CA, so regeneration requires devices to trust a new CA. It refuses to overwrite an existing directory.

The app still defaults to loopback HTTP. Legacy non-loopback HTTP requires `OPENCODE_STATS_EXPOSE_LAN=1` but is unsafe and remote browsers may not offer Web Crypto on it. The dashboard does **not** encrypt or copy OpenCode's source database. Back up both `data/stats.sqlite3` and `data/secret.key` securely; losing the key makes app settings unreadable. A stolen password verifier can impersonate the owner. See [security limitations](docs/architecture.md#security-boundary).

## Explore

- **Overview**: daily token trend with toggleable series and an automatically scaled axis, last 365 days of sessions, busiest hours (UTC), leading projects. Select a point on the trend for its token totals.
- **Activity calendar**: hover for messages and token totals; select a day for its session preview. On narrow screens, tap a day for a tooltip and choose **show more details** to open its preview.
- **Projects & sessions**: directory-grouped activity and largest chats.
- **Models & tokens**: recorded token counters, model grouping and estimated user text volume. Display names are imported from `~/.config/opencode/opencode.json` (`providers` or `provider`) and retained in the encrypted app settings after deletion from the config. Usage still depends on OpenCode's recorded messages; entries without model IDs are unattributed, and missing message history cannot be reconstructed.
- **LLM servers**: imports local/private provider `baseURL` endpoints (root or `/v1`) from that same config, alongside manually configured servers. Public/credential-bearing endpoints are not monitored automatically. A heartbeat accompanies each ping; checks run every five minutes, with manual checks and encrypted 24-hour response-time history.
- **Configuration**: source database path, monitored servers, appearance, and the auto-refresh interval (15–120 seconds). The dashboard watches the database file's content hash and updates the open page automatically when OpenCode writes new data.

Read [the architecture and data guide](docs/architecture.md) and [the product brief](docs/brief.md) before extending the app.

## Forgot the owner password?

Stop the server first. Run `.\.venv\Scripts\python scripts\reset_owner.py` locally, then restart `run.py` and open the login page. Read the one-use code from **`data/recovery-code.txt`** on this computer and enter it in the recovery form alongside a new username and password. The code file is removed when setup succeeds. The old account is revoked; encrypted settings and monitoring history are preserved. **Never commit, paste, or share the recovery code.** See [the recovery notes](docs/architecture.md#local-owner-recovery).
