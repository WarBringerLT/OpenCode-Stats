# OpenCode Stats

**See what you built, where your time went, and which models helped.** OpenCode
Stats is a private dashboard for your existing OpenCode V2 activity. It reads
the live SQLite database in **read-only mode**; it does not upload your prompts,
message text, API keys or usage history.

It is also a control room for the LLMs you run yourself:

- **Manage local models.** The LLM Servers page is a dashboard wrapper around
  llama.cpp's `llama-server`: start and stop models, tune their settings, and
  manage memory when several models share a machine. Bring a trusted
  **custom `llama-server` build**—the editor inspects that executable's help
  output instead of assuming every build has the same options.
- **Use more than one computer.** Run models on the dashboard host and on
  multiple approved **Windows or Ubuntu** machines at the same time. The
  separately released [Open Source Agent Repository](https://github.com/WarBringerLT/OpenCode-Stats-agent)
  supplies the agent for those machines. They can be at home or reached through
  a private VPN; each agent controls access to its own executables and model
  folders. No shared model drive is required.
- **See what is happening.** Check model state and live throughput, open a
  **read-only console** for recent server output, and follow uptime and
  response-time history for your private inference endpoints.
- **Keep control of access.** A dedicated owner login uses one-time challenges
  and per-tab sessions. Authenticated dashboard API traffic is protected with
  per-session AES-256-GCM encryption; app settings are encrypted at rest, and
  approved agents connect using verified HTTPS. These safeguards **do not
  replace trusted HTTPS or a private LAN/VPN**—the dashboard is not intended
  to be exposed directly to the public internet.

![OpenCode Stats Overview in AMOLED with neon-lime accent: real usage cards and activity charts](docs/assets/overview-amoled.png)

*The actual dashboard in AMOLED + neon lime. These screenshots show the
owner's real activity with permission; your figures will be different.*

<details>
<summary><strong>Jump to a section</strong></summary>

- [Install in a few steps](#install-in-a-few-steps)
- [Explore your activity](#explore-your-activity)
- [Agents & Managed LLM Servers](#agents--managed-llm-servers)
- [Use it on another device](#use-it-on-another-device)
- [Privacy, updates & further reading](#privacy-updates--further-reading)

</details>

## Install in a few steps

**To install this, tell your AI agent:**

```text
Have a look at this repository's guide at https://github.com/WarBringerLT/OpenCode-Stats/blob/master/INSTALL.md and follow its instructions to set up OpenCode Stats for me.
```

Want to do it yourself? Download the latest
**[release ZIP](https://github.com/WarBringerLT/OpenCode-Stats/releases/latest)**
and follow [INSTALL.md](INSTALL.md) for the correct commands on your system.
You do not need Node.js, Git or a separate database server to run the app.

The first launch creates a local HTTPS certificate. Trust it on the computer
running the app, then open **https://localhost:8787** and create your owner
account there. If OpenCode keeps its database somewhere other than the default
location, set the path in **Configuration → Data & refresh**. Initial owner
setup is local-only. The [installation guide](INSTALL.md) covers the details;
[private HTTPS](docs/private-https.md) explains the certificate separately.

## Explore your activity

### Overview & calendar

Start with sessions, tokens, leading projects and a daily token trend. The
365-day activity calendar shows when sessions *started*; select a day for its
session preview, message counts and tokens. The short recap beneath it puts
the last 31 days in context. Hour-of-day patterns use UTC, so the busiest
hour might not match your local clock.

![OpenCode Stats activity calendar and project summary with real usage data](docs/assets/activity-amoled.png)

### Projects, sessions & models

**Projects & sessions** groups work by the project directory recorded by
OpenCode and highlights the largest sessions. **Models & tokens** breaks
usage down by recorded model, including prompt input, generated output and
reused cached context. “User-written” text is an estimate based on stored
message length, not a token counter. If OpenCode has removed older message
history, the dashboard cannot reconstruct its model breakdown.

![OpenCode Stats Models and tokens view in AMOLED with neon-lime accent and real usage data](docs/assets/models-amoled.png)

The page updates when the source database changes. It reads aggregate usage,
not full conversation bodies, and its appearance can be switched between dark,
AMOLED and light themes. Choose an accent under **Configuration → Appearance**;
the neon-lime option pairs especially well with AMOLED.

### Private endpoint monitoring

Add your own local or private inference endpoints under **Configuration →
Endpoint Monitoring**. The dashboard checks their health, records response
times and shows a rolling day of history. A server that returns an unhealthy
response is different from one that cannot be reached at all. You can also
ping the configured servers on demand. It will not probe public addresses,
follow redirects or send credentials to monitored endpoints.

## Agents & Managed LLM Servers

These are optional. You can use the stats dashboard without running a single
model from it.

| | Managed LLM Servers | Agents |
| --- | --- | --- |
| Where? | On the dashboard computer | On another approved machine |
| What for? | Start, stop and monitor local `llama-server` models | Manage models within that machine's own approved folders and executables |
| Where to begin? | **LLM Servers** in the sidebar | **Agents** in the sidebar; install the separate companion |

For **local models**, point the server editor at a trusted `llama-server`
executable and an existing GGUF, or explicitly allow a model download. Its card
shows state and recent throughput; **Open Console** shows live output, and
**View Uptime & Response (ms)** opens its endpoint history. If your machine
cannot keep every model loaded at once, choose an awake-model limit and either
native idle sleep or dashboard switching. The limit covers only models managed
here, not unrelated processes.

![OpenCode Stats managed LLM server cards in AMOLED with neon-lime accent](docs/assets/servers-amoled.png)

For **other machines**, enable the separate agent listener, invite an agent,
and approve its identity in the dashboard. The agent is downloaded from the
independent [OpenCode-Stats-agent repository](https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest).
It decides locally which model folders and executables are allowed. The
dashboard won't silently fall back to running an offline agent's model on the
main computer. Remote actions can time out with an *unknown* result, so inspect
the agent's current state before trying an action again.

[Managed servers and agents: setup & limits →](docs/llm-and-agents.md)

## Use it on another device

By default, **https://localhost:8787** works only on the dashboard computer.
To open it from a phone, choose a private network interface under
**Configuration → Site access**. On the phone, use the computer's private
address—not `localhost`, which would mean the phone itself. The address must
match its HTTPS certificate. Do not expose the dashboard directly to the
public internet.

Install the public certificate on each device *after* verifying it against the
host through a separate trusted channel. A browser warning bypass is not the
same thing as trusting the right certificate. Once HTTPS works without a
warning, add the dashboard to your home screen if you like. The server and
private network or VPN must still be reachable when you open it.

| Your device | Guide |
| --- | --- |
| Android 10+ | [Certificate and home-screen steps](docs/android.md) |
| iPhone or iPad | [Certificate and home-screen steps](docs/ios.md) |
| Another computer | [Private HTTPS and network access](docs/private-https.md) |

## Privacy, updates & further reading

The dashboard stores its own settings in `data/` and private HTTPS keys in
`.tls/`; neither belongs in a public repository or release. Back up
`data/stats.sqlite3` **together with** its matching `data/secret.key`. Your
OpenCode source database is read-only to this app, and your dashboard is not
hosted by GitHub.

Sessions stay in the current browser tab across reloads and service restarts,
but expire after inactivity or when the tab closes. **Trust this device** is
an optional, time-limited auto-login for a personal device; **Log Out** revokes
it. For security trade-offs and exact boundaries, read the
[architecture & data guide](docs/architecture.md).

In **Configuration**, you can change the OpenCode database path, refresh
interval, monitoring endpoints, appearance and site access. Windows users can
also opt into a per-user auto-start check. The account menu lets you change
your password; if you need to recover the owner account instead, stop the
service before using the local recovery procedure below.

Use **Configuration → Updates & service → Check Now** to look for published
releases, then **Download & Install Update** if one is available. Back up your
matching app database and secret key first. If you lose access to the owner
account, follow [local recovery](docs/architecture.md#local-owner-recovery);
never share the recovery code.

**More detail:** [Install & everyday use](INSTALL.md) ·
[Private HTTPS](docs/private-https.md) ·
[Agents & Managed LLM Servers](docs/llm-and-agents.md) ·
[Product brief](docs/brief.md)
