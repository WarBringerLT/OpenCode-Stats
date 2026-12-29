"""Wait for the exiting web process, then relaunch run.py (service restart)."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from apply_update import process_running


def main(action: str, root: Path, parent_pid: int) -> None:
    if action != "restart":
        raise ValueError("Unsupported service action.")
    # The web process gets a short grace period to flush its final response.
    for _ in range(120):
        if not process_running(parent_pid):
            break
        time.sleep(0.25)
    else:
        raise RuntimeError("The dashboard process did not exit; restart cancelled.")
    subprocess.Popen([sys.executable, str(root / "run.py")], cwd=root,
                     close_fds=True, start_new_session=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1], Path(sys.argv[2]).resolve(), int(sys.argv[3]))
    except (OSError, ValueError, RuntimeError, IndexError) as exc:
        print(f"Service restart failed: {exc}", file=sys.stderr)
        raise SystemExit(1)