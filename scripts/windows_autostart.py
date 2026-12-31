"""Install and run the per-user Windows logon watchdog."""
from __future__ import annotations

import argparse
import getpass
import os
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

TASK_NAME = "OpenCode Stats"
TASK_URI = r"\OpenCode Stats"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
PROBE_TIMEOUT = 2


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _task_xml(root: Path, python: str, user: str | None = None) -> str:
    """Build a Task Scheduler XML document, escaping all path-derived values.

    The LogonTrigger must carry an explicit UserId: without it the trigger is
    scoped to any user's logon, and Task Scheduler rejects registration by
    non-administrator accounts with "Access is denied". Scoping it to the
    current user keeps installation per-user and elevation-free.
    """
    watcher = root / "scripts" / "windows_autostart.py"
    arguments = subprocess.list2cmdline([str(watcher), "--watch", "--root", str(root)])
    user_name = escape(user or getpass.getuser())
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><URI>{escape(TASK_URI)}</URI></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user_name}</UserId><Repetition>
    <Interval>PT5M</Interval><Duration>P9999D</Duration><StopAtDurationEnd>false</StopAtDurationEnd>
  </Repetition></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user_name}</UserId>
    <LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable><Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(python)}</Command>
    <Arguments>{escape(arguments)}</Arguments><WorkingDirectory>{escape(str(root))}</WorkingDirectory>
  </Exec></Actions>
</Task>"""


def install_task(root: Path, *, python: str | None = None,
                 runner=subprocess.run, platform: str | None = None) -> None:
    """Install/update the current user's watchdog task."""
    if (platform or os.name) != "nt":
        raise OSError("Windows Task Scheduler is only available on Windows.")
    root = root.resolve()
    xml_text = _task_xml(root, python or sys.executable)
    # Task Scheduler's XML import is file-based. UTF-16 is its documented XML encoding.
    with tempfile.TemporaryDirectory(prefix="opencode-stats-task-") as folder:
        xml_path = Path(folder) / "task.xml"
        xml_path.write_text(xml_text, encoding="utf-16")
        result = runner(
            ["schtasks.exe", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
            check=False, capture_output=True, text=True,
        )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Task installation failed.")


def remove_task(*, runner=subprocess.run, platform: str | None = None) -> None:
    """Remove the current user's watchdog task; a missing task is harmless."""
    if (platform or os.name) != "nt":
        raise OSError("Windows Task Scheduler is only available on Windows.")
    result = runner(
        ["schtasks.exe", "/Delete", "/TN", TASK_NAME, "/F"],
        check=False, capture_output=True, text=True,
    )
    if result.returncode and "cannot find" not in (result.stderr + result.stdout).lower():
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Task removal failed.")


def service_answers(*, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                    opener=None, timeout: float = PROBE_TIMEOUT) -> bool:
    """Return true only when OpenCode Stats answers its own local status endpoint."""
    try:
        context = ssl.create_default_context()
        configured_cert = os.environ.get("OPENCODE_STATS_TLS_CERT")
        ca_file = (Path(configured_cert).parent if configured_cert else
                   Path(__file__).resolve().parents[1] / ".tls") / "ca.crt"
        if ca_file.is_file():
            context.load_verify_locations(cafile=str(ca_file))
        opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=context)).open
        address = f"[{host}]" if ":" in host else host
        with opener(f"https://{address}:{port}/api/status", timeout=timeout) as response:
            import json
            payload = json.loads(response.read(16_384).decode("utf-8"))
            return isinstance(payload, dict) and isinstance(payload.get("setup"), bool) and isinstance(payload.get("version"), str)
    except (OSError, urllib.error.URLError, ValueError):
        return False


def ensure_running(root: Path, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                   probe=service_answers, popen=subprocess.Popen,
                   python: str | None = None) -> bool:
    """Start run.py if the local service does not answer; return whether started."""
    if probe(host=host, port=port):
        return False
    root = root.resolve()
    kwargs = {"cwd": str(root), "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    popen([python or sys.executable, str(root / "run.py")], **kwargs)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--install", action="store_true")
    actions.add_argument("--remove", action="store_true")
    actions.add_argument("--watch", action="store_true")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    if args.install:
        install_task(args.root)
    elif args.remove:
        remove_task()
    else:
        sys.path.insert(0, str(args.root.resolve()))
        from site_access import effective_site_access
        data_dir = Path(os.environ.get("OPENCODE_STATS_DATA") or args.root / "data")
        bind = effective_site_access(data_dir)
        ensure_running(args.root, host=DEFAULT_HOST if bind["host"] == "0.0.0.0" else bind["host"],
                       port=bind["port"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
