# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete - Local-first dashboard delivered and published to the private repository.

## Goal
- **Objective:** Local, authenticated OpenCode Stats website with dynamic read-only analytics, encrypted app settings, health probes, theme controls, docs, tests, and a private GitHub repository.
- **Verify:** tests pass; local HTTP setup/login/dashboard/config flow works; source DB stays unchanged; git staged files contain no private data; GitHub remote and pushed commit exist.
- **Scope:** `E:\HomeVault AI\Projects\OpenCode Stats`; Flask/Waitress; OpenCode V2 SQLite; bind loopback by default. No source DB encryption or remote HTTPS deployment.

## Decisions
- Challenge-response + ephemeral tab signing keys and memory-only bearer token; not PAKE and verifier theft remains a risk.
- The app's config SQLite contains AES-GCM ciphertext with a separate local key file. OpenCode's own DB remains plaintext, read-only.
- No external CDNs, credentials in probe URLs, remote public probes, or redirects.

## Key files / sources
- `app.py` - routes, auth, encryption, configuration.
- `analytics.py` - read-only schema-aware OpenCode extraction.
- `docs/architecture.md` - source schema, security boundaries and operations.
- https://opencode.ai/docs/ - OpenCode V2 overview.

## Done (verified)
- [x] Project directory, canonical progress structure and git repository created - Verified by: local `git init`.
- [x] Synthetic extraction, encrypted configuration, login, replay rejection, token isolation and endpoint validation - Verified by: `python -m unittest discover -s tests -v` (4 tests pass).
- [x] Real OpenCode source read-only compatibility - Verified by: 125 sessions, 365 calendar days; source main DB size and modification time unchanged.
- [x] Browser first-run authentication and dashboard render - Verified by: in-app Chromium setup on isolated local smoke instance; live counters and charts rendered with no JS console errors.
- [x] Source-only commit and private GitHub publication - Verified by: commit `1408ed8`, audited staged file list, `gh repo view` returned `private: true` and `master`.

## Failed / blocked (do not repeat)
- None.

## Next
None - complete. The owner creates credentials in the initial setup screen; no credentials were created for the main instance.
