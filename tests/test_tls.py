import http.client
from contextlib import closing
import hmac
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
import secrets
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import create_app
from llama_server_supervisor import SupervisorClient
from scripts.apply_update import process_running
from scripts.create_tls import create_tls
from site_access import CONFIG_AAD, effective_site_access, interface_addresses, read_site_access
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
    def test_interface_choices_include_connected_vpn_and_exclude_down_adapters(self):
        inet = lambda value: SimpleNamespace(family=socket.AF_INET, address=value)
        with patch("site_access.psutil.net_if_addrs", return_value={
            "Loopback": [inet("127.0.0.1")],
            "Tailscale": [inet("100.75.12.3")],
            "Wi-Fi": [inet("192.168.2.10")],
            "Offline": [inet("10.9.8.7")],
        }), patch("site_access.psutil.net_if_stats", return_value={
            name: SimpleNamespace(isup=name != "Offline")
            for name in ("Loopback", "Tailscale", "Wi-Fi", "Offline")
        }):
            options = interface_addresses()
        self.assertEqual([item["host"] for item in options],
                         ["127.0.0.1", "100.75.12.3", "192.168.2.10", "0.0.0.0"])
        self.assertIn("Tailscale", options[1]["label"])

    def test_launch_uses_saved_encrypted_port_without_environment_override(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copy(ROOT / "run.py", root / "run.py")
            data = root / "app"
            create_app(data, enable_monitor=False)
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            secret = (data / "secret.key").read_bytes()
            verifier = secrets.token_bytes(32)
            key = hmac.digest(secret, b"config:" + verifier, "sha256")
            iv = secrets.token_bytes(12)
            config = {"database": "not-used.db", "servers": [],
                      "site_access": {"host": "127.0.0.1", "port": port}}
            encrypted = AESGCM(key).encrypt(iv, json.dumps(config).encode(), CONFIG_AAD)
            with closing(sqlite3.connect(data / "stats.sqlite3")) as db, db:
                db.execute("INSERT INTO account VALUES (1,?,?,?,?)",
                           ("test", "salt", "salt", verifier))
                db.execute("INSERT INTO encrypted_config VALUES (1,?,?)", (iv, encrypted))
            env = os.environ.copy()
            env.pop("OPENCODE_STATS_HOST", None)
            env.pop("OPENCODE_STATS_PORT", None)
            env.update(OPENCODE_STATS_DATA=str(data), PYTHONPATH=str(ROOT))
            proc = subprocess.Popen([sys.executable, str(root / "run.py")], cwd=root,
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if proc.poll() is not None:
                            self.fail("Server exited before binding the saved port")
                        time.sleep(0.05)
                else:
                    self.fail("Server did not bind the saved port")
                context = ssl.create_default_context(cafile=str(root / ".tls" / "ca.crt"))
                conn = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
                conn.request("GET", "/api/status")
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                stop_test_supervisor(data)

    def test_site_access_defaults_and_environment_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(read_site_access(root), {"host": "127.0.0.1", "port": 8787})
            with patch.dict(os.environ, {"OPENCODE_STATS_HOST": "0.0.0.0",
                                         "OPENCODE_STATS_PORT": "9091"}):
                self.assertEqual(effective_site_access(root),
                                 {"host": "0.0.0.0", "port": 9091})
            with patch.dict(os.environ, {"OPENCODE_STATS_HOST": "::1",
                                         "OPENCODE_STATS_PORT": "9091"}):
                self.assertEqual(effective_site_access(root),
                                 {"host": "::1", "port": 9091})
            with patch.dict(os.environ, {"OPENCODE_STATS_HOST": "not-an-ip",
                                         "OPENCODE_STATS_PORT": "9091"}):
                with self.assertRaisesRegex(ValueError, "Invalid OPENCODE_STATS_HOST"):
                    effective_site_access(root)

    def test_generated_leaf_reissues_for_new_ip_without_rotating_ca(self):
        with tempfile.TemporaryDirectory() as temp:
            tls = Path(temp) / "tls"
            create_tls(tls, "127.0.0.1")
            ca_before = (tls / "ca.crt").read_bytes()
            ca_key_before = (tls / "ca.key").read_bytes()
            server_key_before = (tls / "server.key").read_bytes()
            initial_leaf = (tls / "server.crt").read_bytes()
            server_credentials(tls, "10.13.2.9")
            leaf = (tls / "server.crt").read_bytes()
            self.assertNotEqual(initial_leaf, leaf)
            self.assertEqual((tls / "ca.crt").read_bytes(), ca_before)
            self.assertEqual((tls / "ca.key").read_bytes(), ca_key_before)
            self.assertEqual((tls / "server.key").read_bytes(), server_key_before)
            cert = x509.load_pem_x509_certificate(leaf)
            ca = x509.load_pem_x509_certificate(ca_before)
            self.assertIn("10.13.2.9", [str(ip) for ip in cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)])
            ca.public_key().verify(cert.signature, cert.tbs_certificate_bytes,
                                   ec.ECDSA(cert.signature_hash_algorithm))
            server_credentials(tls, "10.13.2.9")
            self.assertEqual((tls / "server.crt").read_bytes(), leaf)
            interfaces = [{"host": "127.0.0.1"}, {"host": "10.13.2.9"},
                          {"host": "192.168.33.5"}, {"host": "0.0.0.0"}]
            with patch("tls_manager.interface_addresses", return_value=interfaces):
                server_credentials(tls, "0.0.0.0")
            all_leaf = x509.load_pem_x509_certificate((tls / "server.crt").read_bytes())
            sans = [str(ip) for ip in all_leaf.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)]
            self.assertIn("192.168.33.5", sans)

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

    def test_custom_certificate_coverage_warning_is_advisory_and_never_rewrites(self):
        with tempfile.TemporaryDirectory() as temp:
            tls = Path(temp) / "tls"
            create_tls(tls, "192.168.0.102")
            certfile, keyfile = str(tls / "server.crt"), str(tls / "server.key")
            before = (tls / "server.crt").read_bytes()
            interfaces = [{"host": "127.0.0.1"}, {"host": "192.168.0.102"},
                          {"host": "192.168.196.81"}, {"host": "0.0.0.0"}]
            with patch("tls_manager.interface_addresses", return_value=interfaces):
                with patch("sys.stderr", new_callable=io.StringIO) as err:
                    self.assertEqual(server_credentials(tls, "0.0.0.0", certfile, keyfile),
                                     (certfile, keyfile))
                    warning = err.getvalue()
            self.assertIn("192.168.196.81", warning)
            self.assertEqual((tls / "server.crt").read_bytes(), before)
            covered = [{"host": "127.0.0.1"}, {"host": "192.168.0.102"}, {"host": "0.0.0.0"}]
            with patch("tls_manager.interface_addresses", return_value=covered):
                with patch("sys.stderr", new_callable=io.StringIO) as err:
                    server_credentials(tls, "0.0.0.0", certfile, keyfile)
                    self.assertEqual(err.getvalue(), "")
            # A specific uncovered bind address also warns; missing files stay quiet.
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                server_credentials(tls, "10.9.8.7", certfile, keyfile)
                self.assertIn("10.9.8.7", err.getvalue())
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(server_credentials(tls, "127.0.0.1", "missing.crt", "missing.key"),
                                 ("missing.crt", "missing.key"))
                self.assertEqual(err.getvalue(), "")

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
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if proc.poll() is not None:
                            output = proc.communicate(timeout=5)[0].decode("utf-8", errors="replace")
                            self.fail(f"HTTPS server exited during startup:\n{output}")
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
                proc.communicate(timeout=10)
                stop_test_supervisor(Path(temp) / "app")


if __name__ == "__main__":
    unittest.main()
