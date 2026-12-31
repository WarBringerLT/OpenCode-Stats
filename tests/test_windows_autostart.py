"""Tests for the Windows Task Scheduler watchdog without touching the OS task service."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

from scripts import windows_autostart as autostart


class WindowsAutostartTests(unittest.TestCase):
    def test_task_xml_repetition_and_escapes_install_paths(self):
        with tempfile.TemporaryDirectory(prefix="stats & test ") as folder:
            root = Path(folder)
            xml = autostart._task_xml(root, r"C:\Python & Tools\python.exe")
            parsed = ET.fromstring(xml)
            namespace = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
            self.assertEqual(parsed.findtext(".//t:Interval", namespaces=namespace), "PT5M")
            self.assertEqual(parsed.findtext(".//t:LogonTrigger/t:Repetition/t:StopAtDurationEnd", namespaces=namespace), "false")
            self.assertEqual(parsed.findtext(".//t:Command", namespaces=namespace), r"C:\Python & Tools\python.exe")
            self.assertIn(str(root), parsed.findtext(".//t:Arguments", namespaces=namespace))
            self.assertEqual(parsed.findtext(".//t:LogonTrigger/t:UserId", namespaces=namespace), autostart.getpass.getuser())
            self.assertEqual(parsed.findtext(".//t:Principal/t:UserId", namespaces=namespace), autostart.getpass.getuser())
            self.assertEqual(parsed.findtext(".//t:RunLevel", namespaces=namespace), "LeastPrivilege")

    def test_install_uses_argv_and_xml_file_and_rejects_non_windows(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        with tempfile.TemporaryDirectory() as folder:
            autostart.install_task(Path(folder), python="python path", runner=runner, platform="nt")
        argv = runner.call_args.args[0]
        self.assertEqual(argv[:5], ["schtasks.exe", "/Create", "/TN", autostart.TASK_NAME, "/XML"])
        self.assertEqual(argv[-1], "/F")
        self.assertFalse(runner.call_args.kwargs.get("shell", False))
        with self.assertRaises(OSError):
            autostart.install_task(Path("."), runner=runner, platform="posix")

    def test_remove_task_and_missing_task_are_safe(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        autostart.remove_task(runner=runner, platform="nt")
        self.assertEqual(runner.call_args.args[0], ["schtasks.exe", "/Delete", "/TN", autostart.TASK_NAME, "/F"])
        runner.return_value = subprocess.CompletedProcess([], 1, "", "ERROR: cannot find the file")
        autostart.remove_task(runner=runner, platform="nt")

    def test_watch_starts_only_when_probe_fails(self):
        root = Path("C:/OpenCode Stats")
        probe = Mock(return_value=True)
        popen = Mock()
        self.assertFalse(autostart.ensure_running(root, probe=probe, popen=popen))
        popen.assert_not_called()
        probe.return_value = False
        self.assertTrue(autostart.ensure_running(root, probe=probe, popen=popen, python="python.exe"))
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["python.exe", str(root.resolve() / "run.py")])
        self.assertEqual(kwargs["cwd"], str(root.resolve()))
        self.assertFalse(kwargs.get("shell", False))

    def test_probe_treats_http_response_as_running_and_errors_as_down(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'{"setup":true,"version":"1.0.0"}'
        opener = Mock(return_value=Response())
        self.assertTrue(autostart.service_answers(opener=opener))
        opener.assert_called_once_with("https://127.0.0.1:8787/api/status", timeout=2)
        opener.side_effect = OSError("not listening")
        self.assertFalse(autostart.service_answers(opener=opener))


if __name__ == "__main__":
    unittest.main()
