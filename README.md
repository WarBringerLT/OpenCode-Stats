# OpenCode Stats

**A private, local-first dashboard for understanding your OpenCode V2 activity.**
OpenCode Stats reads the live OpenCode SQLite database in read-only mode and turns
its aggregate session, project, model, token and activity data into a polished
personal dashboard. Optional health checks cover only the local/private inference
servers you configure.

The application is self-hosted: your database and dashboard settings stay on your
machine. It does not upload prompts, message text, API keys or usage data. The
project is public so that release metadata and signed-in update checks can work
without a GitHub token; your dashboard and its data are not hosted by GitHub.

## Install

**With an AI assistant (recommended):** Copy one of these prompts into your AI
harness or LLM. The link opens the installation instructions directly.

**Set it up for me:**

```text
Have a look at this repository's guide at https://github.com/WarBringerLT/OpenCode-Stats/blob/master/INSTALL.md and follow its instructions to set up OpenCode Stats for me.
```

**Guide me while I do it myself:**

```text
Have a look at this repository's guide at https://github.com/WarBringerLT/OpenCode-Stats/blob/master/INSTALL.md and follow its instructions to guide me through setting up OpenCode Stats manually, one step at a time.
```

Prefer to work without an AI assistant? Follow **[INSTALL.md](INSTALL.md)**
yourself. It covers the latest release ZIP, prerequisites, safe local setup
and everyday operation. The quick-start commands below assume you are already
inside the extracted app folder.

## Start

From this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python run.py
```

On first start the server generates a private CA and certificate in `.tls/`. Install **only `.tls/ca.crt`** as a trusted CA on this computer, then visit **https://localhost:8787**. Trust is not installed automatically; browsers may warn or disable Web Crypto until the CA is trusted. See [Private HTTPS on your network](#private-https-on-your-network) for trust and security details. Create the owner username and a unique password of at least 12 characters in the browser. The default source database is `~/.local/share/opencode/opencode.db`; change it under **Configuration** if needed. Start the service again with `python run.py`; settings and owner account persist in `data/`.

After updating from an HTTP version, open the new HTTPS URL manually after trusting the CA; existing HTTP bookmarks and tabs will not redirect. HTTPS is a different browser origin, so sign in again.

To run tests: `.\.venv\Scripts\python -m unittest discover -s tests -v`.

## What you get

- **Live usage overview** — sessions, token totals and activity refreshed from
  the source database, with a content fingerprint to avoid unnecessary rereads.
- **Projects and sessions** — activity grouped by project directory, plus
  useful summaries of the largest sessions.
- **Models and tokens** — recorded model usage and a clear distinction between
  new prompt input, reused context, generated output and estimated user-written text.
- **Activity calendar and trends** — a year of session starts, daily token
  momentum and UTC peak-hour patterns.
- **LLM server management and monitoring** — manage llama-server processes,
  limit ready models, release VRAM with native idle sleep or dashboard switching,
  and view prompt/generation speed when the server supports metrics. Keep the
  existing private endpoint ping and encrypted response-history monitor.
- **Windows auto-start and account security** — optionally run a five-minute
  per-user startup check after sign-in, and change the owner password from the
  account menu.
- **Personal appearance** — dark, AMOLED and light themes, eight accent choices,
  plus a responsive layout for smaller screens.

## First launch

1. Install Python and create the virtual environment using the commands above.
2. Start `run.py`, trust `.tls/ca.crt`, then open `https://localhost:8787`.
3. Create the local owner account with a unique password of at least 12
   characters. Initial account setup is restricted to loopback.
4. Check **Configuration** if your `opencode.db` is in a non-default location.
5. Back up `data/stats.sqlite3` and its matching `data/secret.key` securely.

The dashboard uses no third-party scripts, fonts or analytics. Login credentials
are never stored in browser storage. The authenticated session is kept in the
current tab only, so a reload — or a server restart or update — continues without
signing in again; it ends when the tab is closed, the owner signs out, or the
session expires after 30 minutes of inactivity. On a personal device you can
tick **Trust this device** at sign-in: the browser then keeps a separate
auto-login credential (in IndexedDB, never localStorage) that signs you in
automatically for at most 72 hours. Pressing **Log Out** revokes it immediately,
and changing the owner password or restoring the account revokes every trusted
device. See the architecture guide for how sessions are encrypted at rest and
the security tradeoff this involves.

