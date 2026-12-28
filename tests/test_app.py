"""Private synthetic fixtures: no real OpenCode data is copied into tests."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from analytics import read_day, read_stats
from app import create_app, validate_endpoint
from recovery import stage_recovery


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


class SessionClient:
    """Mirrors one browser tab: derives the per-session AES-256-GCM key from the
    login exchange and seals/unseals every /api payload as an envelope."""

    def __init__(self, client, token, enc_private, enc_pub):
        self.client = client
        self.token = token
        self.enc_pub = enc_pub
        server_public = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), b"\x04" + unb64(enc_pub["x"]) + unb64(enc_pub["y"]))
        shared = enc_private.exchange(ec.ECDH(), server_public)
        self.key = HKDF(algorithm=hashes.SHA256(), length=32,
                        salt=b"opencode-stats-salt-v1",
                        info=b"opencode-stats-session-v1:" + token.encode()).derive(shared)

    def _headers(self):
        return {"Authorization": "Bearer " + self.token}

    def _aad(self, method, path):
        return f"{self.token}:{method}:{path}".encode()

    def seal(self, method, path, payload):
        iv = secrets.token_bytes(12)
        ct = AESGCM(self.key).encrypt(iv, json.dumps(payload).encode(), self._aad(method, path))
        return {"enc": 1, "iv": b64(iv), "ct": b64(ct)}

    def unseal(self, method, path, body):
        plaintext = AESGCM(self.key).decrypt(unb64(body["iv"]), unb64(body["ct"]),
                                             self._aad(method, path))
        return json.loads(plaintext)

    def raw(self, method, path, payload=None, body=None):
        kwargs = {"headers": self._headers()}
        if body is not None:
            kwargs["json"] = body
        elif method != "GET":
            kwargs["json"] = self.seal(method, path, {} if payload is None else payload)
        return self.client.open(path, method=method, **kwargs)

    def request(self, method, path, payload=None):
        response = self.raw(method, path, payload)
        if response.mimetype != "application/json":
            return response.status_code, None
        try:
            body = response.get_json()
            if isinstance(body, dict) and body.get("enc") == 1:
                return response.status_code, self.unseal(method, path, body)
            return response.status_code, body
        except Exception:
            return response.status_code, None

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, payload=None):
        return self.request("POST", path, payload)

    def put(self, path, payload=None):
        return self.request("PUT", path, payload)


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
                        '"tokens":{"input":123,"output":45,"cache":{"read":777,"write":0}}}', now))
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
        enc_private = ec.generate_private_key(ec.SECP256R1())
        enc_key = b64(enc_private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        message = f"{challenge['nonce']}:{username_hash}:{public}:{enc_key}".encode()
        der = key.sign(message, ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(der)
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return ({"nonce": challenge["nonce"], "username_hash": username_hash,
                 "public_key": public, "enc_key": enc_key, "signature": b64(signature),
                 "proof": b64(hmac.digest(verifier, message, "sha256")),
                 "verifier": b64(verifier)}, enc_private)

    def challenge(self):
        response = self.client.post("/api/challenge", json={})
        self.assertEqual(response.status_code, 200)
        return response.json

    def setup(self):
        body, enc_private = self.credentials(self.challenge())
        response = self.client.post("/api/setup", json=body)
        self.assertEqual(response.status_code, 200, response.json)
        session = SessionClient(self.client, response.json["token"], enc_private, response.json["enc_pub"])
        return session, body

    def login(self, username="owner", password="very long test password"):
        body, enc_private = self.credentials(self.challenge(), username, password)
        response = self.client.post("/api/login", json=body)
        self.assertEqual(response.status_code, 200, response.json)
        return SessionClient(self.client, response.json["token"], enc_private, response.json["enc_pub"])

    def test_analytics(self):
        result = read_stats(str(self.source))
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["tokens"]["tokens_cache_read"], 999)
        self.assertEqual(result["messages"]["user"], 1)
        self.assertEqual(result["user_chars"], 12)
        self.assertEqual(result["daily"][0]["cache"], 777)
        self.assertEqual(result["daily"][0]["input"], 123)
        self.assertEqual(result["daily"][0]["output"], 45)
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
        self.assertEqual(first.get("/api/stats")[0], 200)
        challenge = self.challenge()
        credentials, enc_private = self.credentials(challenge)
        credentials.pop("verifier")
        login = self.client.post("/api/login", json=credentials)
        self.assertEqual(login.status_code, 200, login.json)
        second = SessionClient(self.client, login.json["token"], enc_private, login.json["enc_pub"])
        self.assertNotEqual(first.token, second.token)
        self.assertEqual(self.client.post("/api/login", json=credentials).status_code, 401)
        self.assertEqual(second.get("/api/config")[0], 200)
        second.post("/api/logout")
        self.assertEqual(second.get("/api/config")[0], 401)
        self.assertEqual(first.get("/api/config")[0], 200)

    def test_session_encryption_envelopes_and_fail_closed(self):
        session = self.setup()[0]
        # Handshake endpoints stay plaintext; the key exchange happens inside them.
        self.assertNotIn("enc", self.client.get("/api/status").json)
        self.assertNotIn("enc", self.challenge())
        # Authenticated JSON responses are sealed envelopes, never plaintext.
        raw = session.raw("GET", "/api/config")
        envelope = raw.get_json()
        self.assertEqual(envelope["enc"], 1)
        self.assertEqual(set(envelope), {"enc", "iv", "ct"})
        self.assertNotIn(str(self.source).encode(), raw.data)
        self.assertNotIn(b"refresh_interval", raw.data)
        status, decrypted = session.get("/api/config")
        self.assertEqual((status, decrypted["refresh_interval"]), (200, 60))
        # A plaintext request body is refused before parsing (fail closed); the
        # error itself is sealed because the session key is valid.
        response = self.client.put("/api/config",
                                   json={"database": str(self.source), "servers": []},
                                   headers={"Authorization": "Bearer " + session.token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", session.unseal("PUT", "/api/config", response.get_json()))
        # Tampered ciphertext breaks the GCM tag.
        sealed = session.seal("PUT", "/api/config", {"database": str(self.source), "servers": []})
        cipher = unb64(sealed["ct"])
        sealed["ct"] = b64(bytes([cipher[0] ^ 0xFF]) + cipher[1:])
        self.assertEqual(session.raw("PUT", "/api/config", body=sealed).status_code, 400)
        # The sealed round trip still works afterwards.
        self.assertEqual(session.put("/api/config", {"database": str(self.source), "servers": []})[0], 200)

    def test_session_encryption_isolated_per_login(self):
        first = self.setup()[0]
        second = self.login()
        # Every login regenerates the server-side ephemeral key pair.
        self.assertNotEqual(first.enc_pub, second.enc_pub)
        # A sealed body from one session is refused by the other (token-bound AAD + key).
        sealed = first.seal("PUT", "/api/config", {"database": str(self.source), "servers": []})
        self.assertEqual(second.raw("PUT", "/api/config", body=sealed).status_code, 400)
        self.assertEqual(first.get("/api/config")[0], 200)
        # Logging out destroys that session's key; the other session is unaffected.
        second.post("/api/logout")
        self.assertEqual(second.get("/api/config")[0], 401)
        self.assertEqual(first.get("/api/config")[0], 200)

    def test_settings_encrypted_and_unsafe_probes_refused(self):
        session = self.setup()[0]
        payload = {"database": str(self.source),
                   "servers": [{"name": "Local llama", "url": "http://127.0.0.1:11434"}]}
        status, body = session.put("/api/config", payload)
        self.assertEqual(status, 200, body)
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(b"Local llama", raw)
        self.assertNotIn(str(self.source).encode(), raw)
        self.assertEqual(session.get("/api/config")[1],
                         {**payload, "refresh_interval": 60})
        payload["servers"][0]["url"] = "http://8.8.8.8"
        self.assertEqual(session.put("/api/config", payload)[0], 400)
        self.assertEqual(self.client.put("/api/config", json=payload, headers={
            "Authorization": "Bearer " + session.token,
            "Origin": "https://attacker.invalid"}).status_code, 403)

    def test_endpoint_restrictions(self):
        for value in ("http://example.com", "http://8.8.8.8", "http://127.0.0.1/private",
                      "http://user:pass@127.0.0.1", "file:///etc/passwd", "http://127.0.0.1:bad"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_endpoint(value)
        self.assertEqual(validate_endpoint("http://192.168.1.7:8080/health"),
                         "http://192.168.1.7:8080/health")

    def test_probe_history_and_config_preservation(self):
        session = self.setup()[0]
        url = "http://127.0.0.1:11434"
        payload = {"database": str(self.source), "servers": [{"name": "LLM", "url": url}]}
        self.assertEqual(session.put("/api/config", payload)[0], 200)
        with patch("app.probe", side_effect=[
            {"healthy": True, "status": 200, "latency_ms": 18},
            {"healthy": False, "status": 503, "latency_ms": 63},
            {"healthy": False, "status": None, "latency_ms": 2500, "error": "URLError"},
        ]) as mocked:
            for expected in ("healthy", "http", "offline"):
                status, body = session.post("/api/servers/check")
                self.assertEqual(status, 200, body)
                self.assertEqual(len(body[0]["history"]), mocked.call_count)
                self.assertEqual(body[0]["history"][-1]["status"],
                                 200 if expected == "healthy" else 503 if expected == "http" else None)
            status, body = session.get("/api/servers")
            self.assertEqual(body[0]["history"][0]["latency_ms"], 18)
            self.assertEqual(mocked.call_count, 3)  # history read does not re-probe
        self.assertEqual(session.put("/api/config", payload)[0], 200)
        self.assertEqual(len(session.get("/api/servers")[1][0]["history"]), 3)
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(b"11434", raw)

    def test_local_recovery_rekeys_and_preserves_settings(self):
        original = self.setup()[0]
        payload = {"database": str(self.source), "servers": [{"name": "kept", "url": "http://127.0.0.1:8080"}]}
        original.put("/api/config", payload)
        code_file = stage_recovery(self.folder / "app")
        code = code_file.read_text().strip()
        # A restart revokes prior in-memory tokens.
        app = create_app(self.folder / "app", enable_monitor=False)
        app.testing = True
        client = app.test_client()
        self.assertTrue(client.get("/api/status").json["recovery"])
        self.assertEqual(client.get("/api/config", headers={
            "Authorization": "Bearer " + original.token}).status_code, 401)
        attempt, enc_private = self.credentials(client.post("/api/challenge", json={}).json,
                                                "new-owner", "new long password here")
        attempt["recovery_code"] = "incorrect"
        self.assertEqual(client.post("/api/setup", json=attempt).status_code, 400)
        attempt, enc_private = self.credentials(client.post("/api/challenge", json={}).json,
                                                "new-owner", "new long password here")
        attempt["recovery_code"] = code
        response = client.post("/api/setup", json=attempt)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertFalse(code_file.exists())
        recovered = SessionClient(client, response.json["token"], enc_private, response.json["enc_pub"])
        self.assertEqual(recovered.get("/api/config")[1], {**payload, "refresh_interval": 60})
        self.assertFalse(client.get("/api/status").json["recovery"])

    def test_stats_fingerprint_requires_auth_and_detects_changes(self):
        self.assertEqual(self.client.get("/api/stats/fingerprint").status_code, 401)
        session = self.setup()[0]
        payload = {"database": str(self.source), "servers": [], "refresh_interval": 60}
        self.assertEqual(session.put("/api/config", payload)[0], 200)
        status, first = session.get("/api/stats/fingerprint")
        self.assertEqual(status, 200, first)
        self.assertRegex(first["hash"], r"^[0-9a-f]{64}$")
        status, again = session.get("/api/stats/fingerprint")
        self.assertEqual(again["hash"], first["hash"])
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                       ("two", "/work/Two", "B test", now, 7, 8, 0, 9, 0))
        status, changed = session.get("/api/stats/fingerprint")
        self.assertEqual(status, 200)
        self.assertNotEqual(changed["hash"], first["hash"])
        payload["database"] = str(self.folder / "missing.db")
        session.put("/api/config", payload)
        status, missing = session.get("/api/stats/fingerprint")
        self.assertEqual(status, 422)
        self.assertIn("error", missing)

    def test_refresh_interval_validation_and_persistence(self):
        session = self.setup()[0]
        base = {"database": str(self.source), "servers": []}
        self.assertEqual(session.get("/api/config")[1]["refresh_interval"], 60)
        for bad in (14, 121, 0, "60", 60.5, True, None, -15):
            with self.subTest(bad=bad):
                status, _ = session.put("/api/config", {**base, "refresh_interval": bad})
                self.assertEqual(status, 200 if bad is None else 400)
        self.assertEqual(session.put("/api/config", {**base, "refresh_interval": 90})[0], 200)
        self.assertEqual(session.get("/api/config")[1]["refresh_interval"], 90)
        # An absent field keeps the stored value instead of resetting it.
        self.assertEqual(session.put("/api/config", base)[0], 200)
        self.assertEqual(session.get("/api/config")[1]["refresh_interval"], 90)


if __name__ == "__main__":
    unittest.main()