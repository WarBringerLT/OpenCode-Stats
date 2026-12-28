# Product brief

## Original request, summarized

Build an `OpenCode Stats` project under `E:\HomeVault AI\Projects\` as a Python/Waitress website with conventional templates, scripts and static assets. Extract most useful information automatically from the live OpenCode SQLite database; provide an elegant, premium dark dashboard, responsive layouts, collapsible navigation, three themes (dark, light, AMOLED), eight accent choices, token/message counts, 365-day session heatmap, peak usage, active projects, and configurable LLM server checks. Add protected first-run account setup and tab-specific login, encrypted app data, docs, AGENTS/PROGRESS tracking, safe git ignores, and a private GitHub repository.

## Acceptance and boundaries

- No fabricated usage numbers: all metrics come from the selected OpenCode database.
- No prompts, chat contents, or credentials are shown or copied into app storage.
- The source database is read-only and remains OpenCode-owned; the app's own configuration is separately encrypted.
- All monitored endpoints are user-entered and local/private; checks are on demand, not a background scanner.
- A new tab must authenticate again; refreshing the same tab also requires login (intentional fail-closed choice).
- Default loopback-only deployment. The challenge-response scheme prevents replay of a captured login proof but is not a password-authenticated key exchange.

## Roadmap, not yet implemented

- Per-model costs when real price data exists, richer monthly comparisons, additional schema adapters, an optional read-only session explorer, dedicated TLS deployment guidance and a standard PAKE/WebAuthn upgrade.
- Alerting and longer-term health retention would require explicit opt-in, retention settings and threat-model review. Current 24-hour history is local and encrypted in app configuration.
