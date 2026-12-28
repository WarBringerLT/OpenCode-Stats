"""Start the local-only Waitress service."""
import ipaddress
import os
from waitress import serve
from app import create_app


if __name__ == "__main__":
    host = os.environ.get("OPENCODE_STATS_HOST", "127.0.0.1")
    if not ipaddress.ip_address(host).is_loopback:
        raise SystemExit("Bind to loopback only. For remote access use a TLS reverse proxy.")
    port = int(os.environ.get("OPENCODE_STATS_PORT", "8787"))
    print(f"OpenCode Stats: http://{host}:{port}")
    serve(create_app(), host=host, port=port, threads=4)
