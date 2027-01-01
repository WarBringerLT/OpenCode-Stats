"""Synthetic agent enrollment, isolation and client interoperability tests."""
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agent_protocol import MAX_BODY, encode, identity, message, verify
from agent_control import AgentError, AgentRegistry, MAX_AGENTS, MAX_PENDING
from agent_listener import agent_access
from app import create_app
from llama_server_controller import build_command, validate_server
from tls_manager import covered_addresses, server_credentials
import test_app as fixtures
import test_tls as tls_fixtures

ROOT = Path(__file__).resolve().parents[1]


def public(key):
    return encode(key.public_key().public_bytes_raw())


def signed(key, nonce, **extra):
    body = {"protocol": 1, "public_key": public(key), "nonce": nonce,
            "name": "Synthetic agent", "platform": "linux", "version": "0.1.0", **extra}
    body["signature"] = encode(key.sign(message(body)))
    return body


class WireClient:
    """Synthetic peer for server contract tests, not an installable agent."""

    def __init__(self, server, ca, key):
        self.server = urlsplit(server)
        self.context = ssl.create_default_context(cafile=str(ca))
        self.key = key
        self.capabilities = []

    def post(self, path, body):
        connection = HTTPSConnection(self.server.hostname, self.server.port,
                                     context=self.context, timeout=10)
        try:
            connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
            response = connection.getresponse()
            raw = response.read(MAX_BODY + 1)
            if response.status != 200:
                raise RuntimeError(f"Wire request rejected (HTTP {response.status}).")
            if len(raw) > MAX_BODY:
                raise ValueError("Oversized wire response.")
            return json.loads(raw)
        finally:
            connection.close()

    def check_in(self, invitation="", results=None):
        challenge = self.post("/agent/v1/challenge", {"public_key": public(self.key)})
        extra = {}
        if invitation:
            extra["invitation"] = invitation
        if self.capabilities:
            extra["capabilities"] = self.capabilities
        if results is not None:
            extra["results"] = results
        return self.post("/agent/v1/check-in", signed(self.key, challenge["nonce"], **extra))