## Releases and in-app updates

Changes are developed on a feature branch and reviewed in a pull request.
GitHub Actions runs the Python suite, Python compilation, and JavaScript checks
on the PR. After the PR is merged to `master`, the release workflow calculates
the next decimal-odometer version, packages the merged source, and publishes a
GitHub release with generated notes and its ZIP asset. Starting baseline is
`1.2.0`: releases advance `1.2.1`, `1.2.2` … `1.2.9`, `1.3.0`; after `1.9.9`
the next version is `2.0.0`. The release ZIP contains the generated version
even though the source baseline in `VERSION` remains unchanged.

If GitHub Actions cannot publish, run `Build-Release.bat` from a **clean,
up-to-date `master` checkout** with the project virtual environment and
authenticated GitHub CLI available. It determines the next version from the
latest release, asks before publishing, builds `dist\OpenCode-Stats_<version>.zip`
from Git-tracked files, includes only the root `README.md`, and creates the
matching GitHub release. Local databases, keys, virtual environments and build
output are excluded.

In **Configuration → Updates & service**, select **Never**, **12H** or **24H**;
the default is 12 hours. **Aggressive github release checking** checks every
three minutes while the dashboard is open (unless Never is selected).
**Check Now** requests a check regardless of the automatic schedule; all
requests use the last result for up to three minutes, even after a restart, to
avoid GitHub rate limiting. A newer release shows the top update banner and enables
**Download & Install Update**. If already current, Check Now shows a small
theme-aware toast. Release notes and the commits since the previous published
release are shown in the animated changelog; its **Full Changelog** compare link
opens GitHub, and the sidebar **Changelog** page lists the complete history.
The updater preserves local data
and TLS files, restarts `run.py`, then refreshes the browser after the new
version responds.

Never include `data/`, `.tls/`, `.env` files, credentials, copied OpenCode data
or private keys in a release. The release archive includes source code and is
intended for this project’s standard checkout layout.

### Private HTTPS on your network

Start the default server once first to create `.tls/`. Its certificate covers localhost and loopback addresses. After owner setup, use **Configuration → Site access** to choose an available IPv4 interface (including VPN adapters), `0.0.0.0` for all IPv4 interfaces, and an HTTPS port. The page warns before saving, then asks separately whether to restart now. Loopback is safest and cannot be reached from another device. One interface restricts the bind to that IP; `0.0.0.0` includes every interface and may become remotely reachable if routes, firewall rules or port forwarding allow it. Do not expose the dashboard directly to the public internet without understanding the security implications.

The choice is saved in the app's encrypted `data/stats.sqlite3` settings and used on the next launch. If the selected interface disappears, the service may fail to start. To recover, set **both** `OPENCODE_STATS_HOST=127.0.0.1` and `OPENCODE_STATS_PORT=8787` in the server environment and restart `python run.py`; overrides take precedence and disable Site access edits until removed. Update bookmarks and firewall rules for a changed port. A bind-address change with generated `.tls/` credentials issues a fresh **server** certificate for the selected IP (or all currently available IPv4 addresses with `0.0.0.0`), signed by the **same local CA**. Devices that already trust this CA do not need another CA install. A changed browser origin may require signing in again; interfaces added after an all-interface launch may require another restart to refresh the certificate. Custom TLS certificates are not rewritten: the server prints a startup warning listing any bind or interface address missing from a supplied certificate, so clients never silently receive a name-mismatch warning.

For manually supplied credentials you can still generate a separate CA/server pair for a specific IP in a new directory (the generator never overwrites existing files). Replace the example IP if your server's address differs:

```powershell
$python = ".\.venv\Scripts\python"
& $python -m pip install -r requirements.txt
& $python scripts/create_tls.py --ip 192.168.0.102 --dir .tls/lan
$env:OPENCODE_STATS_HOST = "0.0.0.0"
$env:OPENCODE_STATS_TLS_CERT = "$PWD\.tls/lan\server.crt"
$env:OPENCODE_STATS_TLS_KEY = "$PWD\.tls/lan\server.key"
& $python run.py
```

