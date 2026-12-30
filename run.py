"""Start the HTTPS service, bound to loopback by default."""
import asyncio
import ipaddress
import os
from pathlib import Path

from hypercorn.asyncio import serve
from hypercorn.config import Config
from hypercorn.middleware import AsyncioWSGIMiddleware
from app import create_app
from tls_manager import server_credentials
from site_access import effective_site_access


if __name__ == "__main__":
    data_dir = Path(os.environ.get("OPENCODE_STATS_DATA") or Path(__file__).resolve().parent / "data")
    try:
        bind = effective_site_access(data_dir)
        host, port = bind["host"], bind["port"]
        certfile, keyfile = server_credentials(
            Path(__file__).resolve().parent / ".tls", host,
            os.environ.get("OPENCODE_STATS_TLS_CERT"),
            os.environ.get("OPENCODE_STATS_TLS_KEY"))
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
        print("Trust .tls/ca.crt on each client before opening the dashboard.")
    asyncio.run(serve(AsyncioWSGIMiddleware(
        create_app(ca_cert_path=Path(certfile).with_name("ca.crt"),
                   tls_cert_path=certfile, active_site_access=bind), max_body_size=16384), config))
