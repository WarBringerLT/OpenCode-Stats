import http.client
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest

from scripts.create_tls import create_tls


ROOT = Path(__file__).resolve().parents[1]


class TLSIntegrationTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