This recipe is for deployments that must not use the generated `.tls/` directory, and it has two trade-offs: the environment overrides lock the **Site access** tab until they are removed, and the supplied certificate is never reissued, so it must cover every address clients use. The example binds `0.0.0.0` while the certificate covers only `192.168.0.102`; browsers will warn on the other interface addresses until the certificate is generated for all of them (the server lists any missing addresses in a startup warning). For ordinary use, prefer the **Site access** tab with generated credentials: a `0.0.0.0` bind automatically reissues the leaf certificate for every currently assigned IPv4 address at launch, and no environment overrides are needed.

Transfer **only `.tls/lan/ca.crt`** to each device through a trusted channel and install it as a trusted CA in the device's settings; verify the certificate fingerprint through a separate trusted channel first. Android versions and Firefox settings differ: Firefox may need its own certificate trust configuration. Browser warning bypass alone may not enable Web Crypto. Then visit **https://192.168.0.102:8787**. The IP in the URL must match the certificate; reserve the address on your router. Initial owner setup remains local-only: use `https://127.0.0.1:8787` on the host after trusting the same CA there. On each of those devices, the sign-in page also offers **Set up trusted HTTPS on this device** once the owner account exists — a one-to-two-minute flow that keeps the connection secure and prevents browser SSL warnings.

### Install on a phone

Open the dashboard over HTTPS once the phone trusts the server certificate. **Chrome is the most convenient browser:** open the site once in the Chrome app and accept the **Install app** prompt — the dashboard is optimized for a standalone app window, so the installed app is more convenient and pleasant than a browser tab. The server and your network or VPN must remain reachable after installation. Each new app window requires its own sign-in.

- **Chrome on Android:** Choose **Install app** or **Install and create shortcut → Install**. Chrome may show three bundled previews of the overview, activity charts and model usage. These are fixed public images; the server never takes screenshots of your dashboard. If Chrome only offers a shortcut, check that the certificate covers the exact address and that the phone trusts the CA. Bypassing a certificate warning is insufficient.
- **Safari on iPhone or iPad:** Tap **Share → Add to Home Screen**, enable **Open as Web App** if shown, then tap **Add**.
- **Firefox on Android:** Choose **Add to Home screen**. Firefox may create a browser shortcut.

After the owner account has been created, the sign-in page also offers **Set up trusted HTTPS on this device** when the server has a matching CA certificate next to its active TLS certificate. The dialog downloads only the public `ca.crt` and suggests device-specific installation instructions for Windows, Ubuntu, Android and iOS; you can select another tab manually. It works before sign-in because a new device may not be able to use the encrypted login until its browser trusts the certificate. The CA file and its displayed SHA-256 fingerprint come from the same connection: **verify that fingerprint against the certificate on the server through an independent trusted channel before installing**. A checksum shown on the page alone cannot authenticate a page opened through a certificate-warning bypass. The CA download is unavailable before setup, if the CA file is absent/invalid, or if a configured custom TLS certificate has no matching CA file alongside it. CA private keys and server keys are never downloadable.

The certificate directories hold **private keys**, including the CA key. Never share, serve, or commit them. Each new certificate directory gets independently generated CA/server keys, random serials and an installation-specific CA label; the generated server certificate can be reissued for a new IP **without replacing the CA or either private key**. Copying an existing `.tls/` directory to another installation also copies its identity, so never share it. `.tls/` and certificate file extensions are git-ignored and excluded from releases, including public `ca.crt` files; the app serves the active public CA only at runtime. On Windows the generator removes inherited permissions and grants access to the generating account and SYSTEM; existing explicit permissions, administrators, owner rights and a compromised host may also allow access. Verify permissions and back them up securely. Trusting this CA allows it to issue certificates for other sites too; remove its trust on each device if compromised. Server certificates expire after up to 825 days; reissuance currently occurs when a bind needs an IP missing from the certificate, not automatically just before expiry. The generator refuses to overwrite an existing certificate directory.

The app defaults to loopback HTTPS. The dashboard does **not** encrypt or copy OpenCode's source database. Back up both `data/stats.sqlite3` and `data/secret.key` securely; losing the key makes app settings unreadable. A stolen password verifier can impersonate the owner. See [security limitations](docs/architecture.md#security-boundary).

## Explore

