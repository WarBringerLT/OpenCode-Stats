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

This service binds only to loopback. For use from another device, put it behind a correctly configured HTTPS reverse proxy with access controls; never expose Waitress directly. The dashboard does **not** encrypt or copy OpenCode's source database. Back up both `data/stats.sqlite3` and `data/secret.key` securely: losing the key makes app settings unreadable. Do not commit either. A stolen password verifier can impersonate the owner: see [security limitations](docs/architecture.md#security-boundary).

## Explore

- **Overview**: daily token trend, last 365 days of sessions, busiest hours (UTC), leading projects.
- **Projects & sessions**: directory-grouped activity and largest chats.
- **Models & tokens**: recorded token counters, model grouping, estimated user text volume.
- **LLM servers**: on-demand `GET /health` checks for configured local/private endpoints.
- **Configuration**: source database path, monitored servers, appearance.

Read [the architecture and data guide](docs/architecture.md) and [the product brief](docs/brief.md) before extending the app.
