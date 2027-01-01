"""Synthetic saved targets must never cross the local process boundary."""
from contextlib import closing
import hmac
import json
import secrets
import sqlite3
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import AAD, create_app
from llm_targets import is_local, local_servers, unavailable_snapshot
import test_app as fixtures


class TargetPartitionTests(unittest.TestCase):
    def test_only_legacy_or_exact_local_target_is_local(self):
        for definition in ({}, {"execution_target": "local"}):
            self.assertTrue(is_local(definition))
        for target in (None, False, "", [], {}, "LOCAL", "a" * 64):
            with self.subTest(target=target):
                self.assertFalse(is_local({"execution_target": target}))
        legacy, remote = {"id": "legacy"}, {"id": "remote", "execution_target": "a" * 64}
        self.assertEqual(local_servers([legacy, remote]), [legacy])

    def test_remote_snapshot_never_claims_process_state(self):
        definition = {"id": "remote", "execution_target": "a" * 64, "pid": 123,
                      "status": "running", "logs": ["stale output"]}
        result = unavailable_snapshot(definition, [{"id": "a" * 64, "ip": "192.168.1.50"}])
        self.assertEqual(result["hosted_on"], "192.168.1.50")
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["pid"])
        self.assertEqual(result["logs"], [])
        self.assertEqual(result["metrics"], {"enabled": False, "values": {}})
        self.assertEqual(unavailable_snapshot(definition, [])["hosted_on"], "Unavailable agent")

    def test_sync_state_is_reported_verbatim_and_never_inferred(self):
        definition = {"id": "remote", "execution_target": "a" * 64}
        agents = [{"id": "a" * 64, "ip": "192.168.1.50"}]
        # Without tracker state the snapshot says nothing about delivery...
        self.assertIsNone(unavailable_snapshot(definition, agents)["sync"])
        # ...and with it, the recorded state rides through unchanged: a pending
        # delivery is never presented as applied, and process state stays unknown.
        sync = {"state": "pending", "operation": "op-1", "error": "", "at": 1.0}
        result = unavailable_snapshot(definition, agents, sync)
        self.assertEqual(result["sync"], sync)
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["pid"])