- **Overview**: daily token trend with toggleable series and an automatically scaled axis; the trend window shortens to the earliest available day when there is less than 90 days of history. Last 365 days of sessions, busiest hours (UTC), leading projects. Select a point on the trend for its token totals.
- **Activity calendar**: hover for messages and token totals; select a day for its session preview. The grid opens pinned to the newest days and keeps following them across refreshes until you scroll back to browse history. Underneath, a personalised 31-day recap estimates the words you sent, the tokens it generated (in 300-page books), sessions, your busiest day, messages exchanged and cached context. On narrow screens, tap a day for a tooltip and choose **show more details** to open its preview.
- **Projects & sessions**: directory-grouped activity and largest chats.
- **Models & tokens**: recorded token counters, model grouping and estimated user text volume. Display names are imported from `~/.config/opencode/opencode.json` (`providers` or `provider`) and retained in the encrypted app settings after deletion from the config. Usage still depends on OpenCode's recorded messages; entries without model IDs are unattributed, and missing message history cannot be reconstructed.
- **LLM servers**: create and manage local `llama-server` processes, save
  llama.cpp arguments, and start, stop, restart, disable or remove a definition.
  The form has help tips, paired context/reasoning-budget sliders, and dedicated
  controls for offload, caching, CORS, sampling and idle-sleep options; extra
  arguments and environment variables remain available. The executable field
  reuses a saved path or checks PATH and a few common local install folders
  without a full-disk search. Hugging Face model IDs launch with `-hf`.
  **Downloaded models:** Choose a model library folder on the computer running
  the dashboard (type an absolute path or use **Browse…**), select **Find models**
  and pick a GGUF. Hugging Face snapshot folders and complete multi-file GGUFs
  appear as single model choices; select an optional mmproj projector for
  multimodal models. A local GGUF starts from disk without a download. For a new
  model, switch the source to **Hugging Face ID**, enter `org/repo:quant`, select
  the destination folder and explicitly check **Allow this server to download**.
  Its `LLAMA_CACHE` is set only for that child process; if no folder is chosen,
  the form suggests a nearby existing `AI_MODELS` folder or this installation's
  `AI_MODELS` subfolder. Older HF definitions require a one-time edit to opt in;
  they will not silently download on restart. Choosing a new folder does not
  move previous downloads or remove anything from your old cache.
  The watchdog retries a desired-running server after launch failure and the
  page shows live throughput. **Open Console** opens a separate,
  read-only live console with the newest 1,000 lines, refreshed every two
  seconds; font size and word wrapping can be adjusted in the window. Each
  managed server is automatically tracked by model and loopback endpoint under
  provider **This machine**; **View Uptime & Response (ms)** opens its selected
  monitoring history. Existing
  local/private provider `baseURL` endpoints (root or `/v1`) remain monitored;
  public/credential-bearing endpoints are not imported. Checks run every five minutes with
  manual ping and encrypted 24-hour response history. To convert existing
  PowerShell launch scripts without executing them, run:
  `python scripts/import_llama_ps1.py path\to\start.ps1 path\to\another.ps1`.
  Then import the generated `data/llama-servers-import.json` in the LLM Servers
  page. Imports start disabled so you can review settings and enable models
  individually rather than unexpectedly loading several into memory at once.
  Set a max-awake-model limit and choose **Native sleep** (every enabled
  server starts; llama.cpp releases its model memory after idle time and reloads
  on the next request) or **Dashboard switch** (an idle process is stopped
  before another starts). In native mode, `/slots` reports how many models are
  processing. When awake models exceed the target, the lowest-priority server
  is restarted with a five-second native sleep delay. If every excess model is
  processing, or activity cannot be verified, the manager defers restart rather
  than interrupting inference.
  Clients call separate server ports directly, so requests can overlap until
  the one-second supervisor poll detects them. If you change the native idle
  delay for an already running server, use **Restart** to apply it. **Collect speed stats**
  enables llama.cpp's local `/metrics` endpoint and shows its average prompt
  processing and generation tokens/second; unsupported older builds show no
  rates. The ready-model limit applies to processes managed here; it does not
  control unrelated llama-server processes you start outside the dashboard.
  The red **Kill all llama-server.exe** action requires confirmation, disables
  all managed definitions before stopping every matching process on this
  computer (including unmanaged ones), and leaves them disabled until you
  intentionally enable one again. After a successful kill, the detached
  supervisor is refreshed so the next enabled server uses the current scheduler.
