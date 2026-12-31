# PROGRESS

## Status
Server fix verified in desktop Chrome. Android installation awaits confirmation.

## Goal
- **Objective:** Let Chrome load the dashboard manifest for installation.
- **Verify:** Compare Chrome installability errors before and after the CSP change.
- **Scope:** Allow same-origin manifests while preserving the restrictive default and no-store policy.

## Decisions
- Keep the existing origin, certificate, manifest and worker. Add `manifest-src 'self'`.

## Key files / sources
- `app.py` (secure_headers), `tests/test_app.py` (mobile metadata test).
- [CSP manifest-src](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/manifest-src)

## Done (verified)
- [x] Confirmed the live page omitted manifest-src under default-src 'none'.
- [x] Compared isolated loopback instances in headless Chrome. The original policy produced `manifest-parsing-or-network-error` and `no-manifest`. The corrected policy loaded OpenCode Stats with zero installability errors.
- [x] All 102 Python tests and compileall passed.

## Failed / blocked (do not repeat)
- Direct HTTP checks bypass page CSP. Worker registration and HTTPS trust alone cannot confirm manifest loading.

## Next
After updating, retry installation in Android Chrome on the original HTTPS address.
