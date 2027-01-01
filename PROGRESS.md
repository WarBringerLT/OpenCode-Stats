# PROGRESS

## Status
active — non-interactive agent onboarding and automatic pinned trust verified; PR pending CI.

## Goal
- **Objective:** Enable CLI-configured agent listener and OTP-pinned automatic agent enrollment without manual CA distribution.
- **Verify:** Synthetic CA/trust route, CLI config and fail-closed tests; full Python/JS suite, compileall and diff audit; owner PR CI controls merge.
- **Scope:** Dashboard listener, owner invitation/UI/docs here; client bootstrap in companion repository. No private key export, unverified enrollment traffic, protocol-v1 check-in change or deployment.

## Decisions
- Keep the existing private CA, TLS chain/hostname verification and Ed25519 agent identity. OTP bundles the one-use invitation and SHA-256 public CA fingerprint; first unauthenticated GET fetches **only public** CA bytes. Client must verify pin before any signed check-in or secret.
- Server CLI `--agent-host`/`--agent-port` overrides optional environment settings. Custom TLS without accessible CA retains explicit legacy CA mode.
- Command-line tokens are bearer secrets visible in process listings; document this tradeoff. Admin approval remains separate from invitation consumption.
- Companion worktree: `C:/Users/WarBringerLT/AppData/Local/Temp/opencode/stats-agent-otp-client`; preserve its original dirty checkout.

## Key files / sources
- `agent_control.py`, `app.py` — invitation token and public-only trust route.
- `run.py`, `agent_listener.py` — dedicated listener CLI.
- `static/js/site.js`, `templates/index.html`, `README.md`, `docs/architecture.md` — owner guidance.
- `tests/test_agents.py` — synthetic trust and listener regression.

## Done (verified)
- [x] New branches from current `origin/master`; original companion checkout untouched.
- [x] Targeted dashboard tests: 45 passed; full suite: 226 passed; compileall, JS suites and diff whitespace checks pass.

## Failed / blocked (do not repeat)
- Real remote-machine enrollment and GPU/service execution remain unverified.

## Next
1. Let owner CI verify and merge the dashboard PR on its tested head; do not manually publish.
