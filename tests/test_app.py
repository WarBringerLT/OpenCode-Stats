"""Private synthetic fixtures: no real OpenCode data is copied into tests."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from analytics import read_day, read_stats
from app import create_app, kill_all_llama_server_processes, validate_endpoint
from recovery import stage_recovery
from scripts.create_tls import create_tls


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
        self.enc_private = enc_private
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
        # The server binds the AAD to request.path, which excludes the query.
        return f"{self.token}:{method}:{path.split('?', 1)[0]}".encode()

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
        self.provider_config = self.folder / "opencode.json"
        config_patch = patch("app.opencode_config_path", return_value=self.provider_config)
        config_patch.start()
        self.addCleanup(config_patch.stop)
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
        for name in ("install_task", "remove_task"):
            task_patch = patch(f"app.windows_autostart.{name}")
            task_patch.start()
            self.addCleanup(task_patch.stop)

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

    def test_imported_catalog_survives_config_removal_and_restart(self):
        self.provider_config.write_text(json.dumps({"providers": {
            "test": {"name": "Private inference", "settings": {
                "baseURL": "http://127.0.0.1:11434/v1", "apiKey": "never-store-this-secret"},
                "models": {"small": {"name": "Friendly model"}}},
            "cloud": {"settings": {"baseURL": "https://example.com/v1", "apiKey": "also-secret"},
                      "models": {"large": {"name": "Remote model"}}},
        }}), encoding="utf-8")
        session = self.setup()[0]
        self.assertEqual(session.put("/api/config", {"database": str(self.source), "servers": []})[0], 200)
        status, stats = session.get("/api/stats")
        self.assertEqual(status, 200)
        self.assertEqual(stats["models"][0]["label"], "Friendly model")
        self.assertEqual({entry["key"] for entry in stats["catalog"]}, {"test/small", "cloud/large"})
        servers = session.get("/api/servers")[1]
        self.assertEqual(len(servers), 1)
        self.assertEqual(servers[0]["url"], "http://127.0.0.1:11434")
        self.assertEqual(servers[0]["providers"], ["Private inference"])
        self.assertEqual(servers[0]["models"], ["Friendly model"])
        self.assertNotIn("apiKey", json.dumps(stats) + json.dumps(servers))
        first_hash = session.get("/api/stats/fingerprint")[1]["hash"]
        updated = json.loads(self.provider_config.read_text(encoding="utf-8"))
        updated["providers"]["test"]["models"]["small"]["name"] = "Updated label"
        self.provider_config.write_text(json.dumps(updated), encoding="utf-8")
        self.assertNotEqual(session.get("/api/stats/fingerprint")[1]["hash"], first_hash)
        self.assertEqual(session.get("/api/stats")[1]["models"][0]["label"], "Updated label")
        updated["providers"]["test"]["models"]["small"]["name"] = "Friendly model"
        self.provider_config.write_text(json.dumps(updated), encoding="utf-8")
        session.get("/api/stats")
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(b"never-store-this-secret", raw)
        self.assertNotIn(b"Friendly model", raw)
        self.provider_config.unlink()
        restarted = create_app(self.folder / "app", enable_monitor=False)
        restarted.testing = True
        self.client = restarted.test_client()
        resumed = self.login()
        self.assertEqual(resumed.get("/api/stats")[1]["models"][0]["label"], "Friendly model")
        self.assertEqual(resumed.get("/api/servers")[1][0]["models"], ["Friendly model"])
        self.assertEqual(resumed.put("/api/config", {"database": str(self.source),
                                                   "servers": servers[:1]})[0], 200)
        self.assertEqual(resumed.get("/api/stats")[1]["models"][0]["label"], "Friendly model")

    def test_import_rejects_unsafe_urls_and_keeps_last_good_catalog(self):
        session = self.setup()[0]
        self.assertEqual(session.put("/api/config", {"database": str(self.source), "servers": []})[0], 200)
        self.provider_config.write_text(json.dumps({"provider": {
            "test": {"options": {"baseURL": "http://localhost:9000/v1"},
                     "models": {"small": {"name": "First label"}}},
            "credentials": {"options": {"baseURL": "http://user:pass@127.0.0.1:1234/v1"}},
            "path": {"options": {"baseURL": "http://127.0.0.1:1234/private"}},
            "malformed": {"options": {"baseURL": "http://[broken/v1"}},
        }}), encoding="utf-8")
        self.assertEqual(session.get("/api/servers")[1][0]["url"], "http://localhost:9000")
        self.assertEqual(len(session.get("/api/servers")[1]), 1)
        self.provider_config.write_text("{broken", encoding="utf-8")
        self.assertEqual(session.get("/api/stats")[1]["models"][0]["label"], "First label")
        self.assertEqual(len(session.get("/api/servers")[1]), 1)

    def test_llama_server_crud_actions_are_authenticated_and_persisted(self):
        session = self.setup()[0]
        cache = str(self.folder / "private-model-cache")
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start") as request_start, \
             patch.object(controller, "stop", side_effect=lambda item: {
                 **item, "status": "stopped", "pid": None, "logs": [], "error": ""}) as stop:
            payload = {
                "name": "Test llama", "executable": "C:/llama/llama-server.exe",
                 "model_path": "org/model-gguf", "host": "127.0.0.1",
                "model_source": "huggingface", "model_directory": cache,
                "download_model": True,
                "args": {"port": 9001, "ctx-size": 65536, "cors-origins": "localhost",
                         "sleep-idle-seconds": 60, "metrics": True},
                "env": {"LLAMA_CACHE": cache, "TEST_MODE": "round-trip"},
                "enabled": True, "desired_running": True,
            }
            status, created = session.post("/api/llm-servers", payload)
            self.assertEqual(status, 201)
            server = created["server"]
            self.assertEqual(server["status"], "stopped")
            self.assertEqual(request_start.call_count, 1)
            with patch("app.find_llama_server_executable", return_value="C:/llama/llama-server.exe") as discover:
                listing = session.get("/api/llm-servers")[1]
                self.assertEqual(listing["suggested_executable"], payload["executable"])
                self.assertEqual(discover.call_args.args[0][0]["executable"], payload["executable"])
            saved = listing["servers"][0]
            self.assertEqual(saved["name"], "Test llama")
            self.assertEqual(saved["env"]["LLAMA_CACHE"], cache)
            self.assertEqual(saved["env"]["TEST_MODE"], "round-trip")
            self.assertEqual(saved["args"]["cors-origins"], "localhost")
            self.assertEqual(saved["args"]["sleep-idle-seconds"], 60)
            self.assertTrue(saved["args"]["metrics"])
            monitored = session.get("/api/servers")[1]
            self.assertEqual(len(monitored), 1)
            self.assertEqual(monitored[0]["url"], "http://127.0.0.1:9001")
            self.assertEqual(monitored[0]["models"], ["model-gguf"])
            self.assertEqual(monitored[0]["providers"], ["This machine"])
            self.assertEqual(session.get("/api/config")[1]["servers"][0]["name"], "model-gguf")
            # Saving unrelated configuration cannot silently untrack managed endpoints.
            self.assertEqual(session.put("/api/config", {
                "database": str(self.source), "servers": []
            })[0], 200)
            self.assertEqual(len(session.get("/api/servers")[1]), 1)
            encrypted = (self.folder / "app" / "stats.sqlite3").read_bytes()
            self.assertNotIn(cache.encode(), encrypted)

            status, invalid = session.post("/api/llm-servers", {**payload, "args": {"port": 70000}})
            self.assertEqual(status, 400)
            self.assertIn("Port", invalid["error"])

            updated = {**payload, "name": "Updated llama",
                       "args": {"port": 9002, "ctx-size": 32768,
                                "flash-attn": "auto", "metrics": False,
                                "control-vector-layer-range": [3, 27]},
                       "env": {"MODEL_CACHE": cache}}
            status, body = session.put(f"/api/llm-servers/{server['id']}", updated)
            self.assertEqual(status, 200)
            self.assertEqual(body["server"]["args"]["port"], 9002)
            self.assertEqual(body["server"]["args"]["flash-attn"], "auto")
            self.assertEqual(body["server"]["args"]["control-vector-layer-range"], [3, 27])
            self.assertFalse(body["server"]["args"]["metrics"])
            self.assertEqual(body["server"]["env"]["MODEL_CACHE"], cache)
            self.assertEqual(request_start.call_count, 2)
            self.assertEqual(stop.call_count, 1)
            self.assertEqual(request_start.call_args.args[1][0]["args"]
                             ["control-vector-layer-range"], [3, 27])
            self.assertEqual([item["url"] for item in session.get("/api/servers")[1]],
                             ["http://127.0.0.1:9002"])

            status, body = session.post(f"/api/llm-servers/{server['id']}/disable", {})
            self.assertEqual(status, 200)
            self.assertEqual(body["server"]["status"], "disabled")
            self.assertEqual(stop.call_count, 2)
            self.assertFalse(session.get("/api/llm-servers")[1]["servers"][0]["enabled"])

            self.assertEqual(session.request("DELETE", f"/api/llm-servers/{server['id']}")[0], 200)
            self.assertEqual(session.get("/api/llm-servers")[1]["servers"], [])
            self.assertEqual(session.get("/api/servers")[1], [])
        self.assertEqual(self.client.get("/api/llm-servers").status_code, 401)

    def test_llama_console_logs_are_authenticated_and_limited_to_recent_lines(self):
        session = self.setup()[0]
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start"):
            status, created = session.post("/api/llm-servers", {
                "name": "Console test", "executable": "C:/llama/llama-server.exe",
                "model_path": "org/model-gguf", "host": "127.0.0.1",
                "model_source": "huggingface", "download_model": True,
                "args": {"port": 9001}, "enabled": True, "desired_running": True,
            })
        self.assertEqual(status, 201)
        server_id = created["server"]["id"]
        expected = {"status": "running", "logs": [f"line {index}" for index in range(1000)],
                    "error": ""}
        with patch.object(controller, "snapshot", return_value=expected) as snapshot:
            status, result = session.get(f"/api/llm-servers/{server_id}/logs?lines=1000")
        self.assertEqual(status, 200)
        self.assertEqual(result["name"], "Console test")
        self.assertEqual(result["logs"], expected["logs"])
        self.assertEqual(snapshot.call_args.kwargs["log_limit"], 1000)
        self.assertEqual(self.client.get(f"/api/llm-servers/{server_id}/logs").status_code, 401)
        self.assertEqual(session.get("/api/llm-servers/missing/logs")[0], 404)
        page = self.client.get(f"/llm-console?server={server_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"OpenCode-Stats - Console", page.data)
        self.assertIn(b'id="console-settings"', page.data)
        self.assertIn(b'id="console-settings-modal"', page.data)
        self.assertIn(b'id="console-model"', page.data)
        self.assertNotIn(b'id="console-close"', page.data)

    def test_llama_metrics_route_uses_compact_supervisor_snapshot_batch(self):
        session = self.setup()[0]
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start"):
            status, created = session.post("/api/llm-servers", {
                "name": "Metrics test", "executable": "C:/llama/llama-server.exe",
                "model_path": "org/model-gguf", "host": "127.0.0.1",
                "model_source": "huggingface", "download_model": True,
                "args": {"port": 9001, "metrics": False},
                "enabled": True, "desired_running": True,
            })
        self.assertEqual(status, 201)
        server_id = created["server"]["id"]
        snapshot = {
            "id": server_id, "status": "running",
            "metrics": {"available": True, "values": {"pp_tps": 42.5}},
            "standby_pending": False, "standby_error": "",
        }
        with patch.object(controller, "snapshots", return_value=[snapshot],
                          create=True) as snapshots:
            status, result = session.get("/api/llm-servers/metrics")
        self.assertEqual(status, 200)
        self.assertEqual(result["servers"][0]["metrics"]["values"]["pp_tps"], 42.5)
        definitions = snapshots.call_args.args[0]
        self.assertEqual(definitions, [{
            "id": server_id, "enabled": True, "args": {"metrics": False},
        }])
        self.assertEqual(snapshots.call_args.kwargs, {"log_limit": 0})

    def test_llama_live_output_returns_last_20_lines_only_for_enabled_desired_models(self):
        session = self.setup()[0]
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start"):
            status, created = session.post("/api/llm-servers", {
                "name": "Live output model", "executable": "C:/llama/llama-server.exe",
                "model_path": "org/model-gguf", "host": "127.0.0.1",
                "model_source": "huggingface", "download_model": True,
                "args": {"port": 9001}, "enabled": True, "desired_running": True,
            })
            disabled_status, _ = session.post("/api/llm-servers", {
                "name": "Disabled model", "executable": "C:/llama/llama-server.exe",
                "model_path": "org/other-gguf", "host": "127.0.0.1",
                "model_source": "huggingface", "download_model": True,
                "args": {"port": 9002}, "enabled": False, "desired_running": False,
            })
        self.assertEqual((status, disabled_status), (201, 201))
        server_id = created["server"]["id"]
        logs = [f"line {index}" for index in range(25)]
        snapshot = {
            "id": server_id, "status": "running", "logs": logs,
            "metrics": {"active_requests": 1, "sleeping": False,
                        "slots_available": False, "values": {"pp_tps": 999}},
        }
        with patch.object(controller, "snapshots", return_value=[snapshot],
                          create=True) as snapshots:
            status, result = session.get("/api/llm-servers/live-output")
        self.assertEqual(status, 200)
        self.assertEqual(len(result["servers"]), 1)
        self.assertEqual(result["servers"][0]["logs"], logs[-20:])
        self.assertNotIn("values", result["servers"][0]["metrics"])
        self.assertEqual(snapshots.call_args.kwargs, {"log_limit": 20})
        self.assertEqual(snapshots.call_args.args[0], [{
            "id": server_id, "enabled": True, "desired_running": True, "args": {},
        }])

    def test_llama_live_output_skips_supervisor_when_no_model_is_enabled_and_desired(self):
        session = self.setup()[0]
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "snapshots", create=True) as snapshots:
            status, result = session.get("/api/llm-servers/live-output")
        self.assertEqual((status, result), (200, {"servers": []}))
        snapshots.assert_not_called()

    def test_kill_all_disables_managed_servers_before_killing_all_process_names(self):
        page = self.client.get("/")
        self.assertIn(b"Kill all llama-server.exe", page.data)
        self.assertIn(b"llm-kill-all-dialog", page.data)
        session = self.setup()[0]
        controller = self.app.extensions["llama_server_controller"]
        payload = {
            "name": "Kill-all test", "executable": "C:/llama/llama-server.exe",
            "model_path": "org/model-gguf", "host": "127.0.0.1",
            "model_source": "huggingface", "download_model": True,
            "args": {"port": 9001}, "enabled": True, "desired_running": True,
        }
        with patch.object(controller, "request_start"):
            status, first = session.post("/api/llm-servers", payload)
            second_payload = {**payload, "name": "Kill-all test two", "args": {"port": 9002}}
            status2, second = session.post("/api/llm-servers", second_payload)
        self.assertEqual(status, 201)
        self.assertEqual(status2, 201)
        status, _ = session.post("/api/llm-servers/kill-all", {})
        self.assertEqual(status, 400)
        self.assertTrue(all(item["enabled"] and item["desired_running"]
                            for item in session.get("/api/llm-servers")[1]["servers"]))
        events = []
        with patch("app.windows_taskkill_available", return_value=True), \
             patch("app.kill_all_llama_server_processes",
                   side_effect=lambda: (
                       events.append("kill"),
                       (True, "Windows terminated all matching llama-server.exe processes."))[1]) as kill, \
             patch.object(controller, "reconcile",
                           side_effect=lambda *args: events.append("disarm")) as reconcile, \
             patch.object(controller, "shutdown",
                           side_effect=lambda: events.append("shutdown"), create=True):
            result_status, result = session.post("/api/llm-servers/kill-all", {"confirm": True})
        self.assertEqual(result_status, 200)
        self.assertEqual(result["managed_servers_disabled"], 2)
        kill.assert_called_once_with()
        self.assertEqual(events, ["disarm", "kill", "shutdown"])
        self.assertTrue(all(not item["enabled"] and not item["desired_running"]
                            for item in reconcile.call_args.args[0]))
        saved = session.get("/api/llm-servers")[1]["servers"]
        self.assertEqual({item["id"] for item in saved}, {
            first["server"]["id"], second["server"]["id"]})
        self.assertTrue(all(not item["enabled"] and not item["desired_running"]
                            for item in saved))
        self.assertEqual(self.client.post("/api/llm-servers/kill-all", json={}).status_code, 401)

    def test_kill_all_process_helper_uses_static_taskkill_argv_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            taskkill = Path(folder) / "System32" / "taskkill.exe"
            taskkill.parent.mkdir()
            taskkill.write_bytes(b"synthetic")
            with patch.dict(os.environ, {"SystemRoot": folder}), \
                 patch("app.windows_taskkill_available", return_value=True), \
                 patch("app.subprocess.run", return_value=type(
                     "Result", (), {"returncode": 0, "stdout": "terminated", "stderr": ""})()) as run:
                success, message = kill_all_llama_server_processes()
            self.assertTrue(success)
            self.assertIn("terminated all matching", message)
            self.assertEqual(run.call_args.args[0], [
                str(taskkill), "/F", "/IM", "llama-server.exe"])
            self.assertFalse(run.call_args.kwargs["shell"])
            with patch.dict(os.environ, {"SystemRoot": folder}), \
                 patch("app.windows_taskkill_available", return_value=True), \
                 patch("app.subprocess.run", return_value=type(
                     "Result", (), {"returncode": 128, "stdout": "", "stderr":
                                    'ERROR: The process "llama-server.exe" not found.'})()):
                success, message = kill_all_llama_server_processes()
            self.assertTrue(success)
            self.assertIn("No llama-server.exe processes", message)

    def test_llm_manager_settings_are_validated_encrypted_and_returned(self):
        session = self.setup()[0]
        config = session.get("/api/config")[1]
        self.assertEqual(config["llm_manager"], {"max_active": 1, "mode": "native", "idle_seconds": 60})
        self.assertEqual(config["autostart_supported"], os.name == "nt")
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "reconcile") as reconcile:
            status, result = session.put("/api/llm-manager", {
                "max_active": 3, "mode": "switch", "idle_seconds": 90})
        self.assertEqual(status, 200)
        self.assertEqual(result["manager"], {"max_active": 3, "mode": "switch", "idle_seconds": 90})
        self.assertEqual(reconcile.call_args.args[1], result["manager"])
        self.assertEqual(session.get("/api/config")[1]["llm_manager"], result["manager"])
        self.assertEqual(session.get("/api/llm-servers")[1]["manager"], result["manager"])
        self.assertEqual(session.get("/api/llm-servers/metrics"), (200, {"servers": []}))
        self.assertEqual(self.client.get("/api/llm-servers/metrics").status_code, 401)
        self.assertEqual(session.put("/api/llm-manager", {
            "max_active": 0, "mode": "switch", "idle_seconds": 90})[0], 400)

    def test_llama_option_discovery_is_authenticated_and_delegates_only_selected_path(self):
        session = self.setup()[0]
        with patch("app.inspect_llama_executable", return_value={
                "executable": "C:/llama/llama-server.exe",
                "version": "llama.cpp test", "count": 1,
                "options": [{"name": "threads", "aliases": ["-t", "--threads"],
                             "syntax": "N", "takes_value": True, "choices": [],
                             "category": "common", "description": "CPU threads",
                             "risk": "normal"}]}) as inspect:
            result = session.get(
                "/api/llm-server-options?executable=C%3A%2Fllama%2Fllama-server.exe")[1]
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["options"][0]["name"], "threads")
        self.assertEqual(inspect.call_args.args[0], "C:/llama/llama-server.exe")
        self.assertEqual(self.client.get("/api/llm-server-options").status_code, 401)

    def test_windows_autostart_schedule_follows_saved_setting(self):
        session = self.setup()[0]
        with patch("app.windows_autostart.install_task") as install, \
             patch("app.windows_autostart.remove_task") as remove:
            status, _ = session.put("/api/config", {
                "database": str(self.source), "servers": [], "autostart": True})
            if os.name == "nt":
                self.assertEqual(status, 200)
                install.assert_called_once()
                status, _ = session.put("/api/config", {
                    "database": str(self.source), "servers": [], "autostart": False})
                self.assertEqual(status, 200)
                remove.assert_called_once()
            else:
                self.assertEqual(status, 400)

    def test_password_change_reauthenticates_and_preserves_current_sessions(self):
        session = self.setup()[0]
        bad_proof, _ = self.credentials(self.challenge(), password="wrong password test")
        salt = secrets.token_bytes(16)
        new_password = "new very long test password"
        verifier = hashlib.pbkdf2_hmac("sha256", new_password.encode(), salt, 310_000)
        status, result = session.post("/api/password/change", {
            **bad_proof, "new_password_salt": b64(salt), "new_verifier": b64(verifier)})
        self.assertEqual(status, 400)
        self.assertIn("could not be verified", result["error"])
        self.assertEqual(session.get("/api/config")[0], 200)

        proof, _ = self.credentials(self.challenge())
        status, result = session.post("/api/password/change", {
            **proof, "new_password_salt": b64(salt), "new_verifier": b64(verifier)})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(session.get("/api/config")[0], 200)
        self.assertEqual(self.login(password=new_password).get("/api/config")[0], 200)
        old_proof, _ = self.credentials(self.challenge())
        self.assertEqual(self.client.post("/api/login", json=old_proof).status_code, 401)

    def test_model_library_routes_are_authenticated_and_folder_preference_is_encrypted(self):
        directory = self.folder / "synthetic-models"
        directory.mkdir()
        (directory / "test.gguf").write_bytes(b"synthetic")
        (directory / "other").mkdir()
        session = self.setup()[0]
        self.assertEqual(self.client.get("/api/llm-models", query_string={"directory": str(directory)}).status_code, 401)
        self.assertEqual(self.client.get("/api/llm-folders", query_string={"path": str(directory)}).status_code, 401)
        status, found = session.get(f"/api/llm-models?directory={quote(str(directory), safe='')}")
        self.assertEqual(status, 200)
        self.assertEqual(len(found["models"]), 1)
        self.assertEqual(found["models"][0]["path"], str(directory / "test.gguf"))
        status, folders = session.get(f"/api/llm-folders?path={quote(str(directory), safe='')}")
        self.assertEqual(status, 200)
        self.assertIn("other", [entry["name"] for entry in folders["folders"]])
        payload = {"name": "Synthetic", "executable": "llama-server",
                   "model_path": str(directory / "test.gguf"), "model_source": "local",
                   "model_directory": str(directory), "desired_running": False}
        self.assertEqual(session.post("/api/llm-servers", payload)[0], 201)
        self.assertEqual(session.get("/api/llm-servers")[1]["model_directory"], str(directory))
        self.assertNotIn(str(directory).encode(), (self.folder / "app" / "stats.sqlite3").read_bytes())

    def test_all_model_usage_rows_remain_after_config_removal(self):
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        with closing(sqlite3.connect(self.source)) as db, db:
            for i in range(15):
                db.execute("INSERT INTO session_message VALUES (?,?,?)",
                           ("assistant", json.dumps({"model": {"providerID": "test", "modelID": f"m{i}"},
                                                     "tokens": {"input": i + 1}}), now))
            db.execute("INSERT INTO session_message VALUES (?,?,?)",
                       ("assistant", '{"tokens":{"input":1}}', now))
        result = read_stats(str(self.source))
        self.assertEqual(len(result["models"]), 17)
        self.assertIn("Unattributed", {model["name"] for model in result["models"]})

    def test_nested_model_id_and_legacy_model_id_are_both_counted(self):
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("INSERT INTO session_message VALUES (?,?,?)",
                       ("assistant", '{"model":{"providerID":"test","id":"small"},'
                        '"tokens":{"input":20,"output":5}}', now))
        result = read_stats(str(self.source))
        self.assertEqual(len(result["models"]), 1)
        self.assertEqual(result["models"][0]["name"], "test/small")
        self.assertEqual(result["models"][0]["messages"], 2)
        self.assertEqual(result["models"][0]["input"], 143)

    def test_setup_login_replay_and_isolated_tokens(self):
        self.assertEqual(self.client.get("/api/stats").status_code, 401)
        first, setup_body = self.setup()
        self.assertEqual(self.client.post("/api/setup", json=setup_body).status_code, 409)
        self.assertEqual(first.put("/api/config", {
            "database": str(self.source), "servers": [],
        })[0], 200)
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

    def test_session_survives_restart_but_not_logout_or_expiry(self):
        # A fresh app over the same data dir simulates a service restart.
        def restarted():
            app = create_app(self.folder / "app", enable_monitor=False)
            app.testing = True
            return app.test_client()

        first = self.setup()[0]
        # Survives a restart: the same token/key is restored from the vault.
        revived = SessionClient(restarted(), first.token, first.enc_private, first.enc_pub)
        self.assertEqual(revived.get("/api/config")[0], 200)
        # Logout revokes the persisted session for good.
        self.assertEqual(revived.post("/api/logout")[0], 200)
        self.assertEqual(revived.get("/api/config")[0], 401)
        self.assertEqual(SessionClient(restarted(), first.token,
                                       first.enc_private, first.enc_pub).get("/api/config")[0], 401)
        # An expired session is not restored even though its row exists.
        second = self.login()
        db_path = self.folder / "app" / "stats.sqlite3"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE sessions SET expiry=?", (time.time() - 1,))
        stale = SessionClient(restarted(), second.token, second.enc_private, second.enc_pub)
        self.assertEqual(stale.get("/api/config")[0], 401)

    def test_persisted_session_key_is_encrypted_at_rest(self):
        session = self.setup()[0]
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(session.token.encode(), raw)
        self.assertNotIn(session.key, raw)

    def trusted_login_body(self, trust=True):
        body, enc_private = self.credentials(self.challenge())
        body["trust_device"] = trust
        response = self.client.post("/api/login", json=body)
        self.assertEqual(response.status_code, 200, response.json)
        session = SessionClient(self.client, response.json["token"], enc_private, response.json["enc_pub"])
        return response.json, session

    def trusted_client(self, trusted_token):
        """Mirrors the browser's trusted-device auto sign-in.

        Returns (response, SessionClient|None)."""
        enc_private = ec.generate_private_key(ec.SECP256R1())
        enc_key = b64(enc_private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        response = self.client.post("/api/trust/login",
                                    json={"trusted_token": trusted_token, "enc_key": enc_key})
        session = None
        if response.status_code == 200:
            session = SessionClient(self.client, response.json["token"],
                                    enc_private, response.json["enc_pub"])
        return response, session

    def test_trusted_device_token_logs_in_and_logout_revokes_it(self):
        self.setup()
        login, session = self.trusted_login_body()
        trusted = login["trusted_token"]
        # The raw credential is never stored; only an HMAC digest keyed with the app secret.
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(trusted.encode(), raw)
        # A fresh browser signs in with the trusted token alone and gets a working session.
        response, revived = self.trusted_client(trusted)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(revived.get("/api/config")[0], 200)
        # Logging out with the credential invalidates it for good.
        self.assertEqual(session.post("/api/logout", {"trusted_token": trusted})[0], 200)
        rejected, _ = self.trusted_client(trusted)
        self.assertEqual(rejected.status_code, 401)
        self.assertEqual(rejected.json["code"], "trusted_expired")
        # Without the credential in the logout payload the token would survive;
        # a plain logout only ends that one session.
        login, session = self.trusted_login_body()
        self.assertEqual(session.post("/api/logout")[0], 200)
        self.assertEqual(self.trusted_client(login["trusted_token"])[0].status_code, 200)

    def test_trusted_device_default_off_and_absolute_expiry(self):
        self.setup()
        login, _ = self.trusted_login_body(trust=False)
        self.assertNotIn("trusted_token", login)
        login, _ = self.trusted_login_body()
        trusted = login["trusted_token"]
        db_path = self.folder / "app" / "stats.sqlite3"
        with closing(sqlite3.connect(db_path)) as db:
            expiry = db.execute("SELECT expiry FROM trusted_devices").fetchone()[0]
        self.assertAlmostEqual(expiry - time.time(), 72 * 60 * 60, delta=120)
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE trusted_devices SET expiry=?", (time.time() - 1,))
        rejected, _ = self.trusted_client(trusted)
        self.assertEqual(rejected.status_code, 401)
        self.assertEqual(rejected.json["code"], "trusted_expired")

    def test_trust_device_flag_validation_and_password_change_revokes(self):
        self.setup()
        body, _ = self.credentials(self.challenge())
        body["trust_device"] = "yes"
        self.assertEqual(self.client.post("/api/login", json=body).status_code, 400)
        login, session = self.trusted_login_body()
        trusted = login["trusted_token"]
        proof, _ = self.credentials(self.challenge())
        salt = secrets.token_bytes(16)
        verifier = hashlib.pbkdf2_hmac("sha256", b"brand new long password", salt, 310_000)
        status, _ = session.post("/api/password/change", {
            **proof, "new_password_salt": b64(salt), "new_verifier": b64(verifier)})
        self.assertEqual(status, 200)
        self.assertEqual(self.trusted_client(trusted)[0].status_code, 401)

    def test_recovery_reset_revokes_trusted_devices(self):
        self.setup()
        login, _ = self.trusted_login_body()
        trusted = login["trusted_token"]
        stage_recovery(self.folder / "app")
        self.assertEqual(self.trusted_client(trusted)[0].status_code, 401)

    def test_unknown_token_returns_session_expired_code(self):
        response = self.client.get("/api/config",
                                   headers={"Authorization": "Bearer " + "x" * 43})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json["code"], "session_expired")

    def test_fingerprint_reports_version_and_index_versions_assets(self):
        session = self.setup()[0]
        self.assertEqual(session.put("/api/config", {
            "database": str(self.source), "servers": []})[0], 200)
        status, result = session.get("/api/stats/fingerprint")
        self.assertEqual(status, 200)
        self.assertEqual(result["version"], self.client.get("/api/status").json["version"])
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn("/static/js/site.js?v=", body)
        self.assertIn("/static/js/snow.js?v=", body)
        self.assertIn("/static/css/site.css?v=", body)
        self.assertIn('id="snow-effects-enabled" type="checkbox" checked', body)
        self.assertIn('id="loading-screen"', body)
        self.assertIn('id="loading-message"', body)
        self.assertIn('class="loading-logo" src="/static/favicon.svg?v=', body)
        css_hash = hashlib.sha256((Path(__file__).resolve().parents[1] /
                                   "static/css/configuration.css").read_bytes()).hexdigest()[:12]
        self.assertIn("/static/css/configuration.css?v=" + css_hash, body)

    def test_configuration_sections_keep_existing_controls(self):
        from html.parser import HTMLParser

        class Sections(HTMLParser):
            def __init__(self):
                super().__init__()
                self.panels = {}
                self.current = None
                self.ids = []

            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                identifier = attributes.get("id")
                if identifier:
                    self.ids.append(identifier)
                if tag == "section" and identifier and identifier.startswith("config-panel-"):
                    self.current = identifier
                    self.panels[identifier] = []
                if self.current and identifier:
                    self.panels[self.current].append(identifier)

            def handle_endtag(self, tag):
                if tag == "section" and self.current:
                    self.current = None

        page = self.client.get("/").get_data(as_text=True)
        parsed = Sections()
        parsed.feed(page)
        self.assertEqual(len(parsed.ids), len(set(parsed.ids)))
        self.assertEqual(set(parsed.panels), {
            "config-panel-data", "config-panel-connectivity",
            "config-panel-access", "config-panel-appearance", "config-panel-maintenance"})
        for panel, controls in {
            "data": ("db-path", "refresh-interval"),
            "connectivity": ("server-fields", "add-server"),
            "access": ("site-access-host", "site-access-port", "site-access-save",
                       "site-access-refresh", "config-ca-open"),
            "appearance": ("theme-choice", "accent-picker", "config-snow-group",
                           "snow-effects-enabled"),
            "maintenance": ("autostart-enabled", "update-check-options",
                            "service-restart", "service-shutdown"),
        }.items():
            for control in controls:
                self.assertIn(control, parsed.panels["config-panel-" + panel])
        accent_end = page.index("</article>", page.index('id="accent-picker"'))
        self.assertLess(accent_end, page.index('id="config-snow-group"'))
        self.assertIn('data-config-target="connectivity"', page)

    def test_site_access_is_authenticated_validated_and_preserves_settings(self):
        from site_access import read_site_access

        self.assertEqual(self.client.get("/api/site-access").status_code, 401)
        session = self.setup()[0]
        self.assertEqual(session.get("/api/site-access")[1]["saved"],
                         {"host": "127.0.0.1", "port": 8787})
        addresses = [{"host": "127.0.0.1", "label": "This computer"},
                     {"host": "10.13.2.9", "label": "Test VPN"},
                     {"host": "0.0.0.0", "label": "All"}]
        with patch("app.interface_addresses", return_value=addresses), \
             patch("site_access.interface_addresses", return_value=addresses):
            for host, port in (("8.8.8.8", 8787), ("localhost", 8787),
                               ("10.13.2.9", 0), ("0.0.0.0", True),
                               ("127.0.0.1", "8787")):
                self.assertEqual(session.put("/api/site-access",
                                             {"host": host, "port": port})[0], 400)
            self.assertEqual(session.put("/api/site-access",
                                         {"host": "10.13.2.9", "port": 8787})[0], 200)
            self.assertEqual(read_site_access(self.folder / "app"),
                             {"host": "10.13.2.9", "port": 8787})
            self.assertEqual(session.put("/api/config", {
                "database": str(self.source), "servers": [], "refresh_interval": 45})[0], 200)
            self.assertEqual(read_site_access(self.folder / "app")["host"], "10.13.2.9")
            with patch.dict(os.environ, {"OPENCODE_STATS_HOST": "127.0.0.1"}):
                self.assertEqual(session.put("/api/site-access",
                                             {"host": "0.0.0.0", "port": 8787})[0], 409)
            self.assertEqual(session.put("/api/site-access",
                                         {"host": "0.0.0.0", "port": 8787})[0], 200)
            self.assertEqual(read_site_access(self.folder / "app")["host"], "0.0.0.0")

    def test_mobile_install_metadata_and_icons(self):
        page = self.client.get("/")
        html = page.get_data(as_text=True)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn('rel="manifest" href="/static/manifest.webmanifest"', html)
        directives = [item.strip() for item in page.headers["Content-Security-Policy"].split(";")]
        self.assertIn("default-src 'none'", directives)
        self.assertEqual([item for item in directives if item.startswith("manifest-src")],
                         ["manifest-src 'self'"])
        self.assertIn('rel="apple-touch-icon" href="/static/icons/icon-180.png"', html)
        self.assertIn('name="theme-color" content="#131918"', html)
        response = self.client.get("/static/manifest.webmanifest")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/manifest+json")
        manifest = json.loads(response.get_data())
        response.close()
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual([shot["src"] for shot in manifest["screenshots"]],
                         [f"/static/screenshots/{name}.png" for name in ("overview", "activity", "models")])
        for shot in manifest["screenshots"]:
            self.assertEqual(shot["form_factor"], "narrow")
            self.assertTrue(shot["label"].strip())
            self.assertEqual(shot["type"], "image/png")
            self.assertEqual(shot["sizes"], "824x1680")
            with self.client.get(shot["src"]) as image:
                self.assertEqual(image.status_code, 200)
                self.assertEqual(image.mimetype, shot["type"])
                self.assertEqual(image.data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(int.from_bytes(image.data[16:20], "big"), 824)
                self.assertEqual(int.from_bytes(image.data[20:24], "big"), 1680)
        for icon in manifest["icons"]:
            result = self.client.get(icon["src"])
            try:
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.mimetype, "image/png")
                self.assertEqual(result.data[:8], b"\x89PNG\r\n\x1a\n")
                size = int(icon["sizes"].split("x")[0])
                self.assertEqual(int.from_bytes(result.data[16:20], "big"), size)
                self.assertEqual(int.from_bytes(result.data[20:24], "big"), size)
            finally:
                result.close()
        apple_icon = self.client.get("/static/icons/icon-180.png")
        self.assertEqual(apple_icon.status_code, 200)
        apple_icon.close()
        worker = self.client.get("/static/service-worker.js")
        self.assertEqual(worker.status_code, 200)
        self.assertIn("javascript", worker.mimetype)
        self.assertEqual(worker.headers.get("Service-Worker-Allowed"), "/")
        worker_body = worker.get_data(as_text=True)
        worker.close()
        self.assertIn('addEventListener("fetch"', worker_body)
        self.assertNotIn("caches.", worker_body)
        script = (Path(__file__).resolve().parents[1] /
                  "static/js/site.js").read_text(encoding="utf-8")
        self.assertIn('serviceWorker.register("/static/service-worker.js",{scope:"/"})', script)

    def test_ca_download_is_public_only_after_setup_and_matches_active_tls(self):
        tls_dir = self.folder / "test-tls"
        create_tls(tls_dir, "192.168.196.81")
        app = create_app(self.folder / "app", enable_monitor=False,
                         ca_cert_path=tls_dir / "ca.crt",
                         tls_cert_path=tls_dir / "server.crt")
        app.testing = True
        self.client = app.test_client()
        self.assertEqual(self.client.get("/ca.crt").status_code, 404)
        self.assertFalse(self.client.get("/api/status").json["ca_available"])
        self.assertNotIn(b"BEGIN PRIVATE KEY", self.client.get("/").data)
        self.setup()
        status = self.client.get("/api/status").json
        self.assertTrue(status["ca_available"])
        from cryptography import x509
        expected = x509.load_pem_x509_certificate((tls_dir / "ca.crt").read_bytes())
        self.assertEqual(status["ca_fingerprint"],
                         expected.fingerprint(hashes.SHA256()).hex())
        download = self.client.get("/ca.crt")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.data, (tls_dir / "ca.crt").read_bytes())
        self.assertEqual(download.headers["Cache-Control"], "no-store")
        self.assertIn("attachment;", download.headers["Content-Disposition"])
        self.assertNotIn(b"PRIVATE KEY", download.data)
        self.assertEqual(self.client.get("/ca.key").status_code, 404)
        download.close()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/ca.crt"', html)
        self.assertIn('data-ca-os="android"', html)
        self.assertIn('data-ca-os="ios"', html)
        self.assertIn('data-ca-os="windows"', html)
        self.assertIn('data-ca-os="ubuntu"', html)

        # Never serve extra PEM blocks or invalid CA data as the trust anchor.
        original = (tls_dir / "ca.crt").read_bytes()
        (tls_dir / "ca.crt").write_bytes(original + (tls_dir / "ca.key").read_bytes())
        extra = self.client.get("/ca.crt")
        self.assertEqual(extra.data, original)
        self.assertNotIn(b"PRIVATE KEY", extra.data)
        extra.close()
        (tls_dir / "ca.crt").write_bytes((tls_dir / "server.crt").read_bytes())
        self.assertEqual(self.client.get("/ca.crt").status_code, 404)
        self.assertFalse(self.client.get("/api/status").json["ca_available"])
        (tls_dir / "ca.crt").write_bytes((tls_dir / "ca.key").read_bytes())
        self.assertEqual(self.client.get("/ca.crt").status_code, 404)

    def test_ca_help_is_absent_when_no_ca_is_configured(self):
        self.setup()
        status = self.client.get("/api/status").json
        self.assertFalse(status["ca_available"])
        self.assertIsNone(status["ca_fingerprint"])
        self.assertEqual(self.client.get("/ca.crt").status_code, 404)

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
                          {**payload, "refresh_interval": 60, "update_check": "12h", "update_aggressive": False,
                          "autostart": os.name == "nt", "autostart_supported": os.name == "nt",
                          "llm_manager": {"max_active": 1, "mode": "native", "idle_seconds": 60}})
        payload["servers"][0]["url"] = "http://8.8.8.8"
        self.assertEqual(session.put("/api/config", payload)[0], 400)
        self.assertEqual(self.client.put("/api/config", json=payload, headers={
            "Authorization": "Bearer " + session.token,
            "Origin": "https://attacker.invalid"}).status_code, 403)

    def test_automatic_update_check_preference_is_validated_and_persisted(self):
        session = self.setup()[0]
        status, config = session.get("/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(config["update_check"], "12h")
        self.assertFalse(config["update_aggressive"])
        for choice in ("never", "12h", "24h"):
            status, result = session.put("/api/config", {
                "database": str(self.source), "servers": [], "update_check": choice,
            })
            self.assertEqual(status, 200, result)
            self.assertEqual(session.get("/api/config")[1]["update_check"], choice)
        status, _ = session.put("/api/config", {
            "database": str(self.source), "servers": [], "update_aggressive": True,
        })
        self.assertEqual(status, 200)
        self.assertTrue(session.get("/api/config")[1]["update_aggressive"])
        self.assertEqual(session.put("/api/config", {
            "database": str(self.source), "servers": [], "update_aggressive": "yes",
        })[0], 400)
        status, result = session.put("/api/config", {
            "database": str(self.source), "servers": [], "update_check": {"invalid": True},
        })
        self.assertEqual(status, 400, result)

    def test_release_check_returns_previous_release_commit_range(self):
        class Response:
            def __init__(self, value):
                self.data = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.offset = 0
                self.headers = {"Content-Length": str(len(self.data))}
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self, limit):
                chunk = self.data[self.offset:self.offset + limit]
                self.offset += len(chunk)
                return chunk

        releases = [
            {"tag_name": "v1.2.5", "draft": False, "prerelease": False,
             "html_url": "https://github.com/WarBringerLT/OpenCode-Stats/releases/tag/v1.2.5",
             "body": "Highlights", "assets": [{
                 "name": "OpenCode-Stats_1.2.5.zip",
                 "browser_download_url": "https://github.com/WarBringerLT/OpenCode-Stats/releases/download/v1.2.5/OpenCode-Stats_1.2.5.zip",
             }]},
            {"tag_name": "v1.2.3", "draft": False, "prerelease": False, "assets": []},
        ]
        comparison = {"commits": [
            {"sha": "a" * 40, "commit": {"message": "Add setting\n\nDetails"}},
            {"sha": "b" * 40, "commit": {"message": "Fix release workflow"}},
        ]}
        data_notice = self.folder / "app" / "update-notice.txt"
        data_notice.write_text("1.2.4", encoding="utf-8")
        opener = type("FakeOpener", (), {
            "open": lambda _self, request, timeout: Response(
                releases if "/releases?" in request.full_url else comparison
            )
        })()
        session = self.setup()[0]
        with patch("app.build_opener", return_value=opener):
            status, result = session.get("/api/updates")
        self.assertEqual(status, 200, result)
        self.assertEqual((result["current"], result["latest"], result["available"]),
                         (self.client.get("/api/status").get_json()["version"], "1.2.5", True))
        self.assertEqual([item["message"] for item in result["commits"]],
                         ["Add setting\n\nDetails", "Fix release workflow"])
        self.assertEqual(result["commits"][0]["sha"], "a" * 40)
        self.assertEqual(result["commits"][0]["url"],
                         f"https://github.com/WarBringerLT/OpenCode-Stats/commit/{'a' * 40}")
        self.assertEqual(result["asset_url"], releases[0]["assets"][0]["browser_download_url"])
        self.assertEqual(result["updated_to"], "1.2.4")
        self.assertEqual(session.post("/api/updates/acknowledge")[0], 200)
        self.assertFalse(data_notice.exists())

        legacy_root = self.folder / "legacy-install"
        legacy_root.mkdir()
        legacy_notice = legacy_root / "update-notice.txt"
        legacy_notice.write_text("1.2.4", encoding="utf-8")
        # The release check stays mocked here too: the legacy-path assertion must
        # not depend on live GitHub availability or rate limits.
        with patch("app.__file__", str(legacy_root / "app.py")), \
                patch("app.build_opener", return_value=opener):
            status, result = session.get("/api/updates")
            self.assertEqual(status, 200, result)
            self.assertEqual(result["updated_to"], "1.2.4")
            self.assertEqual(session.post("/api/updates/acknowledge")[0], 200)
        self.assertFalse(legacy_notice.exists())

    def test_release_check_is_persisted_throttled_and_recomputed_after_restart(self):
        session = self.setup()[0]
        releases = [{"tag_name": "v9.9.1", "draft": False, "prerelease": False,
                     "assets": [], "body": "Synthetic release"}]
        cache = self.folder / "app" / "release-check.json"
        with patch("app.github_json", return_value=releases) as fetch:
            first = session.get("/api/updates")
            second = session.get("/api/updates")
            self.assertEqual(fetch.call_count, 1)
        self.assertEqual(first, second)
        self.assertTrue(first[1]["available"])
        self.assertTrue(cache.is_file())

        restarted = create_app(self.folder / "app", enable_monitor=False)
        restarted.testing = True
        next_session = SessionClient(restarted.test_client(), session.token,
                                     session.enc_private, session.enc_pub)
        with patch("app.github_json", side_effect=AssertionError("Unexpected GitHub request")):
            self.assertEqual(next_session.get("/api/updates"), first)
        saved = json.loads(cache.read_text(encoding="utf-8"))
        saved["checked_at"] -= 181
        cache.write_text(json.dumps(saved), encoding="utf-8")
        with patch("app.github_json", return_value=[] ) as fetch:
            refreshed = next_session.get("/api/updates")
            self.assertEqual(fetch.call_count, 1)
        self.assertFalse(refreshed[1]["available"])
        self.assertEqual(refreshed[1]["latest"], refreshed[1]["current"])

    def test_failed_release_check_is_throttled_too(self):
        session = self.setup()[0]
        with patch("app.github_json", side_effect=OSError("offline")) as fetch:
            self.assertEqual(session.get("/api/updates")[0], 503)
            self.assertEqual(session.get("/api/updates")[0], 503)
        self.assertEqual(fetch.call_count, 1)

    def test_changelog_feed_paginates_filters_and_fails_closed(self):
        seen_urls = []

        class Response:
            def __init__(self, value):
                self.data = json.dumps(value).encode()
                self.offset = 0
                self.headers = {"Content-Length": str(len(self.data))}
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self, limit):
                chunk = self.data[self.offset:self.offset + limit]
                self.offset += len(chunk)
                return chunk

        body = ("## What's Changed\n* Add changelog page by @WarBringerLT in "
                "https://github.com/WarBringerLT/OpenCode-Stats/pull/8\n\n"
                "**Full Changelog**: https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.6...v1.2.7")
        batch = [
            {"tag_name": "v1.2.7", "draft": False, "prerelease": False,
             "html_url": "https://github.com/WarBringerLT/OpenCode-Stats/releases/tag/v1.2.7",
             "published_at": "2026-12-20T10:00:00Z", "body": body},
            {"tag_name": "v1.2.6", "draft": False, "prerelease": False,
             "html_url": "https://github.com/WarBringerLT/OpenCode-Stats/releases/tag/v1.2.6",
             "published_at": "2026-12-12T09:00:00Z", "body": "Older notes"},
            {"tag_name": "v9.9.9", "draft": True, "html_url": "https://x/9"},
            {"tag_name": "v9.9.8", "prerelease": True, "html_url": "https://x/8"},
        ]

        def opener_for(value):
            def open(_self, request, timeout):
                seen_urls.append(request.full_url)
                if isinstance(value, Exception):
                    raise value
                return Response(value)
            return type("FakeOpener", (), {"open": open})()

        session = self.setup()[0]
        # Fail closed: the endpoint demands a session like every other /api route.
        self.assertEqual(self.client.get("/api/changelog").status_code, 401)
        with patch("app.build_opener", return_value=opener_for(batch)):
            status, result = session.get("/api/changelog?page=1&per_page=4")
        self.assertEqual(status, 200, result)
        # Drafts and prereleases are filtered, but pagination keeps following the
        # raw batch size so a filtered page never ends the feed early.
        self.assertEqual([item["tag"] for item in result["releases"]], ["v1.2.7", "v1.2.6"])
        self.assertTrue(result["has_more"])
        latest = result["releases"][0]
        self.assertEqual(latest["url"].rsplit("/", 1)[-1], "v1.2.7")
        self.assertEqual(latest["date"], "2026-12-20T10:00:00Z")
        self.assertIn("compare/v1.2.6...v1.2.7", latest["body"])
        self.assertIn("per_page=4&page=1", seen_urls[-1])
        # A short batch ends the feed.
        with patch("app.build_opener", return_value=opener_for(batch[:1])):
            status, result = session.get("/api/changelog?page=2&per_page=5")
        self.assertEqual((status, result["has_more"]), (200, False))
        self.assertIn("per_page=5&page=2", seen_urls[-1])
        # Pagination bounds and clamping keep the proxied request safe.
        with patch("app.build_opener", return_value=opener_for([])):
            self.assertEqual(session.get("/api/changelog?page=0&per_page=5000")[0], 200)
        self.assertIn("per_page=20&page=1", seen_urls[-1])
        self.assertEqual(session.get("/api/changelog?page=nope")[0], 400)
        # GitHub trouble or an unexpected shape degrades to 503, never a crash.
        with patch("app.build_opener", return_value=opener_for(OSError("down"))):
            status, result = session.get("/api/changelog")
        self.assertEqual((status, result["error"]), (503, "Changelog unavailable."))
        with patch("app.build_opener", return_value=opener_for({"not": "a list"})):
            self.assertEqual(session.get("/api/changelog")[0], 503)

    def test_agent_docker_compose_proxy_serves_raw_file_and_fails_closed(self):
        seen_urls = []

        class Response:
            def __init__(self, data):
                self.data = data
                self.offset = 0
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self, limit):
                chunk = self.data[self.offset:self.offset + limit]
                self.offset += len(chunk)
                return chunk

        def opener_for(data):
            def open(_self, request, timeout):
                seen_urls.append(request.full_url)
                if isinstance(data, Exception):
                    raise data
                return Response(data)
            return type("FakeOpener", (), {"open": open})()

        compose = b"services:\n  opencode-stats-agent:\n    image: opencode-stats-agent:local\n"
        session = self.setup()[0]
        # Fail closed: the endpoint demands a session like every other /api route.
        self.assertEqual(self.client.get("/api/agents/docker-compose").status_code, 401)
        with patch("app.build_opener", return_value=opener_for(compose)):
            status, result = session.get("/api/agents/docker-compose")
        self.assertEqual(status, 200, result)
        self.assertEqual(result["compose"], compose.decode())
        self.assertEqual(seen_urls[-1],
                         "https://raw.githubusercontent.com/WarBringerLT/OpenCode-Stats-agent/master/compose.yaml")
        # Oversized content and GitHub trouble degrade to 503, never a crash.
        with patch("app.build_opener", return_value=opener_for(b"x" * 70_000)):
            self.assertEqual(session.get("/api/agents/docker-compose")[0], 503)
        with patch("app.build_opener", return_value=opener_for(OSError("down"))):
            status, result = session.get("/api/agents/docker-compose")
        self.assertEqual((status, result["error"]), (503, "Compose file unavailable."))

    def test_update_apply_stages_release_from_successful_check_response(self):
        class Response:
            def __init__(self, value):
                self.data = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.offset = 0
                self.headers = {"Content-Length": str(len(self.data))}
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self, limit):
                chunk = self.data[self.offset:self.offset + limit]
                self.offset += len(chunk)
                return chunk

        releases = [
            {"tag_name": "v1.2.5", "draft": False, "prerelease": False,
             "assets": [{
                 "name": "OpenCode-Stats_1.2.5.zip",
                 "browser_download_url": (
                     "https://github.com/WarBringerLT/OpenCode-Stats/releases/download/"
                     "v1.2.5/OpenCode-Stats_1.2.5.zip"
                 ),
             }]},
            {"tag_name": "v1.2.3", "draft": False, "prerelease": False, "assets": []},
        ]
        comparison = {"commits": []}
        package = b"PK synthetic zip payload"

        class FakeOpener:
            def open(self, request, timeout):
                url = request.full_url
                if "/releases?" in url:
                    value = releases
                elif "/compare/" in url:
                    value = comparison
                else:
                    value = package
                return Response(value)

        session = self.setup()[0]
        with patch("app.build_opener", return_value=FakeOpener()), \
                patch("app.subprocess.Popen") as popen, \
                patch("app.threading.Timer") as timer:
            status, result = session.post("/api/updates/apply")

        self.assertEqual(status, 202, result)
        self.assertEqual(result["ok"], True)
        progress_status, progress = session.get("/api/updates/progress")
        self.assertEqual(progress_status, 200, progress)
        self.assertEqual(progress["stage"], "installing")
        self.assertEqual(progress["downloaded"], len(package))
        self.assertEqual(progress["total"], len(package))
        popen.assert_called_once()
        self.assertEqual(Path(popen.call_args.args[0][5]), self.folder / "app")
        archive_path = Path(popen.call_args.args[0][2])
        self.addCleanup(archive_path.unlink, missing_ok=True)
        self.assertTrue(archive_path.is_file())
        timer.return_value.start.assert_called_once_with()

    def test_service_restart_and_shutdown_endpoints(self):
        session = self.setup()[0]
        with patch("app.subprocess.Popen") as popen, patch("app.threading.Timer") as timer:
            status, result = session.post("/api/service/restart")
        self.assertEqual(status, 202, result)
        self.assertEqual(result["ok"], True)
        popen.assert_called_once()
        argv = popen.call_args.args[0]
        self.assertEqual(Path(argv[1]).name, "service_control.py")
        self.assertEqual(argv[2], "restart")
        self.assertEqual(Path(argv[3]), Path(__file__).resolve().parent.parent)
        self.assertEqual(int(argv[4]), os.getpid())
        timer.return_value.start.assert_called_once_with()

        with patch("app.subprocess.Popen") as shutdown_popen, patch("app.threading.Timer") as shutdown_timer:
            status, result = session.post("/api/service/shutdown")
        self.assertEqual(status, 202, result)
        self.assertEqual(result["ok"], True)
        shutdown_popen.assert_not_called()
        shutdown_timer.return_value.start.assert_called_once_with()

        # Fail closed: no bearer token, and no sealed body with a valid token.
        self.assertEqual(self.client.post("/api/service/restart", json={}).status_code, 401)
        self.assertEqual(self.client.post(
            "/api/service/restart", json={},
            headers={"Authorization": "Bearer " + session.token}).status_code, 400)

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
        self.assertEqual(recovered.get("/api/config")[1],
                          {**payload, "refresh_interval": 60, "update_check": "12h", "update_aggressive": False,
                          "autostart": os.name == "nt", "autostart_supported": os.name == "nt",
                          "llm_manager": {"max_active": 1, "mode": "native", "idle_seconds": 60}})
        self.assertFalse(client.get("/api/status").json["recovery"])

    def test_stats_fingerprint_requires_auth_and_detects_changes(self):
        self.assertEqual(self.client.get("/api/stats/fingerprint").status_code, 401)
        session = self.setup()[0]
        payload = {"database": str(self.source), "servers": [], "refresh_interval": 60}
        self.assertEqual(session.put("/api/config", payload)[0], 200)
        status, first = session.get("/api/stats/fingerprint")
        self.assertEqual(status, 200, first)
        self.assertRegex(first["hash"], r"^[0-9a-f]{64}$")
        # checked_at: UTC epoch milliseconds, stamped on every successful read.
        checked_at = first["checked_at"]
        self.assertIsInstance(checked_at, int)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        self.assertLessEqual(abs(now_ms - checked_at), 10_000)
        status, again = session.get("/api/stats/fingerprint")
        self.assertEqual(again["hash"], first["hash"])
        # A stat-cache hit still counts as a successful read and re-stamps.
        self.assertIsInstance(again["checked_at"], int)
        self.assertGreaterEqual(again["checked_at"], checked_at)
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
