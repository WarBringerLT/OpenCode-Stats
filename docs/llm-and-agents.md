# Agents & Managed LLM Servers

[← Overview](../README.md) · [Private HTTPS](private-https.md)

The stats dashboard works without either feature. Add them when you want to
**run models** as well as measure OpenCode activity.

| | Managed LLM Server | Agent |
| --- | --- | --- |
| Runs where? | On the dashboard computer | On another machine you approve |
| What does it do? | Starts and monitors a local `llama-server` | Provides a separately installed runtime with its own local permissions |
| First step | Add a server in **LLM Servers** | Enable the separate listener, then invite and approve the agent in **Agents** |

## Manage a model on this machine

In **LLM Servers**, select a trusted `llama-server` executable, choose a local
GGUF file or explicitly allow a Hugging Face model download, and save a server
definition. Start, stop or restart it from its card; **Open Console** shows
recent output. Each local managed server gets an endpoint in the private
health monitor. Configure an awake-model limit and choose native idle sleep or
dashboard switching if memory is tight. Models started outside the dashboard
are not controlled by that limit.

Only run binaries and models you trust: they run with the dashboard account's
permissions. The Windows **Kill all llama-server.exe** control also stops
matching processes the dashboard did not start; it requires confirmation.

## Connect another machine

1. Set up [private HTTPS](private-https.md) for the address agents will use.
   Enable the **separate agent listener** explicitly (for example,
   `python run.py --agent-host <private-server-IP> --agent-port 48761`).
   Keep its port distinct from the dashboard port and restrict it to intended
   private LAN/VPN clients. Enabling the listener does **not** publish a model
   inference endpoint.
2. In **Agents**, get the companion from
   [OpenCode-Stats-agent releases](https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest)
   and follow that repository's platform instructions. Generate a one-use
   invitation in the dashboard, enroll on the other computer, verify its
   identity and **approve** the pending request.
3. On the agent machine, allow only the executables and model folders you
   intend to expose. The dashboard cannot grant itself access to other paths.
   Select that agent as the execution host in **LLM Servers**.

An invitation is a secret: do not post it, log it or put it in a shared
container definition. An agent can work through a private VPN and does not
require shared storage; any model paths you choose must exist on *its* machine.
No shell or arbitrary remote command access is provided by this interface.

Remote actions may be pending, failed or **unknown** after a timeout or
restart. Don't assume an unknown action stopped a running model: inspect the
agent's latest snapshot before trying again. Losing the connection does not
necessarily stop models on the other host.

For protocol and operational limits, see
[architecture · remote agents](architecture.md#remote-agents-server-boundary)
and the [agent protocol](agent-protocol.md).