- **Configuration → Auto-start**: on Windows, the checked setting installs a
  per-user Task Scheduler entry triggered at sign-in and repeated every five
  minutes. It checks the local status endpoint and starts `run.py` only if this
  installation is not answering. Uncheck it and save to remove the task.
- **Account menu → Change password**: verify the current password and set a new
  one (minimum 12 characters). Settings and active tab sessions are re-encrypted
  for the new verifier; other signed-in tabs remain active.
- **Configuration**: source database path, monitored servers, Site access (interface and HTTPS port), appearance, the auto-refresh interval (15–120 seconds), and service power control. **Restart** relaunches the dashboard in a few seconds; **Shutdown** stops it until you run `python run.py` again. Open tabs at the same address stay signed in across a restart and reload automatically into the new build. A new address or port is a different browser origin and needs sign-in. The dashboard watches the database file's content hash and updates the open page automatically when OpenCode writes new data.
- **Changelog**: the full public release history of OpenCode Stats, newest first, rendered with the same notes styling as the update dialog. Pages of five load automatically as you scroll; the server proxies GitHub so the browser never contacts GitHub directly. Each older release has a **View changes on GitHub** link comparing that version with the newest published release.

Read [the architecture and data guide](docs/architecture.md) and [the product brief](docs/brief.md) before extending the app.

## Forgot the owner password?

