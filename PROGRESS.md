# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
complete - Dashboard refinements and local owner recovery delivered; owner enrollment pending.

## Goal
- **Objective:** Label hours, add interactive day previews, compact live server monitoring with encrypted 24-hour health history and pulse animation, and locally reset the forgotten owner password without losing settings.
- **Verify:** synthetic tests cover day details, server history, recovery and replay prevention; browser flow renders and interacts; real source remains read-only; local recovery is activated and old credentials invalid; clean private repo push.
- **Scope:** Existing `E:\HomeVault AI\Projects\OpenCode Stats` project; preserve source database and encrypted configuration. No password supplied in chat.

## Decisions
- Challenge-response + ephemeral tab signing keys and memory-only bearer token; not PAKE and verifier theft remains a risk.
- The app's config SQLite contains AES-GCM ciphertext with a separate local key file. OpenCode's own DB remains plaintext, read-only.
- No external CDNs, credentials in probe URLs, remote public probes, or redirects.
- Recovery requires stopping the local server, an admin-only local reset, and a one-use code from a git-ignored local file; re-encrypt preserved settings when the owner chooses new browser credentials.
- Server probe history is stored as bounded encrypted data alongside settings, with periodic probes and manual checks.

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
- [x] Six focused tests cover analytics/day details, encrypted 24-hour history, endpoint policy, challenge replay, and owner rekey - Verified by: `python -m unittest discover -s tests -v`.
- [x] Isolated browser exercise covered calendar day preview, monitored offline endpoint, latency chart, recovery form, one-use re-enrolment and preserved settings - Verified by: in-app browser and console check.
- [x] Main account recovery staged after stopping the old service; new process reports `recovery: true`, `setup: false` and the local one-use file is ignored by Git - Verified by: `GET /api/status` and `git check-ignore`.
- [x] Source-only update pushed to private GitHub repository - Verified by: commit `3c85cff` pushed to `master`; no `data/` or credentials staged.

## Failed / blocked (do not repeat)
- None.

## Next
None - agent work complete. Owner action: read `data/recovery-code.txt` locally and enter a new username/password plus the code in the open recovery screen. The code file is deleted on success.
