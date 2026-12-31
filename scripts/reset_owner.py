"""Run only with the local server stopped; preserves encrypted settings."""
import argparse
import ipaddress
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recovery import stage_recovery  # noqa: E402
from site_access import effective_site_access  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Stage one-time local owner recovery.")
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--port", type=int, help="Override the configured port to check")
    args = parser.parse_args()
    try:
        bind = effective_site_access(args.data)
    except ValueError as exc:
        parser.error(str(exc))
    host = "127.0.0.1" if bind["host"] == "0.0.0.0" else bind["host"]
    family = socket.AF_INET6 if ipaddress.ip_address(host).version == 6 else socket.AF_INET
    with socket.socket(family) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((host, args.port or bind["port"])) == 0:
            parser.error("Stop the OpenCode Stats server before resetting the owner account.")
    path = stage_recovery(args.data)
    print(f"Recovery staged. Read the one-use code locally from: {path}")
    print("Restart the server, then choose new credentials in the browser. "
          "The recovery file is removed after successful setup.")


if __name__ == "__main__":
    main()
