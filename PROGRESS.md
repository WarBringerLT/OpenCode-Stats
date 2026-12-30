# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — Site access certificate-coverage hardening implemented and verified on `fix/site-access-cert-guidance`; PR pending auto-merge and release.

## Goal
- **Objective:** Fix the reported Site access issues (picker not reflecting the live bind, Review button unclickable, untrusted CA) and make a `0.0.0.0` bind serve a leaf certificate covering every current interface IP, with docs that prevent the same confusion.
- **Verify:** Full Python suite, compileall, node checks, `git diff --check`; live server verified on `0.0.0.0:8787` with a reissued SAN-complete certificate and an unlocked Site access UI.
- **Scope:** `tls_manager.py`, `static/js/site.js`, README/architecture docs, tests, PROGRESS.md. Never rewrite custom certificates; keep `.tls/`, keys and `data/` out of git; no CA installed on the owner's main machine (owner tests from other devices).

## Decisions
- The live misconfiguration was the README env-override recipe (`OPENCODE_STATS_HOST/PORT/TLS_CERT/KEY` in the launch shell): overrides lock the UI and skip leaf reissuance -> fixed live by writing `site_access=0.0.0.0:8787` into the encrypted config and restarting without overrides (backup kept in Temp); overrides remain a recovery path, but custom-cert SAN gaps now warn at startup.
- Owner tests from a laptop and an Android phone; the CA is intentionally not installed on the main machine — CA installs are per-device owner actions.
- Custom certificates stay never-rewritten: a startup warning lists uncovered bind/interface addresses instead of failing or reissuing.

## Key files / sources
- `tls_manager.py` — `desired_addresses`, `covered_addresses`, `warn_custom_cert_coverage`; `server_credentials` warns on custom-cert SAN gaps.
- `static/js/site.js` — overridden-state message now names the env overrides and the restart step.
- `README.md`, `docs/architecture.md` — manual-credential trade-offs, startup warning, generated-credential auto-coverage for `0.0.0.0`.
- `tests/test_tls.py` — advisory-warning coverage (uncovered, covered, missing file, never rewrites).

## Done (verified)
- [x] Prior effort closed: CA download onboarding + Site access shipped as PR #45 (`118dc07`), released v1.6.5 — Verified by: release tag containing the merge commit.
- [x] Live server fixed: clean restart without env overrides, saved bind `0.0.0.0:8787`, `server.crt` reissued with SANs for all 8 current addresses, Site access UI unlocked — Verified by: process env inspection, cert SAN parse, `/api/status` over TLS.
- [x] Hardening implemented: custom-cert coverage warning, clearer overridden UI message, docs, tests — Verified by: 102 tests OK, compileall, `node --check`, chart tests, `git diff --check`.

## Failed / blocked (do not repeat)
- An earlier CA install never reached this machine's stores (fingerprint absent from every store) -> never assume a CA install succeeded without verifying the store; treat it as a per-device owner action.

## Next
1. After the PR auto-merges and the release workflow publishes, verify the tag, then confirm the laptop/Android devices trust the CA and connect without warnings.
2. Optional housekeeping with owner approval: delete orphaned remote `feat/ca-download-onboarding` head (`02a1d13`); clean temp diagnostics.
<!-- When complete, set Status to complete and replace these steps with "None — complete." -->