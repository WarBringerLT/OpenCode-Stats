# Agent protocol boundary

The remote agent lives in
[OpenCode-Stats-agent](https://github.com/WarBringerLT/OpenCode-Stats-agent);
its [protocol reference](https://github.com/WarBringerLT/OpenCode-Stats-agent/blob/master/docs/protocol.md)
defines version 1. OpenCode Stats owns `agent_protocol.py`, `agent_control.py`,
`agent_operations.py` and `agent_listener.py`, plus authenticated owner controls.
Do not import the companion checkout, vendor its runtime, or restore agent build
and export scripts to this repository.

## Compatibility

- Agent runtime/release version and wire version are independent.
- Check-ins use verified HTTPS and a single-use key/IP-bound challenge.
- Optional `os1.<invitation>.<CA SHA-256>` enrollment tokens provide pinned
  trust without a manual CA file. A public-only trust GET never carries the
  invitation; regular check-ins still use chain/hostname-verified TLS and
  the unchanged Ed25519 wire protocol.
- Sign sorted, compact, ASCII-escaped JSON excluding `signature`, prefixed by
  `opencode-stats-agent-check-in-v1\n`. Refuse non-finite numbers.
- Public key and nonce encode 32 bytes; Ed25519 signatures encode 64 bytes,
  using canonical unpadded base64url. Identity is SHA-256 hex of the public key.
- Membership approval and `operations_v1` capability are separate gates.
  Unapproved clients receive no operations.
- The dedicated transport caps bodies at 256 KiB; owner API bodies remain 16 KiB.
- Deliver at most one ID/deadline-bound operation per check-in. Validate signed
  results, isolate them by identity, and do not overwrite terminal outcomes.
- Queue timeouts are expired before dispatch, unknown after dispatch. Do not
  silently replay uncertain side effects or claim revocation stops remote models.

Both repositories test this serialization-only fixture (not a full request):

```text
Input: {"protocol": 1, "name": "Fixture"}
Bytes: opencode-stats-agent-check-in-v1\n{"name":"Fixture","protocol":1}
```

Breaking protocol changes need explicit negotiation and coordinated fixtures,
not an implicit minimum client release or local-execution fallback. Tests in
this repository exercise the server with synthetic signed wire messages; client,
local-policy and runtime tests run independently in the companion repository.

## Distribution

The WebUI points directly to the companion release page. No agent ZIP is built
or served by OpenCode Stats. Downloads are an explicit user navigation without
dashboard credentials; there is no automatic remote-code installer/updater here.
Local LLM management still uses this repository's controller and supervisor;
those modules are not removed merely because the agent bootstrapped its own copy.
