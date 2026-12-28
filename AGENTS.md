# OpenCode Stats — project instructions

This is a private, locally hosted Flask + Waitress dashboard for reading OpenCode V2's SQLite database.

- Read `PROGRESS.md` and `docs/architecture.md` before substantial work. Keep the template's structure; update only at meaningful milestones.
- Never commit `data/`, OpenCode databases, copied message text, credentials, keys, logs, screenshots of confidential data, or `.env` files. Check `git status` and staged diff before each push.
- Open OpenCode's source database read-only (`mode=ro`); never migrate, vacuum, attach/write, or modify it. Schema is versioned externally: check tables/columns before relying on them, and display a helpful error on incompatible versions.
- App settings live in an encrypted SQLite payload; `data/secret.key` is the local encryption secret and must never be published. Do not present this as encryption of OpenCode's *source* database. Back up the key separately and protect the whole host.
- Health history is part of that encrypted payload; preserve and prune it on config changes. Stop the service before owner recovery, preserve settings in the recovery transaction, and keep `data/recovery-code.txt` secret and git-ignored.
- Keep authentication fail-closed: one-time challenges, browser-tab-only in-memory bearer tokens, login rate limits, no cookies/localStorage, no third-party scripts/fonts, safe DOM text insertion, restrictive CSP, localhost default. Do not weaken this for convenience.
- `/api/*` requires authentication except setup/status/challenge/login. Server probes accept only user-configured local/private IP endpoints; never follow redirects or include credentials.
- Add focused tests for security and extraction changes. Document any privacy/security limitations plainly; don't claim this design is PAKE or safe on plain HTTP across a network.
- Keep UI usable at narrow widths and maintain dark, AMOLED, and light schemes. Never hardcode stats copied from a user's database.

Run: `python -m venv .venv`, install `requirements.txt`, then `python run.py`. Tests: `python -m unittest discover -s tests -v`.
