"""Private synthetic fixtures: no real OpenCode data is copied into tests."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes, serialization

from analytics import read_day, read_stats
from app import create_app, validate_endpoint
from recovery import stage_recovery


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "synthetic.db"
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT, title TEXT, "
                       "time_created INTEGER, tokens_input INTEGER, tokens_output INTEGER, "
                       "tokens_reasoning INTEGER, tokens_cache_read INTEGER, tokens_cache_write INTEGER)")
            db.execute("CREATE TABLE session_message (type TEXT, data TEXT, time_created INTEGER)")
            db.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                       ("one", "/work/Example", "A test", now, 123, 45, 2, 999, 0))
            db.execute("INSERT INTO session_message VALUES (?,?,?)",
                       ("user", '{"text":"Hello world!"}', now))
            db.execute("INSERT INTO session_message VALUES (?,?,?)",
                       ("assistant", '{"model":{"providerID":"test","modelID":"small"},'
                        '"tokens":{"input":123,"output":45}}', now))
        self.app = create_app(self.folder / "app", enable_monitor=False)
        self.app.testing = True
        self.client = self.app.test_client()

    def credentials(self, challenge, username="owner", password="very long test password"):
        username_hash = hashlib.sha256(unb64(challenge["username_salt"]) + username.encode()).hexdigest()
        verifier = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                       unb64(challenge["password_salt"]), challenge["iterations"])
        key = ec.generate_private_key(ec.SECP256R1())
        public = b64(key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
        message = f"{challenge['nonce']}:{username_hash}:{public}".encode()
        der = key.sign(message, ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(der)
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return {"nonce": challenge["nonce"], "username_hash": username_hash,
                "public_key": public, "signature": b64(signature),
                "proof": b64(hmac.digest(verifier, message, "sha256")),
                "verifier": b64(verifier)}

    def challenge(self):
        response = self.client.post("/api/challenge", json={})
        self.assertEqual(response.status_code, 200)
        return response.json

    def setup(self):
        body = self.credentials(self.challenge())
        response = self.client.post("/api/setup", json=body)
        self.assertEqual(response.status_code, 200, response.json)
        return response.json["token"], body

    def test_analytics(self):
        result = read_stats(str(self.source))
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["tokens"]["tokens_cache_read"], 999)
        self.assertEqual(result["messages"]["user"], 1)
        self.assertEqual(result["user_chars"], 12)
        self.assertEqual(result["models"][0]["name"], "test/small")
        self.assertEqual(result["projects"][0]["name"], "Example")
        self.assertEqual(len(result["calendar"]), 365)
        self.assertEqual(result["insights"]["recent_sessions"], 1)
        day = read_day(str(self.source), datetime.now(timezone.utc).date().isoformat())
        self.assertEqual(day["sessions"][0]["title"], "A test")
        self.assertEqual(day["session_count"], 1)
        self.assertEqual(day["messages"], {"assistant": 1, "user": 1})
        with closing(sqlite3.connect(self.source)) as db:
            self.assertEqual(db.execute("SELECT tokens_input FROM session_v2").fetchone()[0], 123)

    def test_setup_login_replay_and_isolated_tokens(self):
        self.assertEqual(self.client.get("/api/stats").status_code, 401)
        first, setup_body = self.setup()
        self.assertEqual(self.client.post("/api/setup", json=setup_body).status_code, 409)
        self.assertEqual(self.client.get("/api/stats", headers={"Authorization":"Bearer "+first}).status_code, 200)
        challenge = self.challenge()
        credentials = self.credentials(challenge)
        credentials.pop("verifier")
        login = self.client.post("/api/login", json=credentials)
        self.assertEqual(login.status_code, 200, login.json)
        second = login.json["token"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.client.post("/api/login", json=credentials).status_code, 401)
        self.assertEqual(self.client.get("/api/config", headers={"Authorization":"Bearer "+second}).status_code, 200)
        self.client.post("/api/logout", json={}, headers={"Authorization":"Bearer "+second})
        self.assertEqual(self.client.get("/api/config", headers={"Authorization":"Bearer "+second}).status_code, 401)
        self.assertEqual(self.client.get("/api/config", headers={"Authorization":"Bearer "+first}).status_code, 200)

    def test_settings_encrypted_and_unsafe_probes_refused(self):
        token, _ = self.setup()
        headers = {"Authorization":"Bearer "+token}
        payload = {"database":str(self.source),
                   "servers":[{"name":"Local llama","url":"http://127.0.0.1:11434"}]}
        response = self.client.put("/api/config", json=payload, headers=headers)
        self.assertEqual(response.status_code, 200, response.json)
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(b"Local llama", raw)
        self.assertNotIn(str(self.source).encode(), raw)
        self.assertEqual(self.client.get("/api/config", headers=headers).json, payload)
        payload["servers"][0]["url"] = "http://8.8.8.8"
        self.assertEqual(self.client.put("/api/config", json=payload, headers=headers).status_code, 400)
        self.assertEqual(self.client.put("/api/config", json=payload, headers={
            **headers, "Origin":"https://attacker.invalid"}).status_code, 403)

    def test_endpoint_restrictions(self):
        for value in ("http://example.com", "http://8.8.8.8", "http://127.0.0.1/private",
                      "http://user:pass@127.0.0.1", "file:///etc/passwd", "http://127.0.0.1:bad"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_endpoint(value)
        self.assertEqual(validate_endpoint("http://192.168.1.7:8080/health"),
                         "http://192.168.1.7:8080/health")

    def test_probe_history_and_config_preservation(self):
        token, _ = self.setup()
        headers = {"Authorization": "Bearer " + token}
        url = "http://127.0.0.1:11434"
        payload = {"database": str(self.source), "servers": [{"name": "LLM", "url": url}]}
        self.assertEqual(self.client.put("/api/config", json=payload, headers=headers).status_code, 200)
        with patch("app.probe", side_effect=[
            {"healthy": True, "status": 200, "latency_ms": 18},
            {"healthy": False, "status": 503, "latency_ms": 63},
            {"healthy": False, "status": None, "latency_ms": 2500, "error": "URLError"},
        ]) as mocked:
            for expected in ("healthy", "http", "offline"):
                result = self.client.post("/api/servers/check", json={}, headers=headers)
                self.assertEqual(result.status_code, 200, result.json)
                self.assertEqual(len(result.json[0]["history"]), mocked.call_count)
                self.assertEqual(result.json[0]["history"][-1]["status"],
                                 200 if expected == "healthy" else 503 if expected == "http" else None)
            self.assertEqual(self.client.get("/api/servers", headers=headers).json[0]["history"][0]["latency_ms"], 18)
            self.assertEqual(mocked.call_count, 3)  # history read does not re-probe
        self.assertEqual(self.client.put("/api/config", json=payload, headers=headers).status_code, 200)
        self.assertEqual(len(self.client.get("/api/servers", headers=headers).json[0]["history"]), 3)
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(b"11434", raw)

    def test_local_recovery_rekeys_and_preserves_settings(self):
        original, _ = self.setup()
        headers = {"Authorization": "Bearer " + original}
        payload = {"database": str(self.source), "servers": [{"name": "kept", "url": "http://127.0.0.1:8080"}]}
        self.client.put("/api/config", json=payload, headers=headers)
        code_file = stage_recovery(self.folder / "app")
        code = code_file.read_text().strip()
        # A restart revokes prior in-memory tokens.
        app = create_app(self.folder / "app", enable_monitor=False)
        app.testing = True
        client = app.test_client()
        self.assertTrue(client.get("/api/status").json["recovery"])
        self.assertEqual(client.get("/api/config", headers=headers).status_code, 401)
        attempt = self.credentials(client.post("/api/challenge", json={}).json, "new-owner", "new long password here")
        attempt["recovery_code"] = "incorrect"
        self.assertEqual(client.post("/api/setup", json=attempt).status_code, 400)
        attempt = self.credentials(client.post("/api/challenge", json={}).json, "new-owner", "new long password here")
        attempt["recovery_code"] = code
        response = client.post("/api/setup", json=attempt)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertFalse(code_file.exists())
        self.assertEqual(client.get("/api/config", headers={
            "Authorization": "Bearer " + response.json["token"]}).json, payload)
        self.assertFalse(client.get("/api/status").json["recovery"])


if __name__ == "__main__":
    unittest.main()
