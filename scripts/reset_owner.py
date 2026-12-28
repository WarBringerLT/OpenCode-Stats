"""Run only with the local server stopped; preserves encrypted settings."""
import argparse
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recovery import stage_recovery  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Stage one-time local owner recovery.")
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--port", type=int, default=8787, help="Port to check before touching app data")
    args = parser.parse_args()
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            parser.error("Stop the OpenCode Stats server before resetting the owner account.")
    path = stage_recovery(args.data)
    print(f"Recovery staged. Read the one-use code locally from: {path}")
    print("Restart the server, then choose new credentials in the browser. "
          "The recovery file is removed after successful setup.")


if __name__ == "__main__":
    main()