class HostIsolationTests(unittest.TestCase):
    credentials = fixtures.DashboardTests.credentials
    challenge = fixtures.DashboardTests.challenge
    setup = fixtures.DashboardTests.setup

    def setUp(self):
        fixtures.DashboardTests.setUp(self)
        self.session, body = self.setup()
        self.verifier = fixtures.unb64(body["verifier"])
        secret = (self.folder / "app" / "secret.key").read_bytes()
        self.config_key = hmac.digest(secret, b"config:" + self.verifier, "sha256")
        status, result = self.session.post("/api/llm-servers", {
            "name": "Local", "executable": "/synthetic/llama-server",
            "model_path": "/synthetic/model.gguf", "enabled": False,
            "desired_running": False,
        })
        self.assertEqual(status, 201, result)
        self.local = result["server"]
        self.remote = {**self.local, "id": "remote", "name": "Remote",
                       "execution_target": "a" * 64, "enabled": True, "desired_running": True,
                       "executable": "/remote-only/llama-server"}
        value = self.read_config()
        value["llama_servers"].append(self.remote)
        self.write_config(value)
        self.controller = self.app.extensions["llama_server_controller"]

    def read_config(self):
        with closing(sqlite3.connect(self.folder / "app" / "stats.sqlite3")) as db:
            nonce, ciphertext = db.execute("SELECT nonce, ciphertext FROM encrypted_config").fetchone()
        return json.loads(AESGCM(self.config_key).decrypt(nonce, ciphertext, AAD))

    def write_config(self, value):
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(self.config_key).encrypt(nonce, json.dumps(value).encode(), AAD)
        with closing(sqlite3.connect(self.folder / "app" / "stats.sqlite3")) as db, db:
            db.execute("UPDATE encrypted_config SET nonce=?, ciphertext=? WHERE id=1", (nonce, ciphertext))

    def test_list_discovery_metrics_and_live_output_only_inspect_local_definitions(self):
        with patch.object(self.controller, "snapshot", wraps=self.controller.snapshot) as snapshot, \
                patch("app.find_llama_server_executable", return_value="") as discover:
            status, result = self.session.get("/api/llm-servers")
        self.assertEqual(status, 200)
        self.assertEqual([call.args[0]["id"] for call in snapshot.call_args_list], [self.local["id"]])
        self.assertEqual([item["id"] for item in discover.call_args.args[0]], [self.local["id"]])
        self.assertEqual(result["servers"][1]["status"], "unavailable")
        with patch.object(self.controller, "snapshots", return_value=[], create=True) as snapshots:
            self.assertEqual(self.session.get("/api/llm-servers/metrics")[0], 200)
            self.assertEqual([item["id"] for item in snapshots.call_args.args[0]], [self.local["id"]])
            snapshots.reset_mock()
            self.assertEqual(self.session.get("/api/llm-servers/live-output")[1]["servers"], [])
            snapshots.assert_not_called()

    def test_remote_actions_logs_updates_and_delete_fail_before_effects(self):
        before = self.read_config()["llama_servers"]
        with patch.object(self.controller, "stop") as stop, \
                patch.object(self.controller, "request_start") as start, \
                patch.object(self.controller, "forget") as forget, \
                patch.object(self.controller, "snapshot") as snapshot:
            self.assertEqual(self.session.get("/api/llm-servers/remote/logs")[0], 409)
            for action in ("start", "stop", "restart", "enable", "disable"):
                self.assertEqual(self.session.post(f"/api/llm-servers/remote/{action}")[0], 409)
            # A locally valid replacement must not silently move a saved remote definition.
            self.assertEqual(self.session.put("/api/llm-servers/remote",
                                             {**self.local, "name": "Replacement"})[0], 409)
            self.assertEqual(self.session.request("DELETE", "/api/llm-servers/remote")[0], 409)
            for mock in (stop, start, forget, snapshot):
                mock.assert_not_called()
        self.assertEqual(self.read_config()["llama_servers"], before)

    def test_local_start_and_manager_do_not_pass_remote_neighbors_to_supervisor(self):
        with patch.object(self.controller, "request_start") as start:
            self.assertEqual(self.session.post(f"/api/llm-servers/{self.local['id']}/start")[0], 200)
            self.assertEqual([item["id"] for item in start.call_args.args[1]], [self.local["id"]])
        with patch.object(self.controller, "reconcile") as reconcile:
            self.assertEqual(self.session.put("/api/llm-manager", {
                "max_active": 2, "mode": "native", "idle_seconds": 60})[0], 200)
            self.assertEqual([item["id"] for item in reconcile.call_args.args[0]], [self.local["id"]])

    def test_kill_all_preserves_remote_desired_state_and_only_disarms_local_models(self):
        with patch("app.windows_taskkill_available", return_value=True), \
                patch("app.kill_all_llama_server_processes", return_value=(True, "Synthetic kill")), \
                patch.object(self.controller, "reconcile") as reconcile:
            status, result = self.session.post("/api/llm-servers/kill-all", {"confirm": True})
        self.assertEqual(status, 200, result)
        self.assertEqual(result["managed_servers_disabled"], 1)
        self.assertEqual([item["id"] for item in reconcile.call_args.args[0]], [self.local["id"]])
        remote = next(item for item in self.read_config()["llama_servers"] if item["id"] == "remote")
        self.assertEqual(remote, self.remote)

    def test_remote_loopback_monitor_is_removed_and_never_recreated(self):
        value = self.read_config()
        value["servers"].append({"name": "Stale remote", "url": "http://127.0.0.1:9999",
                                 "managed_id": "remote"})
        self.write_config(value)
        self.assertEqual(self.session.get("/api/servers")[0], 200)
        self.assertFalse(any(item.get("managed_id") == "remote" for item in self.read_config()["servers"]))

    def test_watchdog_partition_survives_dashboard_restart(self):
        class EndCycle(BaseException):
            pass

        with patch("app.threading.Thread") as thread, patch("app.SupervisorClient") as supervisor:
            create_app(self.folder / "app", enable_monitor=True)
            watchdog = next(call.kwargs["target"] for call in thread.call_args_list
                            if call.kwargs.get("name") == "llama-server-watchdog")
            with patch("app.time.sleep", side_effect=EndCycle), self.assertRaises(EndCycle):
                watchdog()
        configured = supervisor.return_value.reconcile.call_args.args[0]
        self.assertEqual([item["id"] for item in configured], [self.local["id"]])
