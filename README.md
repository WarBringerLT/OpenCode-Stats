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

This service binds only to loopback. For use from another device, put it behind a correctly configured HTTPS reverse proxy with access controls; never expose Waitress directly. The dashboard does **not** encrypt or copy OpenCode's source database. After login, all API traffic is sealed in per-session AES-256-GCM envelopes derived from a fresh ECDH key exchange that is regenerated on every login; this protects against passive eavesdroppers and traffic loggers but is **not** a substitute for TLS and does not stop an active man-in-the-middle (see [security limitations](docs/architecture.md#security-boundary)). Back up both `data/stats.sqlite3` and `data/secret.key` securely: losing the key makes app settings unreadable. Do not commit either. A stolen password verifier can impersonate the owner: see [security limitations](docs/architecture.md#security-boundary).

## Explore

- **Overview**: daily token trend, last 365 days of sessions, busiest hours (UTC), leading projects.
- **Activity calendar**: hover for messages and token totals; select a day for its session preview.
- **Projects & sessions**: directory-grouped activity and largest chats.
- **Models & tokens**: recorded token counters, model grouping, estimated user text volume.
- **LLM servers**: compact status view with a heartbeat on each ping, automatic checks every five minutes, manual checks and encrypted 24-hour response-time history.
- **Configuration**: source database path, monitored servers, appearance, and the auto-refresh interval (15–120 seconds). The dashboard watches the database file's content hash and updates the open page automatically when OpenCode writes new data.

Read [the architecture and data guide](docs/architecture.md) and [the product brief](docs/brief.md) before extending the app.

## Forgot the owner password?

Stop the server first. Run `.\.venv\Scripts\python scripts\reset_owner.py` locally, then restart `run.py` and open the login page. Read the one-use code from **`data/recovery-code.txt`** on this computer and enter it in the recovery form alongside a new username and password. The code file is removed when setup succeeds. The old account is revoked; encrypted settings and monitoring history are preserved. **Never commit, paste, or share the recovery code.** See [the recovery notes](docs/architecture.md#local-owner-recovery).
