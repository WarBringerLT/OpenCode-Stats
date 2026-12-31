"""Authenticated RPC and dashboard-restart continuity tests for the supervisor."""
import json
import os
import ssl
import tempfile
import subprocess
import threading
import time
import unittest
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPSHandler, Request, build_opener
from unittest.mock import patch

from llama_server_controller import validate_server
from llama_server_supervisor import SupervisorClient, SupervisorService
from scripts.apply_update import process_running

ROOT = Path(__file__).resolve().parents[1]


class FakeProcess:
    pid = 4242
    alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False


class LlamaSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp.name)
        self.secret = b"s" * 32
        (self.data_dir / "secret.key").write_bytes(self.secret)
        self.service = SupervisorService(self.data_dir)
        thread = threading.Thread(target=self.service.serve, args=(0,), daemon=True)
        thread.start()
        deadline = time.monotonic() + 2
        while getattr(self.service, "http_server", None) is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNotNone(getattr(self.service, "http_server", None))
        self.port = self.service.http_server.server_port
        self.client = SupervisorClient(self.data_dir, self.secret, port=self.port, launch=False)

    def tearDown(self):
        server = getattr(self.service, "http_server", None)
        if server:
            server.shutdown()
            server.server_close()
        self.temp.cleanup()

    def test_dashboard_client_recreation_keeps_supervisor_pid_and_console_output(self):
        definition = validate_server({
            "id": "stable-llama", "name": "Stable llama", "executable": "llama-server",
            "model_path": "owner/model", "model_source": "huggingface",
            "download_model": True, "args": {"port": 9911, "metrics": True},
        })
        runtime = self.service.controller._entry(definition)
        runtime.update(
            process=FakeProcess(), status="running",
            metrics={"enabled": True, "available": True,
                     "values": {"requests_processing": 1},
                     "sampled_at": 123456, "sleeping": False},
        )
        runtime["logs"].append("server is listening on 127.0.0.1:9911")
        timing_line = (
            "125.06.745.338 I slot print_timing: id 0 | task 95981 | "
            "prompt processing, n_tokens = 12288, progress = 0.75, "
            "t = 69.82 s / 175.98 tokens per second")
        runtime["logs"].append(timing_line)

        first_pid = self.client._call("ping")["pid"]
        first = self.client.snapshot(definition)
        # A fresh dashboard process constructs a new RPC client; the supervisor
        # and its child state are intentionally not recreated with that client.
        after_restart = SupervisorClient(
            self.data_dir, self.secret, port=self.port, launch=False)
        second = after_restart.snapshot(definition)
        self.assertEqual(after_restart._call("ping")["pid"], first_pid)
        self.assertEqual(second["pid"], 4242)
        self.assertEqual(second["status"], "running")
        self.assertEqual(second["logs"], first["logs"])
        self.assertIn(timing_line, second["logs"])
        self.assertEqual(second["metrics"]["values"], {"requests_processing": 1})

        with patch.object(self.service.controller, "start") as start:
            after_restart.reconcile([definition], {"max_active": 1})
        start.assert_not_called()
        self.assertEqual(after_restart.snapshot(definition)["pid"], 4242)

    def test_snapshot_batch_returns_current_metrics_in_one_supervisor_request(self):
        definitions = [
            validate_server({
                "id": f"batch-{index}", "name": f"Batch {index}",
                "executable": "llama-server", "model_path": "owner/model",
                "model_source": "huggingface", "download_model": True,
                "args": {"port": 9911 + index},
            })
            for index in range(2)
        ]
        for index, definition in enumerate(definitions):
            runtime = self.service.controller._entry(definition)
            runtime.update(
                process=FakeProcess(), status="running",
                metrics={"enabled": False, "available": True,
                         "values": {"requests_processing": index},
                         "sampled_at": 123456, "sleeping": False},
            )
            runtime["logs"].append(
                f"125.06.745.338 I slot print_timing: model {index} timing output")
        snapshots = self.client.snapshots(definitions, log_limit=20)
        self.assertEqual([item["id"] for item in snapshots],
                         ["batch-0", "batch-1"])
        self.assertEqual([item["logs"] for item in snapshots], [
            ["125.06.745.338 I slot print_timing: model 0 timing output"],
            ["125.06.745.338 I slot print_timing: model 1 timing output"],
        ])

    def test_snapshot_batch_falls_back_for_older_supervisor_owners(self):
        definitions = [{"id": "first"}, {"id": "second"}]
        with patch.object(
                self.client, "_call",
                side_effect=RuntimeError(
                    "LLM process supervisor error: Unsupported supervisor operation.")), \
             patch.object(
                 self.client, "snapshot",
                 side_effect=[{"id": "first"}, {"id": "second"}]) as snapshot:
            result = self.client.snapshots(definitions, log_limit=0)
        self.assertEqual(result, definitions)
        self.assertEqual(snapshot.call_count, 2)
        self.assertFalse(self.client._snapshots_batch_supported)

    def test_http_400_from_older_owner_falls_back_without_restarting(self):
        original = self.service.dispatch
        calls = []

        def old_dispatch(message):
            calls.append(message["op"])
            if message["op"] == "snapshots":
                raise ValueError("Unsupported supervisor operation.")
            return original(message)

        with patch.object(self.service, "dispatch", side_effect=old_dispatch):
            result = self.client.snapshots([{"id": "first"}, {"id": "second"}], log_limit=0)
            again = self.client.snapshots([{"id": "first"}], log_limit=0)
        self.assertEqual([item["id"] for item in result], ["first", "second"])
        self.assertEqual(again[0]["id"], "first")
        self.assertEqual(calls, ["snapshots", "snapshot", "snapshot", "snapshot"])

    def test_supervisor_rpc_rejects_missing_authentication(self):
        context = ssl.create_default_context(
            cafile=str(self.data_dir / "llama-supervisor.crt"))
        opener = build_opener(HTTPSHandler(context=context))
        request = Request(
            f"https://127.0.0.1:{self.port}/rpc", data=json.dumps({"op": "ping"}).encode(),
            method="POST", headers={"Content-Type": "application/json"},
        )
        # A trusted server certificate alone is insufficient: the server
        # requires a client certificate before it will accept an RPC request.
        with self.assertRaises((URLError, ssl.SSLError, ConnectionResetError)):
            opener.open(request, timeout=2)

    def test_client_restarts_supervisor_after_intentional_shutdown(self):
        client = SupervisorClient(self.data_dir, self.secret, port=self.port)
        original = client._request_once
        calls = []

        def request(message):
            calls.append(message["op"])
            if len(calls) == 1:
                raise RuntimeError("supervisor is shutting down")
            return {"ok": True, "server": {"pid": 4242}}

        with patch.object(client, "_request_once", side_effect=request), \
             patch.object(client, "_ensure_started") as ensure_started:
            result = client.snapshot({"id": "test"})
        self.assertEqual(result["pid"], 4242)
        ensure_started.assert_called_once_with()
        self.assertEqual(calls, ["snapshot", "snapshot"])

    def test_desired_state_updates_serialize_with_watchdog_reconciliation(self):
        enabled = validate_server({
            "id": "guarded", "name": "Guarded", "executable": "llama-server",
            "model_path": "owner/model", "model_source": "huggingface",
            "download_model": True, "args": {"port": 9911},
            "enabled": True, "desired_running": True,
        })
        disabled = {**enabled, "enabled": False, "desired_running": False}
        entered, release, second_done = threading.Event(), threading.Event(), threading.Event()
        observed = []

        def reconcile(servers, manager, preferred_id=None):
            observed.append(servers[0]["enabled"])
            if servers[0]["enabled"]:
                entered.set()
                release.wait(1)

        with patch.object(self.service.controller, "reconcile", side_effect=reconcile):
            first = threading.Thread(target=self.service.dispatch, args=({
                "op": "reconcile", "servers": [enabled], "manager": {},
            },))

            def disarm():
                self.service.dispatch({
                    "op": "reconcile", "servers": [disabled], "manager": {},
                })
                second_done.set()

            second = threading.Thread(target=disarm)
            first.start()
            self.assertTrue(entered.wait(1))
            second.start()
            self.assertFalse(second_done.wait(.05))
            release.set()
            first.join(1)
            second.join(1)
        self.assertEqual(observed, [True, False])
        self.assertTrue(second_done.is_set())
        self.assertFalse(self.service._servers[0]["enabled"])

    def test_supervisor_authentication_key_is_bound_to_installation(self):
        with tempfile.TemporaryDirectory() as other:
            other_dir = Path(other)
            (other_dir / "secret.key").write_bytes(self.secret)
            from llama_server_supervisor import supervisor_token
            self.assertNotEqual(supervisor_token(self.data_dir, self.secret),
                                supervisor_token(other_dir, self.secret))

    def test_detached_supervisor_process_is_reused_by_a_new_dashboard_client(self):
        with tempfile.TemporaryDirectory() as folder:
            data_dir = Path(folder)
            secret = b"d" * 32
            (data_dir / "secret.key").write_bytes(secret)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
            code = (
                "from pathlib import Path; "
                "from llama_server_supervisor import SupervisorClient; "
                "import sys; "
                "print(SupervisorClient(Path(sys.argv[1]), bytes.fromhex(sys.argv[2]))"
                "._call('ping')['pid'])"
            )
            launch = subprocess.run(
                [os.sys.executable, "-c", code, str(data_dir), secret.hex()],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=15, check=True,
            )
            pid = int(launch.stdout.strip())
            self.assertNotEqual(pid, os.getpid())
            after_restart = None
            try:
                after_restart = SupervisorClient(data_dir, secret)
                self.assertEqual(after_restart._call("ping")["pid"], pid)
            finally:
                if after_restart is not None:
                    after_restart.shutdown()
                deadline = time.monotonic() + 3
                while process_running(pid) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(process_running(pid), "test supervisor did not exit cleanly")


if __name__ == "__main__":
    unittest.main()
