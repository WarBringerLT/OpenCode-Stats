"""Start the Waitress service: loopback by default, opt-in LAN exposure."""
import ipaddress
import os
import sys
from waitress import serve
from app import create_app


if __name__ == "__main__":
    host = os.environ.get("OPENCODE_STATS_HOST", "127.0.0.1")
    port = int(os.environ.get("OPENCODE_STATS_PORT", "8787"))
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise SystemExit("OPENCODE_STATS_HOST must be an IP address.")
    if not address.is_loopback:
        # Fail closed unless the owner explicitly accepts LAN exposure: the
        # service is plain HTTP there, so bearer tokens and the login handshake
        # are not protected by TLS (see docs/architecture.md).
        if os.environ.get("OPENCODE_STATS_EXPOSE_LAN") != "1":
            raise SystemExit(
                "Refusing to bind to a non-loopback address without explicit "
                "consent. Set OPENCODE_STATS_EXPOSE_LAN=1 to accept plain-HTTP "
                "exposure on the network; for untrusted networks use a TLS "
                "reverse proxy instead."
            )
        print("WARNING: binding to " + host + " - plain HTTP exposure on the network.",
              file=sys.stderr)
        print("WARNING: initial owner setup remains local-only (127.0.0.1/::1).",
              file=sys.stderr)
    print(f"OpenCode Stats: http://{host}:{port}")
    serve(create_app(), host=host, port=port, threads=4)