class AgentRegistryTests(unittest.TestCase):
    def test_documented_serialization_fixture(self):
        self.assertEqual(message({"protocol": 1, "name": "Fixture"}),
                         b'opencode-stats-agent-check-in-v1\n{"name":"Fixture","protocol":1}')

    def setUp(self):
        self.registry = AgentRegistry()
        self.config = {"history": {"keep": [{"at": 1}]}, "other_setting": "keep"}
        self.key = Ed25519PrivateKey.generate()
        self.ip = "192.168.1.50"

    def check_in(self, key=None, **extra):
        key = key or self.key
        challenge = self.registry.challenge(public(key), self.ip)
        return self.registry.check_in(self.config, signed(key, challenge["nonce"], **extra), self.ip)

    def enroll(self):
        invitation = self.registry.issue_invitation(self.config)
        result, changed = self.check_in(invitation=invitation["code"])
        self.assertTrue(changed)
        return result["id"], invitation

    def test_invitation_is_single_use_and_only_digest_is_retained(self):
        key_id, invitation = self.enroll()
        self.assertEqual(self.config["agent_control"]["invitations"], [])
        self.assertNotIn(invitation["code"], json.dumps(self.config))
        with self.assertRaises(AgentError):
            self.check_in(Ed25519PrivateKey.generate(), invitation=invitation["code"])
        self.assertEqual(self.config["agent_control"]["agents"][key_id]["status"], "pending")
        self.assertEqual(self.config["history"], {"keep": [{"at": 1}]})

    def test_unknown_agent_requires_invitation(self):
        with self.assertRaisesRegex(AgentError, "invitation"):
            self.check_in()
        self.assertEqual(self.registry.state(self.config)["agents"], {})

    def test_pending_never_online_and_receives_no_work(self):
        self.enroll()
        result, changed = self.check_in()
        self.assertFalse(changed)
        self.assertEqual(result["status"], "pending")
        self.assertFalse(result["remote_execution"])
        self.assertNotIn("commands", result)
        self.assertNotIn("servers", result)
        self.assertFalse(self.registry.snapshot(self.config)[0]["online"])

    def test_approval_requires_matching_fingerprint_and_fresh_heartbeat(self):
        key_id, _ = self.enroll()
        with self.assertRaises(AgentError):
            self.registry.action(self.config, key_id, "approve", "wrong")
        self.registry.action(self.config, key_id, "approve", key_id)
        self.assertFalse(self.registry.snapshot(self.config)[0]["online"])
        result, changed = self.check_in()
        self.assertEqual(result["status"], "approved")
        self.assertFalse(changed)
        self.assertTrue(self.registry.snapshot(self.config)[0]["online"])

    def test_deny_requires_new_invitation_and_new_owner_approval(self):
        key_id, _ = self.enroll()
        self.registry.action(self.config, key_id, "deny")
        with self.assertRaises(AgentError):
            self.check_in()
        invitation = self.registry.issue_invitation(self.config)
        result, _ = self.check_in(invitation=invitation["code"])
        self.assertEqual(result["status"], "pending")

    def test_block_and_revoke_persist_and_cannot_reenroll(self):
        for action in ("block", "revoke"):
            with self.subTest(action=action):
                self.registry = AgentRegistry()
                self.config = {}
                key_id, _ = self.enroll()
                self.registry.action(self.config, key_id, action)
                fresh = self.registry.issue_invitation(self.config)
                with self.assertRaises(AgentError) as error:
                    self.check_in(invitation=fresh["code"])
                self.assertEqual(error.exception.status, 403)

    def test_expired_invitation_and_pending_approval_fail_closed(self):
        invitation = self.registry.issue_invitation(self.config)
        with patch("agent_control.time.time", return_value=invitation["expires_at"] + 1):
            with self.assertRaises(AgentError):
                self.check_in(invitation=invitation["code"])
        key_id, _ = self.enroll()
        expiry = self.registry.state(self.config)["agents"][key_id]["request_expires_at"]
        with patch("agent_control.time.time", return_value=expiry + 1):
            self.assertEqual(self.registry.snapshot(self.config)[0]["status"], "expired")
            with self.assertRaises(AgentError):
                self.registry.action(self.config, key_id, "approve", key_id)

    def test_challenge_is_one_time_bound_to_identity_and_ip(self):
        challenge = self.registry.challenge(public(self.key), self.ip)
        body = signed(self.key, challenge["nonce"])
        with self.assertRaises(AgentError):
            self.registry.check_in(self.config, body, "192.168.1.51")
        with self.assertRaises(AgentError):
            self.registry.check_in(self.config, body, self.ip)
        nonce = self.registry.challenge(public(self.key), self.ip)["nonce"]
        with self.assertRaises(AgentError):
            self.registry.check_in(self.config, signed(Ed25519PrivateKey.generate(), nonce), self.ip)

    def test_expired_challenge_and_invalid_signature_are_consumed(self):
        nonce = self.registry.challenge(public(self.key), self.ip)["nonce"]
        body = signed(self.key, nonce)
        with patch("agent_control.time.monotonic", return_value=time.monotonic() + 61):
            with self.assertRaises(AgentError):
                self.registry.check_in(self.config, body, self.ip)
        nonce = self.registry.challenge(public(self.key), self.ip)["nonce"]
        body = signed(self.key, nonce)
        body["name"] = "Changed after signing"
        with self.assertRaises(AgentError):
            self.registry.check_in(self.config, body, self.ip)
        with self.assertRaises(AgentError):
            self.registry.check_in(self.config, body, self.ip)

    def test_protocol_and_metadata_are_validated(self):
        for extra in ({"protocol": 2}, {"protocol": True}, {"platform": "unknown"},
                      {"name": "\nunsafe"}, {"version": "x" * 33}, {"command": "anything"},
                      {"invitation": "\ud800"}, {"invitation": []}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                verify(signed(self.key, encode(secrets.token_bytes(32)), **extra))
        self.assertEqual(verify(signed(self.key, encode(secrets.token_bytes(32)))),
                         identity(public(self.key)))

    def test_registration_bounds_and_invitation_limit(self):
        for _ in range(8):
            self.registry.issue_invitation(self.config)
        with self.assertRaises(AgentError):
            self.registry.issue_invitation(self.config)
        # Use a retained invitation for the pending/full limits.
        self.config = {}
        invitation = self.registry.issue_invitation(self.config)
        state = self.registry.state(self.config)
        state["agents"] = {str(i): {"status": "pending", "request_expires_at": time.time() + 600}
                           for i in range(MAX_PENDING)}
        with self.assertRaisesRegex(AgentError, "pending"):
            self.check_in(invitation=invitation["code"])
        state["agents"] = {str(i): {"status": "denied"} for i in range(MAX_AGENTS)}
        with self.assertRaisesRegex(AgentError, "full"):
            self.check_in(invitation=invitation["code"])

    def test_rate_limits_and_presence_expiry_are_bounded(self):
        for _ in range(20):
            self.registry.challenge(public(self.key), self.ip)
        with self.assertRaises(AgentError) as error:
            self.registry.challenge(public(self.key), self.ip)
        self.assertEqual(error.exception.status, 429)
        self.registry = AgentRegistry()
        key_id, _ = self.enroll()
        self.registry.action(self.config, key_id, "approve", key_id)
        self.check_in()
        with patch("agent_control.time.time", return_value=time.time() + 46):
            self.assertFalse(self.registry.snapshot(self.config)[0]["online"])
        self.assertFalse(AgentRegistry().snapshot(self.config)[0]["online"])


class AgentIntegrationTests(unittest.TestCase):
    credentials = fixtures.DashboardTests.credentials
    challenge = fixtures.DashboardTests.challenge
    setup = fixtures.DashboardTests.setup

    def setUp(self):
        fixtures.DashboardTests.setUp(self)
        self.app = create_app(self.folder / "app", enable_monitor=False,
                              active_agent_access={"host": "127.0.0.1", "port": 48761})
        self.app.testing = True
        self.client = self.app.test_client()
        self.transport = self.app.extensions["agent_transport"].test_client()
        self.key = Ed25519PrivateKey.generate()

    def post(self, path, body):
        return self.transport.post(path, json=body, base_url="https://127.0.0.1:48761")

    def enroll(self, session):
        status, invitation = session.post("/api/agents/invitations")
        self.assertEqual(status, 200)
        nonce = self.post("/agent/v1/challenge", {"public_key": public(self.key)}).json["nonce"]
        response = self.post("/agent/v1/check-in", signed(self.key, nonce, invitation=invitation["code"]))
        self.assertEqual(response.status_code, 200)
        return response.json["id"], invitation

    def test_surfaces_are_separate_and_owner_actions_require_encrypted_session(self):
        for path in ("/api/agents", "/api/llm-servers"):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.transport.get(path, base_url="https://localhost").status_code, 404)
        self.assertEqual(self.transport.get("/", base_url="https://localhost").status_code, 404)
        self.assertEqual(self.client.post("/agent/v1/challenge", json={}).status_code, 404)
        self.assertEqual(self.post("/agent/v1/challenge", {"public_key": public(self.key)}).status_code, 503)
        session, _ = self.setup()
        self.assertEqual(session.get("/api/agents")[0], 200)
        self.assertEqual(session.raw("POST", "/api/agents/invitations", body={}).status_code, 400)

    def test_enrollment_approval_heartbeat_and_encrypted_restart_persistence(self):
        session, _ = self.setup()
        key_id, invitation = self.enroll(session)
        status, result = session.get("/api/agents")
        self.assertEqual(status, 200)
        self.assertEqual(result["agents"][0]["status"], "pending")
        self.assertNotIn("public_key", result["agents"][0])
        self.assertEqual(session.post(f"/api/agents/{key_id}/approve", {"fingerprint": key_id})[0], 200)
        nonce = self.post("/agent/v1/challenge", {"public_key": public(self.key)}).json["nonce"]
        self.assertEqual(self.post("/agent/v1/check-in", signed(self.key, nonce)).json["status"], "approved")
        self.assertTrue(session.get("/api/agents")[1]["agents"][0]["online"])
        raw = (self.folder / "app" / "stats.sqlite3").read_bytes()
        self.assertNotIn(invitation["code"].encode(), raw)
        self.assertNotIn(public(self.key).encode(), raw)
        self.assertNotIn(b"Synthetic agent", raw)
        restarted = create_app(self.folder / "app", enable_monitor=False)
        resumed = fixtures.SessionClient(restarted.test_client(), session.token,
                                         session.enc_private, session.enc_pub)
        result = resumed.get("/api/agents")[1]["agents"][0]
        self.assertEqual(result["status"], "approved")
        self.assertFalse(result["online"])

    def test_unrelated_config_save_preserves_registry(self):
        session, _ = self.setup()
        key_id, _ = self.enroll(session)
        status, config = session.get("/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(session.put("/api/config", config)[0], 200)
        self.assertEqual(session.get("/api/agents")[1]["agents"][0]["id"], key_id)

    def test_block_survives_dashboard_restart(self):
        session, _ = self.setup()
        key_id, _ = self.enroll(session)
        self.assertEqual(session.post(f"/api/agents/{key_id}/block")[0], 200)
        restarted = create_app(self.folder / "app", enable_monitor=False)
        transport = restarted.extensions["agent_transport"].test_client()
        nonce = transport.post("/agent/v1/challenge", json={"public_key": public(self.key)},
                               base_url="https://localhost").json["nonce"]
        response = transport.post("/agent/v1/check-in", json=signed(self.key, nonce),
                                  base_url="https://localhost")
        self.assertEqual(response.status_code, 403)

    def test_malformed_fingerprint_is_a_validation_error_not_server_error(self):
        session, _ = self.setup()
        key_id, _ = self.enroll(session)
        self.assertEqual(session.post(f"/api/agents/{key_id}/approve",
                                     {"fingerprint": "\u00e9" * 64})[0], 400)

    def test_operations_require_approved_online_locally_configured_agent(self):
        session, _ = self.setup()
        key_id, _ = self.enroll(session)
        path = f"/api/agents/{key_id}/operations"
        self.assertEqual(session.post(path, {"name": "describe"})[0], 409)
        self.assertEqual(session.post(f"/api/agents/{key_id}/approve", {"fingerprint": key_id})[0], 200)
        nonce = self.post("/agent/v1/challenge", {"public_key": public(self.key)}).json["nonce"]
        self.post("/agent/v1/check-in", signed(self.key, nonce))
        self.assertEqual(session.post(path, {"name": "describe"})[0], 409)

    def test_signed_operation_results_and_revocation(self):
        session, _ = self.setup()
        key_id, _ = self.enroll(session)
        session.post(f"/api/agents/{key_id}/approve", {"fingerprint": key_id})
        server_credentials(self.folder / ".tls", "127.0.0.1")
        client = WireClient("https://127.0.0.1:48761", self.folder / ".tls" / "ca.crt", self.key)

        def post(path, payload):
            response = self.post(path, payload)
            if response.status_code != 200:
                raise RuntimeError(f"Rejected: {response.status_code}")
            return response.json

        client.post = post
        client.capabilities = ["operations_v1"]
        client.check_in()
        path = f"/api/agents/{key_id}/operations"
        status, operation = session.post(path, {"name": "describe"})
        self.assertEqual(status, 202)
        delivered = client.check_in()["operations"][0]
        self.assertEqual(delivered["id"], operation["id"])
        client.check_in(results=[{"id": delivered["id"], "status": "succeeded",
                                 "result": {"model_roots": ["/synthetic/approved-models"]}}])
        status, result = session.get(f"{path}/{operation['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["model_roots"], ["/synthetic/approved-models"])
        status, operation = session.post(path, {"name": "list_folders",
                                                "payload": {"path": str(self.folder)}})
        self.assertEqual(status, 202)
        delivered = client.check_in()["operations"][0]
        client.check_in(results=[{"id": delivered["id"], "status": "failed",
                                 "error": "Path is outside the approved roots."}])
        self.assertEqual(session.get(f"{path}/{operation['id']}")[1]["status"], "failed")
        session.post(f"/api/agents/{key_id}/block")
        self.assertEqual(session.post(path, {"name": "describe"})[0], 409)
        with self.assertRaises(RuntimeError):
            client.check_in()

    def test_transport_rejects_plain_http_browser_requests_and_oversized_payloads(self):
        self.assertEqual(self.transport.post("/agent/v1/challenge", json={}).status_code, 403)
        self.assertEqual(self.transport.post("/agent/v1/challenge", json={},
                         base_url="https://localhost", headers={"Origin": "https://localhost"}).status_code, 403)
        self.assertEqual(self.post("/agent/v1/challenge", {"public_key": "x" * (MAX_BODY + 1)}).status_code, 413)
        self.setup()
        self.assertEqual(self.post("/agent/v1/challenge", {"public_key": []}).status_code, 400)
        self.assertEqual(self.post("/agent/v1/check-in", []).status_code, 400)
        response = self.post("/agent/v1/challenge", {"public_key": public(self.key)})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_disabled_listener_cannot_issue_invitation(self):
        session, _ = self.setup()
        disabled = create_app(self.folder / "app", enable_monitor=False)
        resumed = fixtures.SessionClient(disabled.test_client(), session.token,
                                         session.enc_private, session.enc_pub)
        self.assertEqual(resumed.post("/api/agents/invitations")[0], 409)

    def test_agent_download_is_external_and_runtime_is_not_bundled(self):
        response = self.client.get("/agent-client.zip")
        self.assertEqual(response.status_code, 404)
        page = self.client.get("/").data
        self.assertIn(b'https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest', page)
        self.assertIn(b'rel="noopener noreferrer"', page)
        session, _ = self.setup()
        metadata = session.get("/api/agents")[1]
        self.assertEqual(metadata["agent_releases_url"],
                         "https://github.com/WarBringerLT/OpenCode-Stats-agent/releases/latest")
        self.assertNotIn("agent_version", metadata)
        for text in (b'data-view="agents"', b"Linux (Ubuntu)", b"Run LLM Model on:",
                     b"(+) Add agent in Agents dashboard", b"Enrollment preview"):
            self.assertIn(text, page)

    def test_remote_target_never_falls_back_to_local_execution(self):
        session, _ = self.setup()
        body = {"name": "Not local", "executable": "unused", "model_path": "unused.gguf",
                "execution_target": "remote-agent", "enabled": False, "desired_running": False}
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start") as start:
            self.assertEqual(session.post("/api/llm-servers", body)[0], 400)
            start.assert_not_called()
        with self.assertRaises(ValueError):
            build_command(body)
        body.pop("execution_target")
        self.assertEqual(validate_server(body)["execution_target"], "local")

    def test_real_https_listener_accepts_client_and_exposes_no_dashboard(self):
        session, _ = self.setup()
        status, invitation = session.post("/api/agents/invitations")
        self.assertEqual(status, 200)
        launch = self.folder / "run.py"
        shutil.copy(ROOT / "run.py", launch)
        with socket.socket() as first, socket.socket() as second:
            first.bind(("127.0.0.1", 0))
            second.bind(("127.0.0.1", 0))
            web_port, agent_port = first.getsockname()[1], second.getsockname()[1]
        env = os.environ.copy()
        env.update(OPENCODE_STATS_DATA=str(self.folder / "app"), PYTHONPATH=str(ROOT),
                   OPENCODE_STATS_HOST="127.0.0.1", OPENCODE_STATS_PORT=str(web_port),
                   OPENCODE_STATS_AGENT_HOST="127.0.0.1", OPENCODE_STATS_AGENT_PORT=str(agent_port))
        env.pop("OPENCODE_STATS_TLS_CERT", None)
        env.pop("OPENCODE_STATS_TLS_KEY", None)
        process = subprocess.Popen([sys.executable, str(launch)], cwd=self.folder, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    stdout, stderr = process.communicate()
                    self.fail(f"Listener exited: {stdout!r} {stderr!r}")
                try:
                    with socket.create_connection(("127.0.0.1", agent_port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                self.fail("Agent listener did not start.")
            server = f"https://127.0.0.1:{agent_port}"
            server_credentials(self.folder / "wrong-ca", "127.0.0.1")
            untrusted = WireClient(server, self.folder / "wrong-ca" / "ca.crt", self.key)
            with self.assertRaises(ssl.SSLCertVerificationError):
                untrusted.check_in(invitation["code"])
            client = WireClient(server, self.folder / ".tls" / "ca.crt", self.key)
            result = client.check_in(invitation["code"])
            self.assertEqual(result["status"], "pending")
            self.assertEqual(session.post(f"/api/agents/{result['id']}/approve",
                                         {"fingerprint": result["id"]})[0], 200)
            self.assertEqual(client.check_in()["status"], "approved")
            with self.assertRaisesRegex(RuntimeError, "404"):
                client.post("/api/agents", {})
        finally:
            process.terminate()
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=5)
            tls_fixtures.stop_test_supervisor(self.folder / "app")


class AgentServerConfigurationTests(unittest.TestCase):
    def test_no_bundled_runtime_or_cross_checkout_imports(self):
        self.assertFalse(any(ROOT.glob("agent/**/*.py")))
        self.assertFalse((ROOT / "scripts" / "build_agent.py").exists())
        self.assertFalse((ROOT / "scripts" / "export_agent_repository.py").exists())
        self.assertFalse(any(name == "agent" or name.startswith("agent.") for name in sys.modules))

    def test_listener_configuration_is_opt_in_and_distinct(self):
        self.assertIsNone(agent_access(8787, {}))
        with patch("site_access.interface_addresses", return_value=[{"host": "127.0.0.1"}]):
            self.assertEqual(agent_access(8787, {"OPENCODE_STATS_AGENT_PORT": "48761"}),
                             {"host": "127.0.0.1", "port": 48761})
        for env in ({"OPENCODE_STATS_AGENT_HOST": "127.0.0.1"},
                    {"OPENCODE_STATS_AGENT_PORT": "8787"},
                    {"OPENCODE_STATS_AGENT_PORT": "443"},
                    {"OPENCODE_STATS_AGENT_PORT": "invalid"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                agent_access(8787, env)

    def test_shared_certificate_covers_both_listener_addresses_without_rotating_ca(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / ".tls"
            cert, _ = server_credentials(root, "127.0.0.1")
            ca = (root / "ca.crt").read_bytes()
            server_credentials(root, "127.0.0.1", additional_hosts=["192.168.1.10"])
            self.assertTrue({"127.0.0.1", "192.168.1.10"} <= covered_addresses(cert))
            self.assertEqual((root / "ca.crt").read_bytes(), ca)

if __name__ == "__main__":
    unittest.main()
