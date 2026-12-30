import http.client
import os
from pathlib import Path
import socket
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from llama_server_supervisor import SupervisorClient
from scripts.apply_update import process_running
from scripts.create_tls import create_tls
from scripts import windows_autostart
from tls_manager import server_credentials


ROOT = Path(__file__).resolve().parents[1]


def stop_test_supervisor(data_dir):
    data_dir = Path(data_dir)
    try:
        secret = (data_dir / "secret.key").read_bytes()
        client = SupervisorClient(data_dir, secret, launch=False)
    except (OSError, RuntimeError):
        return
    pid = client._call("ping")["pid"]
    client.shutdown()
    deadline = time.monotonic() + 3
    while process_running(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    if process_running(pid):
        raise AssertionError("Test LLM supervisor did not stop cleanly")


class TLSIntegrationTests(unittest.TestCase):
    def test_fresh_installations_have_distinct_ca_and_server_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            first = Path(temp) / "first" / ".tls"
            second = Path(temp) / "second" / ".tls"
            create_tls(first, "192.168.196.81")
            create_tls(second, "192.168.196.81")
            for name in ("ca.crt", "server.crt", "ca.key", "server.key"):
                self.assertNotEqual((first / name).read_bytes(), (second / name).read_bytes())
            first_ca = x509.load_pem_x509_certificate((first / "ca.crt").read_bytes())
            second_ca = x509.load_pem_x509_certificate((second / "ca.crt").read_bytes())
            self.assertNotEqual(first_ca.subject, second_ca.subject)
            self.assertNotEqual(first_ca.serial_number, second_ca.serial_number)
            self.assertNotEqual(first_ca.fingerprint(hashes.SHA256()),
                                second_ca.fingerprint(hashes.SHA256()))
            self.assertNotEqual((first / "ca.key").read_bytes(),
                                (first / "server.key").read_bytes())

    def test_generated_credentials_are_reused_and_partial_files_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            tls = Path(temp) / "tls"
            cert, key = server_credentials(tls, "127.0.0.1")
            first = Path(cert).read_bytes()
            self.assertEqual((cert, key), server_credentials(tls, "127.0.0.1"))
            self.assertEqual(first, Path(cert).read_bytes())
            Path(key).unlink()
            with self.assertRaisesRegex(ValueError, "Incomplete TLS"):
                server_credentials(tls, "127.0.0.1")
            self.assertEqual(first, Path(cert).read_bytes())
            with self.assertRaises(ValueError):
                server_credentials(tls, "127.0.0.1", certfile="custom")
            self.assertEqual(("custom", "key"), server_credentials(tls, "127.0.0.1", "custom", "key"))

    def test_default_server_generates_and_serves_https(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copy(ROOT / "run.py", root / "run.py")
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            env = os.environ.copy()
            env.pop("OPENCODE_STATS_TLS_CERT", None)
            env.pop("OPENCODE_STATS_TLS_KEY", None)
            env.update(OPENCODE_STATS_HOST="127.0.0.1", OPENCODE_STATS_PORT=str(port),
                       OPENCODE_STATS_DATA=str(root / "app"),
                       PYTHONPATH=str(ROOT))
            proc = subprocess.Popen([sys.executable, str(root / "run.py")], cwd=root, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if proc.poll() is not None:
                            self.fail("Default HTTPS server exited during startup")
                        time.sleep(0.05)
                else:
                    self.fail("Default HTTPS server did not start")
                ca_path = root / ".tls" / "ca.crt"
                for _ in range(100):
                    if ca_path.is_file():
                        break
                    if proc.poll() is not None:
                        self.fail("Default HTTPS server exited before TLS credentials were ready")
                    time.sleep(0.05)
                else:
                    self.fail("Default HTTPS server TLS credentials were not created")
                context = ssl.create_default_context(cafile=str(ca_path))
                conn = http.client.HTTPSConnection("localhost", port, context=context, timeout=5)
                conn.request("GET", "/api/status")
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
                with patch.object(windows_autostart, "__file__", str(root / "scripts" / "windows_autostart.py")):
                    self.assertTrue(windows_autostart.service_answers(port=port))
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                stop_test_supervisor(root / "app")

    def test_https_trust_and_setup_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            tls = Path(temp) / "tls"
            create_tls(tls, "127.0.0.1")
            with self.assertRaises(FileExistsError):
                create_tls(tls, "127.0.0.1")
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            env = os.environ.copy()
            env.update(OPENCODE_STATS_HOST="127.0.0.1", OPENCODE_STATS_PORT=str(port),
                       OPENCODE_STATS_DATA=str(Path(temp) / "app"),
                       OPENCODE_STATS_TLS_CERT=str(tls / "server.crt"),
                       OPENCODE_STATS_TLS_KEY=str(tls / "server.key"))
            proc = subprocess.Popen([sys.executable, str(ROOT / "run.py")], cwd=ROOT, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if proc.poll() is not None:
                            self.fail("HTTPS server exited during startup")
                        time.sleep(0.05)
                else:
                    self.fail("HTTPS server did not start")
                context = ssl.create_default_context(cafile=str(tls / "ca.crt"))
                conn = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
                conn.request("GET", "/api/status")
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
                with self.assertRaises(ssl.SSLCertVerificationError):
                    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", "/api/status")
                with self.assertRaises(ssl.SSLCertVerificationError):
                    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                        context.wrap_socket(raw, server_hostname="wrong.example")
                # A second loopback address is deliberately not allowed by the
                # application's exact local-owner setup boundary.
                conn = http.client.HTTPSConnection(
                    "127.0.0.1", port, context=context, timeout=5,
                    source_address=("127.0.0.2", 0))
                conn.request("POST", "/api/setup", body="{}",
                             headers={"Content-Type": "application/json",
                                      "X-Forwarded-For": "127.0.0.1"})
                self.assertEqual(conn.getresponse().status, 403)
                conn.close()
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                stop_test_supervisor(Path(temp) / "app")


if __name__ == "__main__":
    unittest.main()
