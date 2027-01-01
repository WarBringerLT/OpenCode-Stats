"""Synthetic agent enrollment, isolation and client interoperability tests."""
from http.client import HTTPSConnection
import hashlib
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
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_protocol import MAX_BODY, encode, identity, message, verify
from agent_control import AgentError, AgentRegistry, MAX_AGENTS, MAX_PENDING
from agent_sync import RESTART_ERROR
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
        # The dashboard-level capability is on; approval is carried by status.
        self.assertTrue(result["remote_execution"])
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
        self.assertEqual(self.transport.get("/agent/v1/trust",
                        base_url="https://127.0.0.1:48761").status_code, 503)

    def test_enrollment_token_pins_public_ca_without_exposing_private_keys(self):
        tls_dir = self.folder / "auto-tls"
        server_credentials(tls_dir, "127.0.0.1")
        app = create_app(self.folder / "pinned", enable_monitor=False,
                         ca_cert_path=tls_dir / "ca.crt",
                         tls_cert_path=tls_dir / "server.crt",
                         active_agent_access={"host": "127.0.0.1", "port": 48761})
        app.testing = True
        self.app, self.client = app, app.test_client()
        session, _ = self.setup()
        status, invitation = session.post("/api/agents/invitations")
        self.assertEqual(status, 200)
        pem = app.extensions["agent_transport"].test_client().get(
            "/agent/v1/trust", base_url="https://127.0.0.1:48761")
        self.assertEqual(pem.status_code, 200)
        digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem.data.decode("ascii"))).hexdigest()
        self.assertEqual(invitation["enrollment_token"],
                         f"os1.{invitation['code']}.{digest}")
        self.assertNotIn(invitation["code"], (self.folder / "pinned" / "stats.sqlite3").read_bytes().decode("latin1"))
        self.assertEqual(app.extensions["agent_transport"].test_client().get(
            "/agent/v1/trust", base_url="http://127.0.0.1:48761").status_code, 403)
        (tls_dir / "bad-ca.crt").write_bytes(
            (tls_dir / "ca.crt").read_bytes() + (tls_dir / "ca.key").read_bytes())
        bad_app = create_app(self.folder / "no-leak", enable_monitor=False,
                             ca_cert_path=tls_dir / "bad-ca.crt",
                             tls_cert_path=tls_dir / "server.crt")
        self.app, self.client = bad_app, bad_app.test_client()
        self.setup()
        sanitized = bad_app.extensions["agent_transport"].test_client().get(
            "/agent/v1/trust", base_url="https://127.0.0.1:48761")
        self.assertEqual(sanitized.status_code, 200)
        self.assertEqual(sanitized.data, pem.data)
        wrong_dir = self.folder / "wrong-ca"
        server_credentials(wrong_dir, "127.0.0.1")
        wrong_app = create_app(self.folder / "wrong", enable_monitor=False,
                               ca_cert_path=wrong_dir / "ca.crt",
                               tls_cert_path=tls_dir / "server.crt")
        self.app, self.client = wrong_app, wrong_app.test_client()
        self.setup()
        self.assertEqual(wrong_app.extensions["agent_transport"].test_client().get(
            "/agent/v1/trust", base_url="https://127.0.0.1:48761").status_code, 503)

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
                     b"(+) Add agent in Agents dashboard", b"browsable model roots"):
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


