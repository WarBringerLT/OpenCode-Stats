"""Start the HTTPS service, bound to loopback by default."""
import asyncio
import argparse
import ipaddress
import os
from pathlib import Path
import signal

from hypercorn.asyncio import serve
from hypercorn.config import Config
from hypercorn.middleware import AsyncioWSGIMiddleware
from app import create_app
from tls_manager import server_credentials
from site_access import effective_site_access
from agent_listener import agent_access


async def serve_listeners(app, config, agent_config=None):
    """One signal owner for both listeners; a failed listener stops its sibling."""
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(
            signum, lambda *_: loop.call_soon_threadsafe(shutdown.set))
    tasks = []
    try:
        pairs = [(app, config)]
        if agent_config is not None:
            pairs.append((app.extensions["agent_transport"], agent_config))
        for application, listener_config in pairs:
            tasks.append(asyncio.create_task(serve(
                AsyncioWSGIMiddleware(application, max_body_size=16384 if application is app else 262144),
                listener_config, shutdown_trigger=shutdown.wait)))
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        shutdown.set()
        try:
            await asyncio.gather(*tasks)
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-host", help="Private IP for the dedicated agent listener.")
    parser.add_argument("--agent-port", type=int, help="Agent listener port (1024–65535), distinct from the dashboard port.")
    args = parser.parse_args(argv)
    data_dir = Path(os.environ.get("OPENCODE_STATS_DATA") or Path(__file__).resolve().parent / "data")
    try:
        bind = effective_site_access(data_dir)
        host, port = bind["host"], bind["port"]
        agent_bind = agent_access(port, host=args.agent_host, port=args.agent_port)
        certfile, keyfile = server_credentials(
            Path(__file__).resolve().parent / ".tls", host,
            os.environ.get("OPENCODE_STATS_TLS_CERT"),
            os.environ.get("OPENCODE_STATS_TLS_KEY"),
            additional_hosts=[agent_bind["host"]] if agent_bind else ())
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    display = f"[{host}]" if ipaddress.ip_address(host).version == 6 else host
    config = Config()
    config.bind = [f"{display}:{port}"]
    config.certfile = certfile
    config.keyfile = keyfile
    config.alpn_protocols = ["http/1.1"]
    print(f"OpenCode Stats: https://{display}:{port}")
    if not os.environ.get("OPENCODE_STATS_TLS_CERT"):
        print("Browsers need .tls/ca.crt trust; agents can pin it via a one-use enrollment token.")
    agent_config = None
    if agent_bind:
        agent_config = Config()
        agent_config.bind = [f"{agent_bind['host']}:{agent_bind['port']}"]
        agent_config.certfile, agent_config.keyfile = certfile, keyfile
        agent_config.alpn_protocols = ["http/1.1"]
        print(f"Agents (enrollment preview): https://{agent_bind['host']}:{agent_bind['port']}")
    asyncio.run(serve_listeners(
        create_app(ca_cert_path=Path(certfile).with_name("ca.crt"), tls_cert_path=certfile,
                   active_site_access=bind, active_agent_access=agent_bind),
        config, agent_config))


if __name__ == "__main__":
    main()
