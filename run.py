"""Start the Waitress service: loopback by default, opt-in LAN exposure."""
import ipaddress
import os
import sys
from waitress import serve
from app import create_app


if __name__ == "__main__":
    host = os.environ.get("OPENCODE_STATS_HOST", "127.0.0.1")
    port = int(os.environ.get("OPENCODE_STATS_PORT", "8787"))
    certfile = os.environ.get("OPENCODE_STATS_TLS_CERT")
    keyfile = os.environ.get("OPENCODE_STATS_TLS_KEY")
    if bool(certfile) != bool(keyfile):
        raise SystemExit("Set both OPENCODE_STATS_TLS_CERT and OPENCODE_STATS_TLS_KEY.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise SystemExit("OPENCODE_STATS_HOST must be an IP address.")
    if not address.is_loopback and not certfile:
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
    if certfile:
        import asyncio
        from hypercorn.asyncio import serve as serve_https
        from hypercorn.config import Config
        from hypercorn.middleware import AsyncioWSGIMiddleware

        config = Config()
        config.bind = [f"[{host}]:{port}" if address.version == 6 else f"{host}:{port}"]
        config.certfile = certfile
        config.keyfile = keyfile
        config.alpn_protocols = ["http/1.1"]
        print(f"OpenCode Stats: https://{host}:{port}")
        asyncio.run(serve_https(AsyncioWSGIMiddleware(create_app(), max_body_size=16384), config))
    else:
        print(f"OpenCode Stats: http://{host}:{port}")
        serve(create_app(), host=host, port=port, threads=4)
