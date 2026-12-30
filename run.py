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


if __name__ == "__main__":
    host = os.environ.get("OPENCODE_STATS_HOST", "127.0.0.1")
    port = int(os.environ.get("OPENCODE_STATS_PORT", "8787"))
    try:
        address = ipaddress.ip_address(host)
        certfile, keyfile = server_credentials(
            Path(__file__).resolve().parent / ".tls", host,
            os.environ.get("OPENCODE_STATS_TLS_CERT"),
            os.environ.get("OPENCODE_STATS_TLS_KEY"))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    config = Config()
    config.bind = [f"[{host}]:{port}" if address.version == 6 else f"{host}:{port}"]
    config.certfile = certfile
    config.keyfile = keyfile
    config.alpn_protocols = ["http/1.1"]
    print(f"OpenCode Stats: https://{host}:{port}")
    if not os.environ.get("OPENCODE_STATS_TLS_CERT"):
        print("Trust .tls/ca.crt on each client before opening the dashboard.")
    asyncio.run(serve(AsyncioWSGIMiddleware(
        create_app(ca_cert_path=Path(certfile).with_name("ca.crt"),
                   tls_cert_path=certfile), max_body_size=16384), config))
