# OpenCode Stats

**A clearer view of the work behind your OpenCode sessions.** A private dashboard
for activity, projects, models and token usage — with optional tools for your own
LLM servers.

![Illustrated OpenCode Stats overview: activity, projects, models and local servers](docs/assets/readme-overview.svg)

OpenCode Stats reads your existing OpenCode V2 database **without changing it**.
Your data stays on the machine running the dashboard; no prompts, message text or
API keys are uploaded. It runs at **https://localhost:8787** by default.

<details>
<summary><strong>Explore this README · quick links</strong></summary>

- [See what it does](#what-youll-find)
- [Get started](#get-started)
- [Agents & Managed LLM Servers](#agents--managed-llm-servers)
- [Use it on another device](#use-it-on-another-device)
- [Help and deeper guides](#help-and-deeper-guides)

</details>

## What you'll find

| Explore | Keep an eye on |
| --- | --- |
| Sessions, projects and a year of activity | Token trends, model usage and estimated written text |
| Daily and hourly patterns | Health and response history for private endpoints you choose |

The dashboard also adapts to phones and offers dark, AMOLED and light themes.
It only shows usage OpenCode has recorded; it does not invent missing history.

## Get started

1. Download the latest **[release ZIP](https://github.com/WarBringerLT/OpenCode-Stats/releases/latest)** and follow the [installation guide](INSTALL.md).
2. Start the app on your computer, open **https://localhost:8787**, and create your owner account there.
3. If your activity is missing, set the OpenCode database path in **Configuration**.

The first launch creates a local HTTPS certificate. The [installation guide](INSTALL.md)
walks through trusting it on this computer; [private HTTPS explained](docs/private-https.md)
covers the why and the precautions. Initial owner setup must happen on the
computer running the dashboard.

## Agents & Managed LLM Servers

**Managed LLM Servers** let the dashboard start and watch local `llama-server`
models. See whether a model is running, inspect its console, choose how idle
models release memory, and view its response history. You don't need this
feature to use the stats dashboard.

**Agents** connect another machine to the dashboard. You invite and approve
each agent; its own local permissions determine which models and executables
it can access. The agent is a [separate download](https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest),
not something bundled into OpenCode Stats. An offline agent is never silently
replaced by a local server.

[How managed servers and agents work →](docs/llm-and-agents.md)

## Use it on another device

The default address is **local to the computer running the app**. To open it on
a phone or another computer, first enable private-network access in
**Configuration → Site access**. On the other device, use the server's
**private-network address**, not `localhost`; the address must match its
certificate. Don't expose the dashboard directly to the public internet.

- [Private HTTPS and device trust](docs/private-https.md)
- [Android 10+ · certificate and home-screen guide](docs/android.md)
- [iPhone & iPad · certificate and home-screen guide](docs/ios.md)

## Help and deeper guides

| Need to… | Go to |
| --- | --- |
| Install, update or back up your dashboard | [Install & everyday use](INSTALL.md) |
| Fix a certificate warning or connect over a private network | [Private HTTPS](docs/private-https.md) |
| Set up local models or a remote agent | [Agents & Managed LLM Servers](docs/llm-and-agents.md) |
| Recover the owner account | [Local recovery](docs/architecture.md#local-owner-recovery) |
| Understand data, security or implementation | [Architecture & data](docs/architecture.md) · [Product brief](docs/brief.md) |

The project is open source; your database, settings and certificates are not
published with it.