class RemoteRoutingTests(unittest.TestCase):
    """Route-level regressions for host-aware definitions: remote targets are
    validated without local filesystem semantics, scoped per host, routed
    asynchronously as FULL host-set reconciles, persisted before delivery and
    fail closed. Queued/dispatched is never proof of applied state."""

    credentials = fixtures.DashboardTests.credentials
    challenge = fixtures.DashboardTests.challenge
    setup = fixtures.DashboardTests.setup

    def setUp(self):
        fixtures.DashboardTests.setUp(self)
        self.app = create_app(self.folder / "app", enable_monitor=False,
                              active_agent_access={"host": "127.0.0.1", "port": 48762})
        self.app.testing = True
        self.client = self.app.test_client()
        self.transport = self.app.extensions["agent_transport"].test_client()
        self.key = Ed25519PrivateKey.generate()
        self.registry = self.app.extensions["agent_registry"]

    def post(self, path, body):
        return self.transport.post(path, json=body, base_url="https://127.0.0.1:48762")

    def enroll(self, session, key):
        status, invitation = session.post("/api/agents/invitations")
        self.assertEqual(status, 200)
        nonce = self.post("/agent/v1/challenge", {"public_key": public(key)}).json["nonce"]
        response = self.post("/agent/v1/check-in", signed(key, nonce, invitation=invitation["code"]))
        self.assertEqual(response.status_code, 200)
        return response.json["id"], invitation

    def online_agent(self, session, key=None):
        """Enroll, approve and check in an operation-capable agent; return its id."""
        key = key or self.key
        key_id, _ = self.enroll(session, key)
        self.assertEqual(session.post(f"/api/agents/{key_id}/approve", {"fingerprint": key_id})[0], 200)
        nonce = self.post("/agent/v1/challenge", {"public_key": public(key)}).json["nonce"]
        response = self.post("/agent/v1/check-in",
                             signed(key, nonce, capabilities=["operations_v1"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "approved")
        return key_id

    def check_in(self, session, key, results=()):
        nonce = self.post("/agent/v1/challenge", {"public_key": public(key)}).json["nonce"]
        response = self.post("/agent/v1/check-in", signed(
            key, nonce, capabilities=["operations_v1"], results=list(results)))
        self.assertEqual(response.status_code, 200)
        return response.json

    def remote_body(self, name, port, **extra):
        # Port lives ONLY in args (the agent policy reads args["port"]); a
        # top-level port in the body is ignored, exactly like local validate_server.
        return {"name": name, "executable": "/usr/bin/llama-server",
                "model_path": "/srv/models/model.gguf", "host": "127.0.0.1",
                "args": {"port": port}, **extra}

    def listings(self, session):
        return session.get("/api/llm-servers")[1]["servers"]

    def queued_reconciles(self):
        return [item for item in self.registry.broker.operations.values()
                if item["name"] == "reconcile"]

    def test_remote_create_persists_port_in_args_and_queues_full_host_set(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        # A top-level port is ignored; the user port rides in args only.
        status, created = session.post("/api/llm-servers", {
            **self.remote_body("Host model", 9101, execution_target=key_id), "port": 1})
        self.assertEqual(status, 201, created)
        server = created["server"]
        saved = next(item for item in self.listings(session) if item["id"] == server["id"])
        self.assertEqual(saved["execution_target"], key_id)
        self.assertEqual(saved["args"]["port"], 9101)
        # DEFAULT_ARGS are merged into the stored args, exactly like validate_server.
        self.assertEqual(saved["args"]["ctx-size"], 65536)
        self.assertEqual(saved["args"]["parallel"], 1)
        self.assertNotIn("port", saved)  # no top-level port on the stored definition
        self.assertEqual(created["sync"]["state"], "pending")
        self.assertEqual(saved["sync"]["state"], "pending")
        operations = self.queued_reconciles()
        self.assertEqual(len(operations), 1)
        payload = operations[0]["payload"]
        self.assertEqual([item["id"] for item in payload["servers"]], [server["id"]])
        wire = payload["servers"][0]
        # The agent policy requires local/missing targets, empty env and no downloads.
        self.assertEqual(wire["execution_target"], "local")
        self.assertEqual(wire["args"]["port"], 9101)
        self.assertEqual(wire["env"], {})
        self.assertFalse(wire["download_model"])
        self.assertEqual(wire["model_source"], "local")
        self.assertEqual(operations[0]["status"], "queued")
        self.assertEqual(created["sync"]["operation"], operations[0]["id"])

    def test_second_model_delivers_the_full_host_set_not_one_model(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "First", 9101, execution_target=key_id))[0], 201)
        status, created = session.post("/api/llm-servers", self.remote_body(
            "Second", 9102, execution_target=key_id))
        self.assertEqual(status, 201, created)
        operations = self.queued_reconciles()
        self.assertEqual(len(operations), 2)
        # Reconcile is full-set replacement: the second delivery carries BOTH
        # definitions, never just the edited one.
        self.assertEqual(sorted(item["id"] for item in operations[-1]["payload"]["servers"]),
                         sorted([item["id"] for item in self.listings(session)]))

    def test_remote_hugging_face_download_is_explicit_and_agent_policy_remains_authoritative(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        base = self.remote_body("Download", 9101, execution_target=key_id)
        base.update(model_source="huggingface", model_path="org/repo:Q4_K_M",
                    model_directory="/var/cache/agent-models", download_model=True)
        status, result = session.post("/api/llm-servers", base)
        self.assertEqual(status, 201, result)
        self.assertEqual(result["server"]["sync"]["state"], "pending")
        wire = self.queued_reconciles()[-1]["payload"]["servers"][0]
        self.assertEqual(wire["model_source"], "huggingface")
        self.assertTrue(wire["download_model"])
        self.assertEqual(wire["model_directory"], "/var/cache/agent-models")
        for change in ({"download_model": False}, {"model_path": "https://untrusted.invalid/model"},
                       {"model_directory": ""}, {"mmproj_path": "/models/mmproj.gguf"},
                       {"model_path": "../../other"}):
            with self.subTest(change=change):
                status, _ = session.post("/api/llm-servers", {**base, **change,
                                                "name": "Bad download"})
                self.assertEqual(status, 400)
        self.assertEqual(len(self.queued_reconciles()), 1)

    def test_duplicate_enabled_port_same_host_400_but_other_hosts_are_independent(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "Host one", 9101, execution_target=key_id))[0], 201)
        status, second = session.post("/api/llm-servers", self.remote_body(
            "Host two", 9101, execution_target=key_id))
        self.assertEqual(status, 400)
        self.assertIn("port", second["error"])
        # A disabled definition does not occupy the port.
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "Host two off", 9101, execution_target=key_id, enabled=False))[0], 201)
        # The identical port on a DIFFERENT host is fine.
        key_b = self.online_agent(session, Ed25519PrivateKey.generate())
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "Other host", 9101, execution_target=key_b))[0], 201)

    def test_remote_update_and_delete_route_full_sets_and_never_delete_models(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "First", 9101, execution_target=key_id))[0], 201)
        _, second = session.post("/api/llm-servers", self.remote_body(
            "Second", 9102, execution_target=key_id))
        second_id = second["server"]["id"]
        first_id = next(item["id"] for item in self.listings(session) if item["name"] == "First")
        status, updated = session.put(f"/api/llm-servers/{second_id}", self.remote_body(
            "Second edited", 9103, execution_target=key_id))
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["server"]["args"]["port"], 9103)
        self.assertEqual(updated["sync"]["state"], "pending")
        operations = self.queued_reconciles()
        self.assertEqual(len(operations), 3)
        self.assertEqual(sorted(item["id"] for item in operations[-1]["payload"]["servers"]),
                         sorted([first_id, second_id]))
        # Deleting one definition delivers the remaining full set; model files
        # are never deleted by any verb (only the desired set changes).
        status, result = session.request("DELETE", f"/api/llm-servers/{second_id}")
        self.assertEqual(status, 200, result)
        self.assertTrue(result["ok"])
        operations = self.queued_reconciles()
        self.assertEqual(len(operations), 4)
        self.assertEqual([item["id"] for item in operations[-1]["payload"]["servers"]], [first_id])
        self.assertEqual([item["id"] for item in self.listings(session)], [first_id])
        # Deleting the last definition delivers an empty set (stops the host).
        status, result = session.request("DELETE", f"/api/llm-servers/{first_id}")
        self.assertEqual(status, 200, result)
        self.assertEqual(self.queued_reconciles()[-1]["payload"]["servers"], [])
        self.assertEqual(self.listings(session), [])

    def test_unapproved_offline_blocked_and_uncapable_targets_fail_closed(self):
        session, _ = self.setup()
        # Unknown target: 409, nothing saved, nothing queued.
        status, result = session.post("/api/llm-servers", self.remote_body(
            "Stranger", 9201, execution_target="ab" * 32))
        self.assertEqual(status, 409)
        self.assertEqual(self.listings(session), [])
        self.assertEqual(self.queued_reconciles(), [])
        # Enrolled but not approved: 409.
        key_id, _ = self.enroll(session, self.key)
        status, result = session.post("/api/llm-servers", self.remote_body(
            "Pending", 9202, execution_target=key_id))
        self.assertEqual(status, 409)
        # Approved but never checked in (offline): 409.
        session.post(f"/api/agents/{key_id}/approve", {"fingerprint": key_id})
        status, result = session.post("/api/llm-servers", self.remote_body(
            "Offline", 9203, execution_target=key_id))
        self.assertEqual(status, 409)
        self.assertIn("online", result["error"])
        # Online WITHOUT the operations capability: 409.
        nonce = self.post("/agent/v1/challenge", {"public_key": public(self.key)}).json["nonce"]
        self.post("/agent/v1/check-in", signed(self.key, nonce))
        status, result = session.post("/api/llm-servers", self.remote_body(
            "Uncapable", 9204, execution_target=key_id))
        self.assertEqual(status, 409)
        # With the operations capability the same approved agent can receive work.
        nonce = self.post("/agent/v1/challenge", {"public_key": public(self.key)}).json["nonce"]
        self.post("/agent/v1/check-in",
                  signed(self.key, nonce, capabilities=["operations_v1"]))
        self.assertEqual(session.post("/api/llm-servers", self.remote_body(
            "Blocked later", 9205, execution_target=key_id))[0], 201)
        session.post(f"/api/agents/{key_id}/block")
        status, result = session.post("/api/llm-servers", self.remote_body(
            "After block", 9206, execution_target=key_id))
        self.assertEqual(status, 409)
        status, result = session.request("DELETE",
                                         f"/api/llm-servers/{self.listings(session)[0]['id']}")
        self.assertEqual(status, 409)
        self.assertEqual(len(self.listings(session)), 1)

    def test_stale_result_cannot_overwrite_a_newer_edit(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        _, created = session.post("/api/llm-servers", self.remote_body(
            "Racing", 9101, execution_target=key_id))
        server_id = created["server"]["id"]
        first_op = self.queued_reconciles()[0]["id"]
        # The agent receives the first delivery...
        delivered = self.check_in(session, self.key)["operations"]
        self.assertEqual(delivered[0]["id"], first_op)
        # ...and BEFORE reporting it, the user edits the definition (generation 2).
        self.assertEqual(session.put(f"/api/llm-servers/{server_id}", self.remote_body(
            "Racing edited", 9102, execution_target=key_id))[0], 200)
        # The stale result for generation 1 is ignored: still pending, never applied.
        self.check_in(session, self.key, results=[{"id": first_op, "status": "succeeded"}])
        saved = next(item for item in self.listings(session) if item["id"] == server_id)
        self.assertEqual(saved["sync"]["state"], "pending")
        # The newer full-set delivery confirms the edit.
        second_op = self.queued_reconciles()[-1]["id"]
        self.check_in(session, self.key, results=[{"id": second_op, "status": "succeeded"}])
        saved = next(item for item in self.listings(session) if item["id"] == server_id)
        self.assertEqual(saved["sync"]["state"], "applied")

    def test_failed_agent_result_surfaces_as_failed_sync_state(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        _, created = session.post("/api/llm-servers", self.remote_body(
            "Refused", 9101, execution_target=key_id))
        server_id = created["server"]["id"]
        operation_id = self.queued_reconciles()[0]["id"]
        self.check_in(session, self.key)["operations"]
        self.check_in(session, self.key, results=[{
            "id": operation_id, "status": "failed",
            "error": "Path is outside the agent's approved model-library roots."}])
        saved = next(item for item in self.listings(session) if item["id"] == server_id)
        self.assertEqual(saved["sync"]["state"], "failed")
        self.assertIn("approved model-library roots", saved["sync"]["error"])

    def test_restart_turns_pending_into_unknown_and_never_replays(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        _, created = session.post("/api/llm-servers", self.remote_body(
            "Orphan", 9101, execution_target=key_id))
        server_id = created["server"]["id"]
        self.assertEqual(self.queued_reconciles()[0]["status"], "queued")
        restarted = create_app(self.folder / "app", enable_monitor=False)
        restarted.testing = True
        resumed = fixtures.SessionClient(restarted.test_client(), session.token,
                                         session.enc_private, session.enc_pub)
        saved = next(item for item in resumed.get("/api/llm-servers")[1]["servers"]
                     if item["id"] == server_id)
        self.assertEqual(saved["sync"]["state"], "unknown")
        self.assertEqual(saved["sync"]["error"], RESTART_ERROR)
        # The lost delivery is never replayed against the agent.
        self.assertEqual(restarted.extensions["agent_registry"].broker.operations, {})

    def test_queue_refusal_after_persist_marks_failed_and_returns_503(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        # Fill the agent's eight-outstanding allowance without check-ins.
        for index in range(8):
            self.assertEqual(session.post("/api/llm-servers", self.remote_body(
                f"Bulk {index}", 9200 + index, execution_target=key_id))[0], 201)
        status, result = session.post("/api/llm-servers", self.remote_body(
            "Refused by queue", 9300, execution_target=key_id))
        self.assertEqual(status, 503, result)
        self.assertIn("eight outstanding", result["error"])
        # Persist-before-effect: the definition IS saved, but its delivery is
        # recorded failed instead of silently pending.
        saved = {item["name"]: item for item in self.listings(session)}
        self.assertIn("Refused by queue", saved)
        self.assertEqual(saved["Refused by queue"]["sync"]["state"], "failed")
        self.assertEqual(len(self.queued_reconciles()), 8)

    def test_oversized_host_set_is_rejected_cleanly_without_splitting(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        executable = "/opt/llama/" + "e" * 2000
        model_path = "/srv/models/" + "m" * 2000 + ".gguf"
        delivered = None
        rejected_at = None
        for index in range(20):
            status, result = session.post("/api/llm-servers", self.remote_body(
                f"Big {index}", 11000 + index, execution_target=key_id,
                executable=executable, model_path=model_path))
            if status == 400 and "too large" in result.get("error", ""):
                rejected_at = index
                break
            self.assertEqual(status, 201, result)
            # Drain the queue so the per-agent allowance never masks the cap.
            results = [{"id": delivered, "status": "succeeded"}] if delivered else []
            response = self.check_in(session, self.key, results)
            operations = response.get("operations", [])
            if operations:
                delivered = operations[0]["id"]
        self.assertIsNotNone(rejected_at, "the accumulated host set never hit the payload cap")
        self.assertLess(rejected_at, 32)  # the payload cap, not the server cap, fired
        # The oversized definition was never saved and nothing was split-queued.
        self.assertEqual(len(self.listings(session)), rejected_at)

    def test_host_moves_and_remote_lifecycle_actions_stay_gated(self):
        session, _ = self.setup()
        key_a = self.online_agent(session)
        key_b = self.online_agent(session, Ed25519PrivateKey.generate())
        _, created = session.post("/api/llm-servers", self.remote_body(
            "Mover", 9101, execution_target=key_a))
        server_id = created["server"]["id"]
        # Remote A -> remote B and remote -> local are not enabled yet: 409.
        status, result = session.put(f"/api/llm-servers/{server_id}", self.remote_body(
            "Mover", 9101, execution_target=key_b))
        self.assertEqual(status, 409)
        self.assertIn("not enabled", result["error"])
        status, result = session.put(f"/api/llm-servers/{server_id}", self.remote_body(
            "Mover", 9101, execution_target="local"))
        self.assertEqual(status, 409)
        self.assertEqual(self.listings(session)[0]["execution_target"], key_a)
        # Lifecycle actions on a saved remote definition stay 409: the local
        # action endpoints do not apply to agent-hosted definitions; the
        # dashboard routes them through the agent instead.
        for action in ("start", "stop", "restart", "enable", "disable"):
            status, result = session.post(f"/api/llm-servers/{server_id}/{action}")
            self.assertEqual(status, 409, result)
            self.assertIn("hosted on an agent", result["error"])

    def test_local_definition_can_move_to_remote_and_stops_locally(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        controller = self.app.extensions["llama_server_controller"]
        with patch.object(controller, "request_start"), \
             patch.object(controller, "stop") as stop:
            status, created = session.post("/api/llm-servers", {
                "name": "Local mover", "executable": "C:/llama/llama-server.exe",
                "model_path": "org/model-gguf", "host": "127.0.0.1",
                "model_source": "huggingface",
                "model_directory": str(self.folder / "cache"),
                "args": {"port": 9301}})
            self.assertEqual(status, 201, created)
            server_id = created["server"]["id"]
            stop.reset_mock()
            status, updated = session.put(f"/api/llm-servers/{server_id}", self.remote_body(
                "Local mover", 9301, execution_target=key_id))
            self.assertEqual(status, 200, updated)
            self.assertEqual(updated["server"]["execution_target"], key_id)
            # The local process it owned is stopped after the save.
            stop.assert_called_once()
        payload = self.queued_reconciles()[-1]["payload"]
        self.assertEqual([item["id"] for item in payload["servers"]], [server_id])
        self.assertEqual(payload["servers"][0]["execution_target"], "local")

    def test_generic_operations_surface_rejects_raw_reconcile(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        status, result = session.post(f"/api/agents/{key_id}/operations", {
            "name": "reconcile", "payload": {"servers": []}})
        self.assertEqual(status, 400)
        self.assertIn("saved definitions", result["error"])
        # Read-only operations remain available on the generic surface.
        self.assertEqual(session.post(f"/api/agents/{key_id}/operations",
                                      {"name": "describe"})[0], 202)

    def test_remote_paths_are_string_validated_without_filesystem_access(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        # A Windows drive path is accepted on the Windows dashboard: remote path
        # validation is OS-agnostic string shape, never pathlib semantics.
        status, created = session.post("/api/llm-servers", {
            "name": "Windows host", "executable": "C:/llama/llama-server.exe",
            "model_path": "C:/models/model.gguf", "host": "127.0.0.1",
            "args": {"port": 9401}, "execution_target": key_id})
        self.assertEqual(status, 201, created)
        rejected = (
            ("UNC executable", {"executable": "\\\\files\\llama-server"}),
            ("UNC model", {"model_path": "\\\\files\\models\\model.gguf"}),
            ("double-slash model", {"model_path": "//files/models/model.gguf"}),
            ("tilde model", {"model_path": "~/models/model.gguf"}),
            ("relative model", {"model_path": "models/model.gguf"}),
            ("null-byte model", {"model_path": "/srv/models\0evil.gguf"}),
            ("oversized model", {"model_path": "/srv/models/" + "m" * 2048 + ".gguf"}),
            ("non-gguf model", {"model_path": "/srv/models/model.bin"}),
        )
        with patch("llama_server_controller.model_directory") as controller_dir, \
                patch("model_library.model_directory") as library_dir:
            for label, extra in rejected:
                status, result = session.post(
                    "/api/llm-servers",
                    self.remote_body(f"Bad {label}", 9400, execution_target=key_id, **extra))
                self.assertEqual(status, 400, (label, result))
            # Remote paths never cross the local filesystem boundary.
            controller_dir.assert_not_called()
            library_dir.assert_not_called()
        self.assertEqual([item["name"] for item in self.listings(session)], ["Windows host"])
        self.assertEqual(len(self.queued_reconciles()), 1)

    def test_persistence_failure_queues_nothing_and_changes_no_saved_state(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        # Warm up so the failing request's get_config cannot save internally.
        self.assertEqual(session.get("/api/llm-servers")[0], 200)

        class FailingAESGCM:
            # AESGCM is a Rust type and cannot be subclassed; wrap it so config
            # decryption still works while every encryption (i.e. the save) fails.
            def __init__(self, key):
                self._cipher = AESGCM(key)

            def encrypt(self, *args, **kwargs):
                raise OSError("Synthetic encryption failure.")

            def decrypt(self, *args, **kwargs):
                return self._cipher.decrypt(*args, **kwargs)

        status, result = None, None
        with patch("app.AESGCM", FailingAESGCM):
            try:
                status, result = session.post("/api/llm-servers", self.remote_body(
                    "Unsaved", 9101, execution_target=key_id))
            except OSError:
                status = 500  # propagated unhandled exception (testing mode)
        self.assertEqual(status, 500, result)
        # Persist-before-effect: a failed save queues nothing and persists
        # nothing, so the owner's retry starts from the unchanged state.
        self.assertEqual(self.queued_reconciles(), [])
        self.assertEqual(self.listings(session), [])
        status, created = session.post("/api/llm-servers", self.remote_body(
            "Unsaved", 9101, execution_target=key_id))
        self.assertEqual(status, 201, created)
        self.assertEqual(len(self.queued_reconciles()), 1)

    def test_dispatched_operation_expiry_surfaces_unknown_and_never_replays(self):
        session, _ = self.setup()
        key_id = self.online_agent(session)
        _, created = session.post("/api/llm-servers", self.remote_body(
            "Lost", 9101, execution_target=key_id))
        server_id = created["server"]["id"]
        operation_id = self.queued_reconciles()[0]["id"]
        # The agent receives the delivery but never reports back...
        delivered = self.check_in(session, self.key)["operations"]
        self.assertEqual(delivered[0]["id"], operation_id)
        # ...and the delivery window elapses with an uncertain outcome.
        self.registry.broker.operations[operation_id]["expires_at"] = time.time() - 1
        # The read path expires it and surfaces the loss instead of staying pending.
        saved = next(item for item in self.listings(session) if item["id"] == server_id)
        self.assertEqual(saved["sync"]["state"], "unknown")
        self.assertIn("unknown", saved["sync"]["error"].lower())
        # The lost operation is never replayed: a later check-in gets nothing.
        self.assertEqual(self.check_in(session, self.key).get("operations", []), [])
        self.assertEqual(len(self.queued_reconciles()), 1)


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
        with patch("site_access.interface_addresses", return_value=[{"host": "127.0.0.1"}]):
            self.assertEqual(agent_access(8787, {}, host="127.0.0.1", port=48761),
                             {"host": "127.0.0.1", "port": 48761})
        with self.assertRaises(ValueError):
            agent_access(8787, {}, host="127.0.0.1")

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
