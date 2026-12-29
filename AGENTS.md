# OpenCode Stats — project instructions

This is a locally hosted Flask + Waitress dashboard for reading OpenCode V2's SQLite database. The source repository is public; runtime data and credentials remain local.

- Read `PROGRESS.md` and `docs/architecture.md` before substantial work. Keep the template's structure; update only at meaningful milestones.
- Never commit `data/`, OpenCode databases, copied message text, credentials, keys, logs, screenshots of confidential data, or `.env` files. Check `git status` and staged diff before each push.
- Open OpenCode's source database read-only (`mode=ro`); never migrate, vacuum, attach/write, or modify it. Schema is versioned externally: check tables/columns before relying on them, and display a helpful error on incompatible versions.
- App settings live in an encrypted SQLite payload; `data/secret.key` is the local encryption secret and must never be published. Do not present this as encryption of OpenCode's *source* database. Back up the key separately and protect the whole host.
- Health history is part of that encrypted payload; preserve and prune it on config changes. Stop the service before owner recovery, preserve settings in the recovery transaction, and keep `data/recovery-code.txt` secret and git-ignored.
- Keep authentication fail-closed: one-time challenges, browser-tab-only in-memory bearer tokens, login rate limits, no cookies or persisted auth tokens, no third-party scripts/fonts, safe DOM text insertion, restrictive CSP, localhost default. Local storage is limited to non-sensitive appearance and dismissed-UI preferences. Do not weaken this for convenience.
- `/api/*` requires authentication except setup/status/challenge/login. Server probes accept only user-configured local/private IP endpoints; never follow redirects or include credentials.
- Add focused tests for security and extraction changes. Document any privacy/security limitations plainly; don't claim this design is PAKE or safe on plain HTTP across a network.
- Keep UI usable at narrow widths and maintain dark, AMOLED, and light schemes. Never hardcode stats copied from a user's database.
- For every code change, start a fresh feature branch from `master`; never commit feature work directly to `master`. Run the full tests, compile checks and JavaScript checks, commit, push the branch and open a PR. Do not merge it: wait for the user to merge manually.
- The GitHub Actions workflow validates PRs and publishes a release only after the merged change reaches `master` and release checks pass. Versions use the decimal odometer from baseline `1.2.0` (`1.2.9` → `1.3.0`, `1.9.9` → `2.0.0`). Do not create a release for an unmerged PR. If Actions cannot publish, `Build-Release.bat` is the fallback and must run from a clean, up-to-date `master`.

Run: `python -m venv .venv`, install `requirements.txt`, then `python run.py`. Tests: `python -m unittest discover -s tests -v`.
