# Product brief

## Product

OpenCode Stats is a locally hosted Flask dashboard for aggregate OpenCode V2
activity. It reads the selected SQLite database in read-only mode and presents
session, project, model, token and activity summaries, plus optional checks for
configured local/private model servers. The public GitHub repository distributes
source and releases; it does not host dashboard data.

## Product and security boundaries

- Metrics are derived from the selected database; never invent or hardcode user
  statistics.
- Prompt bodies, chat text, provider keys and arbitrary provider settings are
  not copied into dashboard configuration or transmitted to GitHub.
- The source database remains OpenCode-owned and read-only. Dashboard settings
  are separately encrypted at rest; this is not source-database encryption.
- Server checks are restricted to configured local/private endpoints. They do
  not follow redirects or use credentials.
- Authentication is per browser tab, fail-closed and protected by restrictive
  same-origin policy. The cryptographic limits and TLS requirements are in
  [the architecture guide](architecture.md#security-boundary).
- Localhost is the default bind. Remote access requires the documented HTTPS
  setup; plain HTTP on a LAN is not considered safe.

## Future scope

Possible future work includes richer time comparisons, additional verified
schema adapters, an optional read-only session explorer, and per-model cost
estimates when reliable price data is available. Alerting or longer-term
monitoring retention would need explicit opt-in, retention controls and a
privacy/threat-model review. These are ideas, not committed roadmap items;
track active work and verified next steps in `PROGRESS.md`.