Stop the server first. Run `.\.venv\Scripts\python scripts\reset_owner.py` locally, then restart `run.py` and open the login page. Read the one-use code from **`data/recovery-code.txt`** on this computer and enter it in the recovery form alongside a new username and password. The code file is removed when setup succeeds. The old account is revoked; encrypted settings and monitoring history are preserved. **Never commit, paste, or share the recovery code.** See [the recovery notes](docs/architecture.md#local-owner-recovery).

## Remote agents — enrollment preview

The **Agents** sidebar page links to the independently released
[OpenCode-Stats-agent](https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest)
and provides Windows/Ubuntu and Docker/Portainer instructions, one-use invitations,
**Approve / Deny / Block**, revocation and live presence.
Configured agents also support **Inspect resources**, **Refresh models**, and
owned-model **Start / Stop / Restart / Disable / Remove definition** controls.
These require an approved, online, locally configured agent. Snapshots are
timestamped, not live state; actions clear the old snapshot and require an
explicit refresh afterwards. Removing a definition never deletes model files.
Failed, expired, uncertain or lost replies are not automatically retried; inspect
model state before issuing another action. Leaving Agents stops waiting in the
browser, not an operation already accepted by the agent.
The normal LLM editor offers approved online agents with local policy and
`operations_v1`; an unavailable saved host remains visible, with no remote-to-local fallback.

Enable the dedicated agent HTTPS port explicitly on the main server, using an
active private interface address:

```powershell
python run.py --agent-host 192.168.1.10 --agent-port 48761
```

```sh
python run.py --agent-host 192.168.1.10 --agent-port 48761
```

The agent port must be 1024–65535 and different from the dashboard port.
Existing `OPENCODE_STATS_AGENT_HOST`/`OPENCODE_STATS_AGENT_PORT` environment
variables also work; explicit CLI arguments override them. Omitting both port
settings leaves the listener disabled. If enabled without a host, it binds only
to `127.0.0.1`. Restrict firewall access to intended
LAN/VPN clients; do not expose this preview to the public internet. Agent control
and model inference are separate: enabling this listener exposes no model API.

Open **Agents**, use **Get agent from GitHub**, choose its versioned source ZIP,
and follow the platform tab. The package needs Python 3.10+; installation and
local permissions are documented in the
[agent repository](https://github.com/WarBringerLT/OpenCode-Stats-agent#readme).
The **Linux (Portainer/Docker)** tab instead shows the agent repository's
`compose.yaml` verbatim for Docker Compose or Portainer deployments; set
`AGENT_SERVER` there to the dashboard listener URL and use
`AGENT_ENROLLMENT_TOKEN` for the first enrollment.
The dashboard displays a one-use enrollment token containing a fingerprint of
its public CA. Pass it to the agent via `--enrollment-token`: the client
downloads **only public CA material**, checks its fingerprint before sending
the invitation, then verifies the TLS chain and hostname on all subsequent
requests. No manual certificate copy or interactive prompt is needed with
automatically managed TLS. Never transfer `.tls/ca.key` or `server.key`.
Custom TLS without an available CA still uses the legacy manual `--ca` path.
Generated certificates cover both listener addresses; custom certificates must
cover the address used by the agent. The client accepts only
private/loopback literal IP destinations or `localhost`; it follows no redirects
and ignores ambient proxies.

Create a one-use invitation (valid ten minutes), pass the token as an argument
on a trusted machine, then approve or deny/block the pending dashboard request.
If available, compare the full agent fingerprint printed on that machine before
approval. The token is a bearer secret: arguments can be visible in shell
history, container specifications and process listings; never log/share it.
Requests expire after ten minutes. Denied/expired requests need a fresh token
and `run --enroll --enrollment-token NEW_TOKEN`; blocked or
revoked identities cannot re-enroll. Approval is bound to the agent's key, not its
IP. Protect `agent/data/identity.key` with account-only permissions, including
Windows ACLs, and do not share identities between machines.

Keep the preview client running; Ctrl+C stops it. It reconnects after network
interruptions and reports a heartbeat every 15 seconds pending approval, or every
five seconds once approved. Presence becomes offline
after 45 seconds without a heartbeat, including after a dashboard restart until
the next check-in. By default the client has no model/filesystem permissions.
To opt in, stop the client and run its **local** `configure` command with exact
executable paths and separate model roots; see the agent repository. Approve a
folder on the agent's own disk with `--model-root`, or optionally mount a shared
NAS first and approve its agent-visible mount path. A NAS or shared drive is **not required**.
Use **Browse…** and **Find models** with that agent selected in the Create LLM
Server editor. GGUF files on an optional share are reused,
not copied to each machine. The agent account must be able to read the mount;
direct UNC shares are not browsable. For optional **per-agent** Hugging Face
downloads, configure a separate local cache as both `--model-root` and
`--download-root`; select that root and check **Allow this server to download**.
The dashboard cannot grant this local permission. A queued/applied definition
does not confirm download or readiness; use **Agents → Refresh models** to
inspect the agent's latest status and logs (starting, running, failed). Model
deletion, remote environment overrides and arbitrary flags remain prohibited.
Background-service installation, host shutdown and in-app agent updates are
not implemented.

### Selected-host model setup

The web folder picker runs on the **selected execution host**, never on the
browser PC. Its heading names that host, **Go up a folder** is always the first
row, and agents expose only their approved roots. **Approved roots** returns to
the agent's permitted storage locations; filtering searches the currently loaded
folder list. **Use this folder** is enabled only after a successful listing:
typing a path requires **Open folder** first. Loading, failed navigation and late
responses from an older host cannot select an unverified folder.

Changing the execution host clears executable/model/projector paths, old model
results and host-specific environment overrides. Windows drive paths and Ubuntu
paths remain strings belonging to that agent; the dashboard does not reinterpret
them as paths on its own OS. No model upload, browser-native file chooser or NAS
connection from the browser is involved.

For an Ubuntu/Linux agent, the executable path field is replaced by **Agent LLM
runtime**. A single executable approved during agent-local setup is selected
automatically; multiple approved binaries require a runtime choice. Missing or
unavailable approvals fail closed rather than guessing a local binary. The agent
can launch multiple ordinary llama-server child processes and capture their
output under its own account; Docker and elevated privileges are not required
by this editor. Python, a compatible approved binary, model access and any GPU
device/runtime permissions must already be prepared on that machine.

An agent need not share the master's LAN or storage. Under the current
private-address connection policy, use a private VPN between remote networks and
verified HTTPS for its outbound control connection; public endpoints and
disabled TLS verification are not enabled by this feature.

### Repository boundary

OpenCode Stats owns the server-side protocol (`agent_protocol.py`), approval
registry, operation queue, TLS listener and dashboard. The companion repository
owns the client, local policy, process runtime, client tests and independent
Windows/Ubuntu CI/releases. There are no cross-checkout imports, embedded agent
runtime tree, export scripts or dashboard-served agent ZIP in this repository.
Dashboard release packages do not ship the remote agent.

Agent versions advance independently of OpenCode Stats. The companion's protected
`master` requires both platform checks, and its owner-PR workflow matches the
tested head before merging and dispatching its own post-merge release.
For compatibility, see [the server-side protocol boundary](docs/agent-protocol.md).
The GitHub download link opens without dashboard credentials or session tokens;
it is not an automatic agent updater.
