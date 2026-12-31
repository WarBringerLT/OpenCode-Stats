"""Focused tests for safe llama-server argv construction and validation."""
import os
from pathlib import Path
import subprocess
import threading
import tempfile
import unittest
from unittest.mock import patch

from llama_server_controller import (CompressedLogBuffer, LlamaServerController, build_command,
                                       effective_launch_args,
                                       find_llama_server_executable, inspect_llama_executable,
                                        parse_active_slots, parse_llama_activity_log, parse_llama_help,
                                        parse_llama_timing_logs,
                                        parse_metrics,
                                       validate_server)
from model_library import list_folders, list_models, model_directory
from scripts.import_llama_ps1 import _convert


def server(**overrides):
    value = {
        "id": "test-server",
        "name": "Local test",
        "executable": "llama-server.exe",
        "model_path": "owner/model-gguf",
        "download_model": True,
        "host": "127.0.0.1",
        "args": {"port": 9001, "ctx-size": 65536, "jinja": True},
        "enabled": True,
        "desired_running": True,
    }
    value.update(overrides)
    return validate_server(value)


class LlamaServerControllerTests(unittest.TestCase):
    def test_slot_parser_counts_only_valid_processing_flags(self):
        self.assertEqual(parse_active_slots(
            '[{"is_processing":false},{"is_processing":true},{"is_processing":false}]'), 1)
        self.assertEqual(parse_active_slots("[]"), 0)
        self.assertIsNone(parse_active_slots('{"is_processing":false}'))
        self.assertIsNone(parse_active_slots('[{"is_processing":"false"}]'))

    def test_log_activity_parser_reads_llama_slot_start_and_release(self):
        self.assertEqual(parse_llama_activity_log(
            "53.28.666.993 I slot launch_slot_: id 0 | task 42019 | processing task, is_child = 0"),
            ("start", 42019))
        self.assertEqual(parse_llama_activity_log(
            "43.37.921.293 I slot release: id 0 | task 39472 | stop processing: n_tokens = 98357"),
            ("release", 39472))
        self.assertIsNone(parse_llama_activity_log(
            "I slot select: id 0 | task -1 | selected slot by LCP similarity"))

    def test_effective_native_sleep_args_and_lazy_mode_are_supplied_to_llama_server(self):
        native = server(args={"port": 9001, "lazy-mode": "on"})
        args = effective_launch_args(native, {"mode": "native", "idle_seconds": 60})
        self.assertEqual(args["sleep-idle-seconds"], 60)
        command = build_command({**native, "args": args})
        self.assertEqual(command[command.index("--lazy-mode") + 1], "on")
        self.assertEqual(command[command.index("--sleep-idle-seconds") + 1], "60")

        explicit = server(args={"port": 9001, "sleep-idle-seconds": 300})
        self.assertEqual(effective_launch_args(explicit, {"mode": "native", "idle_seconds": 60})
                         ["sleep-idle-seconds"], 300)
        forced = effective_launch_args(explicit, {
            "mode": "native", "idle_seconds": 5, "_force_idle_seconds": True})
        self.assertEqual(forced["sleep-idle-seconds"], 5)

    def test_compressed_log_buffer_keeps_bounded_ordered_tail(self):
        logs = CompressedLogBuffer(max_lines=1000, chunk_lines=16)
        repeated = "main: loading model metadata and tensor layers"
        for index in range(1200):
            logs.append(f"{repeated} #{index % 4}")
        self.assertEqual(logs.tail(1000)[0], f"{repeated} #0")
        self.assertEqual(logs.tail(1000)[-1], f"{repeated} #3")
        self.assertEqual(len(logs.tail(1000)), 1000)
        self.assertEqual(len(logs.tail(25)), 25)
        self.assertLess(logs.compressed_bytes, 1000 * len(repeated))

    def test_compressed_log_buffer_handles_partial_chunk_trimming(self):
        logs = CompressedLogBuffer(max_lines=5, chunk_lines=3)
        for line in ("a", "b", "c", "d", "e", "f", "g"):
            logs.append(line)
        self.assertEqual(logs.tail(5), ["c", "d", "e", "f", "g"])

    def test_help_parser_reads_categories_aliases_values_and_risk(self):
        help_text = (
            "----- common params -----\n"
            "-t,    --threads N                     CPU thread count\n"
            "                                        (default: 8)\n"
            "--no-jinja, --jinja                    enable template parsing\n"
            "----- example-specific params -----\n"
            "--api-key KEY                          API authentication key\n"
            "--tools TOOL1,TOOL2,...                execute tools\n"
            "--version                              show version and exit\n"
        )
        options = parse_llama_help(help_text)
        by_name = {option["name"]: option for option in options}
        self.assertEqual(by_name["threads"]["syntax"], "N")
        self.assertEqual(by_name["threads"]["category"], "common params")
        self.assertIn("-t", by_name["threads"]["aliases"])
        self.assertEqual(by_name["api-key"]["risk"], "sensitive")
        self.assertEqual(by_name["tools"]["risk"], "high")
        self.assertEqual(by_name["version"]["risk"], "oneshot")
        self.assertIn("default: 8", by_name["threads"]["description"])

    def test_inspection_uses_selected_executable_without_a_shell_and_caches_help(self):
        help_text = "----- common params -----\n-c, --ctx-size N                     context size\n"
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "llama-server.exe"
            binary.write_bytes(b"synthetic executable")
            version = subprocess.CompletedProcess([], 0, "llama version\n", "")
            help_result = subprocess.CompletedProcess([], 0, help_text, "")
            with patch("llama_server_controller.subprocess.run",
                       side_effect=[version, help_result]) as run:
                result = inspect_llama_executable(str(binary))
                self.assertEqual(inspect_llama_executable(str(binary)), result)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[1].args[0], [str(binary.resolve()), "--help"])
            self.assertFalse(run.call_args_list[1].kwargs["shell"])
            self.assertEqual(result["count"], 1)

    def test_validation_sets_defaults_and_coerces_imported_integers(self):
        clean = validate_server({
            "name": "Test", "executable": "llama-server.exe",
            "model_path": "owner/model-gguf",
            "args": {"port": "9001", "ctx-size": "131072", "parallel": "2"},
        })
        self.assertEqual(clean["args"]["port"], 9001)
        self.assertEqual(clean["args"]["ctx-size"], 131072)
        self.assertEqual(clean["args"]["parallel"], 2)
        self.assertEqual(clean["args"]["reasoning-budget"], 16384)
        self.assertEqual(clean["model_source"], "huggingface")
        self.assertFalse(clean["download_model"])

    def test_validation_rejects_bad_fields_and_option_names(self):
        for changes in (
            {"name": ""},
            {"executable": ""},
            {"model_path": ""},
            {"args": {"bad flag": 1}},
            {"args": {"port": 70000}},
            {"args": {"ctx-size": -1}},
            {"args": {"temp": 3}},
            {"args": {"top-k": -1}},
            {"args": {"top-p": 1.1}},
            {"args": {"reasoning-budget": -2}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_server({**server(), **changes})

    def test_exact_and_build_specific_values_and_multi_value_arguments_round_trip(self):
        clean = validate_server({
            **server(),
            "args": {
                "port": 9001, "ctx-size": 48000, "reasoning-effort": "xhigh",
                "reasoning-budget": -1, "n-gpu-layers": "all",
                "control-vector-layer-range": [3, 27],
                "shard": [["first.gguf"], ["second.gguf"]],
            },
        })
        command = build_command(clean)
        self.assertIn("-c", command)
        self.assertIn("48000", command)
        self.assertIn("--reasoning-effort", command)
        self.assertIn("xhigh", command)
        self.assertIn("-1", command)
        self.assertIn("all", command)
        self.assertEqual(command.count("--shard"), 2)
        range_index = command.index("--control-vector-layer-range")
        self.assertEqual(command[range_index + 1:range_index + 3], ["3", "27"])

    def test_command_is_argv_and_hugging_face_model_uses_hf_option(self):
        command = build_command(server(args={"port": 9001, "ctx-size": 65536,
                                             "jinja": True, "metrics": True}))
        self.assertEqual(command[:3], ["llama-server.exe", "-hf", "owner/model-gguf"])
        self.assertIn("-c", command)
        self.assertIn("65536", command)
        self.assertIn("--jinja", command)
        self.assertIn("--metrics", command)
        self.assertNotIn("shell", command)

    def test_metrics_parser_reads_only_known_finite_gauges(self):
        metrics = parse_metrics(
            "# HELP ignored\n"
            "llamacpp:prompt_tokens_seconds 42.25\n"
            "llamacpp:predicted_tokens_seconds 18.5\n"
            "llamacpp:requests_processing 0\n"
            'llamacpp:requests_processing{slot="1"} 1\n'
            "llamacpp:requests_deferred 2\n"
            "llamacpp:unrelated 900\n"
            "llamacpp:prompt_tokens_seconds NaN\n"
        )
        self.assertEqual(metrics, {
            "pp_tps": 42.25, "tg_tps": 18.5,
            "requests_processing": 1, "requests_deferred": 2,
        })

    def test_llama_timing_log_parser_reads_latest_prompt_and_generation_rates(self):
        lines = [
            "I slot print_timing: prompt processing, n_tokens = 9707, progress = 0.99, "
            "t = 21.96 s / 442.09 tokens per second",
            "I slot print_timing: id 0 | n_gen = 1018, tg = 33.58 t/s, tg_3s = 30.51 t/s",
            "I slot print_timing: prompt eval time = 22626.97 ms / 9769 tokens "
            "(2.32 ms per token, 431.74 tokens per second)",
            "I slot print_timing: id 0 | n_gen = 1122, tg = 33.57 t/s, tg_3s = 33.53 t/s",
        ]
        self.assertEqual(parse_llama_timing_logs(lines),
                         {"pp_tps": 431.74, "tg_tps": 33.57})

    def test_llama_timing_log_parser_reads_compact_live_generation_lines(self):
        lines = [
            "54.57.858.138 I slot print_timing: id 0 | task 42019 | "
            "n_gen = 2181, tg = 24.59 t/s, tg_3s = 24.83 t/s",
            "54.54.837.173 I slot print_timing: id 0 | task 42019 | "
            "n_gen = 2106, tg = 24.58 t/s, tg_3s = 25.11 t/s",
            "43.37.918.599 I slot print_timing: id 0 | task 39472 | "
            "prompt eval time = 1438.35 ms / 53 tokens "
            "(27.14 ms per token, 36.85 tokens per second)",
            "43.37.918.603 I slot print_timing: id 0 | task 39472 | "
            "eval time = 54221.44 ms / 1317 tokens "
            "(41.20 ms per token, 24.27 tokens per second)",
        ]
        self.assertEqual(parse_llama_timing_logs(lines),
                         {"pp_tps": 36.85, "tg_tps": 24.58})

    def test_output_events_update_speed_and_processing_state_without_endpoint_metrics(self):
        class Process:
            pid = 456
            def poll(self): return None

        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'{"is_sleeping":false}'

        controller = LlamaServerController()
        entry = server(args={"port": 9001})
        runtime = controller._entry(entry)
        runtime["process"] = Process()
        runtime["metrics"]["sleeping"] = True
        controller._log(
            runtime,
            "53.28.666.993 I slot launch_slot_: id 0 | task 42019 | processing task, is_child = 0")
        controller._log(
            runtime,
            "I slot print_timing: id 0 | task 42019 | n_gen = 100, tg = 24.59 t/s, tg_3s = 24.83 t/s")
        controller._log(
            runtime,
            "I slot print_timing: prompt eval time = 1438.35 ms / 53 tokens "
            "(27.14 ms per token, 36.85 tokens per second)")
        metrics = controller.snapshot(entry)["metrics"]
        self.assertEqual(metrics["activity_source"], "logs")
        self.assertTrue(metrics["sleeping"])
        self.assertTrue(metrics["activity_confirmed"])
        self.assertEqual(metrics["active_requests"], 1)
        self.assertEqual(metrics["values"]["pp_tps"], 36.85)
        self.assertEqual(metrics["values"]["tg_tps"], 24.59)
        opener = type("Opener", (), {
            "open": lambda self, url, timeout: Response()})()
        with patch("llama_server_controller.build_opener", return_value=opener):
            controller.poll_metrics(entry, poll_slots=False)
        metrics = controller.snapshot(entry)["metrics"]
        self.assertEqual(metrics["activity_source"], "logs")
        self.assertFalse(metrics["sleeping"])
        self.assertEqual(metrics["active_requests"], 1)
        self.assertEqual(metrics["values"]["pp_tps"], 36.85)
        self.assertEqual(metrics["values"]["tg_tps"], 24.59)

        controller._log(
            runtime,
            "43.37.921.293 I slot release: id 0 | task 42019 | stop processing: n_tokens = 98357")
        metrics = controller.snapshot(entry)["metrics"]
        self.assertEqual(metrics["active_requests"], 0)
        self.assertEqual(metrics["activity_source"], "logs")

    def test_ready_model_limit_switches_only_a_metrics_confirmed_idle_process(self):
        class Process:
            def __init__(self): self.alive = True; self.pid = 123
            def poll(self): return None if self.alive else 0

        controller = LlamaServerController()
        first = server(id="first")
        second = server(id="second", name="Second")
        starts, stops = [], []

        def fake_start(item, manager=None):
            runtime = controller._entry(item)
            runtime["process"] = Process()
            runtime["status"] = "running"
            runtime["metrics"] = {"enabled": True, "available": True,
                                  "values": {"requests_processing": 0},
                                  "sampled_at": 1, "sleeping": False}
            starts.append(item["id"])
            return controller.snapshot(item)

        def fake_stop(item):
            runtime = controller._entry(item)
            if runtime["process"]:
                runtime["process"].alive = False
            runtime["status"] = "stopped"
            stops.append(item["id"])
            return controller.snapshot(item)

        manager = {"max_active": 1, "mode": "switch", "idle_seconds": 60}
        with patch.object(controller, "start", side_effect=fake_start), \
             patch.object(controller, "stop", side_effect=fake_stop):
            controller.request_start("first", [first, second], manager)
            controller.request_start("second", [first, second], manager)
        self.assertEqual(starts, ["first", "second"])
        self.assertEqual(stops, ["first"])
        self.assertEqual(controller.snapshot(first)["status"], "suspended")
        self.assertEqual(controller.snapshot(second)["status"], "running")

    def test_ready_model_limit_uses_slots_without_metrics_and_does_not_count_sleeping_models(self):
        class Process:
            def __init__(self): self.alive = True; self.pid = 123
            def poll(self): return None if self.alive else 0

        controller = LlamaServerController()
        first = server(id="first")
        second = server(id="second", name="Second")
        first_runtime = controller._entry(first)
        first_runtime["process"] = Process()
        first_runtime["status"] = "running"
        first_runtime["metrics"].update(slots_available=True, active_requests=0)
        starts, stops = [], []

        def fake_start(item, manager=None):
            runtime = controller._entry(item)
            runtime["process"] = Process()
            runtime["status"] = "running"
            starts.append(item["id"])
            return controller.snapshot(item)

        def fake_stop(item):
            runtime = controller._entry(item)
            runtime["process"].alive = False
            runtime["status"] = "stopped"
            stops.append(item["id"])
            return controller.snapshot(item)

        manager = {"max_active": 1, "mode": "switch", "idle_seconds": 60}
        with patch.object(controller, "start", side_effect=fake_start), \
             patch.object(controller, "stop", side_effect=fake_stop):
            controller.request_start("second", [first, second], manager)
            first_runtime["process"] = Process()
            first_runtime["metrics"]["sleeping"] = True
            controller._entry(second)["process"].alive = False
            controller.request_start("second", [first, second], manager)
        self.assertEqual(stops, ["first"])
        self.assertEqual(starts, ["second", "second"])

    def test_native_sleep_starts_all_and_restarts_idle_excess_with_short_sleep(self):
        class Process:
            def __init__(self, pid): self.alive = True; self.pid = pid
            def poll(self): return None if self.alive else 0

        controller = LlamaServerController()
        first = server(id="first")
        second = server(id="second", name="Second")
        starts, stops = [], []

        def fake_start(item, manager=None):
            runtime = controller._entry(item)
            runtime["process"] = Process(len(starts) + 100)
            runtime["status"] = "running"
            runtime["metrics"]["sleeping"] = False
            starts.append((item["id"], manager["idle_seconds"]))
            runtime["standby_restart_pending"] = manager.get("_force_idle_seconds") is True
            return controller.snapshot(item)

        def fake_stop(item):
            stops.append(item["id"])
            controller._entry(item)["process"].alive = False
            return controller.snapshot(item)

        manager = {"max_active": 1, "mode": "native", "idle_seconds": 300}
        with patch.object(controller, "start", side_effect=fake_start), \
             patch.object(controller, "stop", side_effect=fake_stop):
            controller.reconcile([first, second], manager)
            first_runtime = controller._entry(first)
            first_runtime["metrics"].update(slots_available=True, active_requests=1)
            controller._entry(second)["metrics"].update(
                slots_available=True, active_requests=0)
            controller.reconcile([first, second], manager)
            controller.reconcile([first, second], manager)
        self.assertEqual(starts, [("first", 300), ("second", 300), ("second", 5)])
        self.assertEqual(stops, ["second"])
        self.assertEqual(controller.snapshot(first)["status"], "running")
        self.assertEqual(controller.snapshot(second)["status"], "running")
        self.assertTrue(controller.snapshot(second)["standby_pending"])

    def test_native_sleep_does_not_interrupt_active_servers_when_target_is_exceeded(self):
        class Process:
            def __init__(self, pid): self.alive = True; self.pid = pid
            def poll(self): return None if self.alive else 0

        controller = LlamaServerController()
        first, second = server(id="first"), server(id="second", name="Second")
        for item, pid, active_since in ((first, 101, 10.0), (second, 102, 20.0)):
            runtime = controller._entry(item)
            runtime["process"] = Process(pid)
            runtime["status"] = "running"
            runtime["active_since"] = active_since
            runtime["metrics"].update(slots_available=True, active_requests=1)
        stopped, restarted = [], []

        def stop(item):
            stopped.append(item["id"])
            controller._entry(item)["process"].alive = False
            return controller.snapshot(item)

        def start(item, manager):
            restarted.append((item["id"], manager["idle_seconds"]))
            runtime = controller._entry(item)
            runtime["process"] = Process(200)
            runtime["status"] = "starting"
            runtime["standby_restart_pending"] = True
            return controller.snapshot(item)

        with patch.object(controller, "stop", side_effect=stop), \
             patch.object(controller, "start", side_effect=start):
            controller.reconcile([first, second], {
                "max_active": 1, "mode": "native", "idle_seconds": 300,
            })
        self.assertEqual(stopped, [])
        self.assertEqual(restarted, [])
        self.assertEqual(controller.snapshot(first)["status"], "running")
        self.assertEqual(controller.snapshot(second)["status"], "running")

    def test_slot_activity_overrides_conflicting_metrics_when_selecting_victim(self):
        class Process:
            pid = 123
            def poll(self): return None

        controller = LlamaServerController()
        first = server(id="first")
        second = server(id="second", name="Second")
        runtime = controller._entry(first)
        runtime["process"] = Process()
        runtime["status"] = "running"
        runtime["metrics"].update(
            available=True, values={"requests_processing": 0},
            slots_available=True, active_requests=1)
        stopped = []
        with patch.object(controller, "stop", side_effect=lambda item: stopped.append(item["id"])), \
             patch.object(controller, "start") as start:
            controller.request_start("second", [first, second],
                                     {"max_active": 1, "mode": "switch", "idle_seconds": 60})
        self.assertEqual(stopped, [])
        start.assert_not_called()
        self.assertEqual(controller.snapshot(second)["status"], "suspended")

    def test_reconcile_serializes_concurrent_capacity_decisions(self):
        controller = LlamaServerController()
        entered = threading.Event()
        release = threading.Event()
        second_entered = threading.Event()
        calls = 0

        def blocked(*args):
            nonlocal calls
            calls += 1
            if calls == 1:
                entered.set()
                release.wait(2)
            else:
                second_entered.set()

        with patch.object(controller, "_reconcile", side_effect=blocked):
            first = threading.Thread(target=controller.reconcile, args=([],))
            second = threading.Thread(target=controller.reconcile, args=([],))
            first.start()
            self.assertTrue(entered.wait(1))
            second.start()
            self.assertFalse(second_entered.wait(.05))
            release.set()
            first.join(1)
            second.join(1)
        self.assertTrue(second_entered.is_set())

    def test_metrics_poll_is_loopback_only_and_clears_after_stop(self):
        class Process:
            pid = 456
            def poll(self): return None

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return self.body

        entry = server(args={"port": 9001, "ctx-size": 65536, "metrics": True})
        controller = LlamaServerController()
        runtime = controller._entry(entry)
        runtime["process"] = Process()
        runtime["standby_restart_pending"] = True
        opener = type("Opener", (), {"open": lambda self, url, timeout:
            Response(b'{"is_sleeping":true}') if url.endswith("/props") else
            Response(b'[{"is_processing":false}]') if url.endswith("/slots") else
            Response(b"llamacpp:prompt_tokens_seconds 32.5\n"
                     b"llamacpp:predicted_tokens_seconds 8.25\n")})()
        with patch("llama_server_controller.build_opener", return_value=opener) as build:
            controller.poll_metrics(entry)
        self.assertEqual(build.call_args.args[0].__class__.__name__, "ProxyHandler")
        self.assertEqual(build.call_args.args[0].proxies, {})
        snapshot = controller.snapshot(entry)
        self.assertTrue(snapshot["metrics"]["available"])
        self.assertTrue(snapshot["metrics"]["sleeping"])
        self.assertTrue(snapshot["metrics"]["slots_available"])
        self.assertEqual(snapshot["metrics"]["active_requests"], 0)
        self.assertFalse(snapshot["standby_pending"])
        self.assertEqual(snapshot["standby_error"], "")
        self.assertEqual(snapshot["metrics"]["values"]["pp_tps"], 32.5)
        runtime["process"] = None
        controller.poll_metrics(entry)
        self.assertFalse(controller.snapshot(entry)["metrics"]["available"])

    def test_unconfirmed_standby_transition_exits_going_to_sleep_state(self):
        class Process:
            pid = 456
            def poll(self): return None

        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'{"is_sleeping":false}'

        entry = server(args={"port": 9001})
        controller = LlamaServerController()
        runtime = controller._entry(entry)
        runtime.update(process=Process(), status="running",
                       standby_restart_pending=True, standby_restart_until=0.001)
        opener = type("Opener", (), {
            "open": lambda self, url, timeout: Response()})()
        with patch("llama_server_controller.build_opener", return_value=opener):
            controller.poll_metrics(entry, poll_slots=False)
        snapshot = controller.snapshot(entry)
        self.assertFalse(snapshot["standby_pending"])
        self.assertTrue(runtime["standby_restart_failed"])
        self.assertIn("Sleep was not confirmed", snapshot["standby_error"])

    def test_slot_poll_proves_idle_without_speed_metrics(self):
        class Process:
            pid = 456
            def poll(self): return None

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return self.body

        entry = server(args={"port": 9001, "ctx-size": 65536})
        controller = LlamaServerController()
        controller._entry(entry)["process"] = Process()
        urls = []

        def open_url(url, timeout):
            urls.append(url)
            if url.endswith("/props"):
                return Response(b'{"is_sleeping":false}')
            return Response(b'[{"is_processing":false},{"is_processing":true}]')

        opener = type("Opener", (), {"open": lambda self, url, timeout: open_url(url, timeout)})()
        with patch("llama_server_controller.build_opener", return_value=opener):
            controller.poll_metrics(entry)
        metrics = controller.snapshot(entry)["metrics"]
        self.assertTrue(metrics["slots_available"])
        self.assertEqual(metrics["active_requests"], 1)
        self.assertFalse(metrics["enabled"])
        self.assertFalse(metrics["available"])
        self.assertEqual(urls, ["http://127.0.0.1:9001/props",
                                "http://127.0.0.1:9001/slots"])

    def test_native_sleep_skips_slots_poll_unless_awake_count_exceeds_target(self):
        class Process:
            def __init__(self, pid): self.pid = pid
            def poll(self): return None

        controller = LlamaServerController()
        first = server(id="first")
        second = server(id="second", name="Second")
        first_runtime = controller._entry(first)
        second_runtime = controller._entry(second)
        first_runtime["process"] = Process(101)
        second_runtime["process"] = Process(102)
        self.assertFalse(controller.should_poll_slots(
            first, [first, second], {"mode": "native", "max_active": 2}))
        self.assertTrue(controller.should_poll_slots(
            first, [first, second], {"mode": "native", "max_active": 1}))
        second_runtime["standby_restart_pending"] = True
        self.assertTrue(controller.should_poll_slots(
            first, [first, second], {"mode": "native", "max_active": 1}))
        self.assertFalse(controller.should_poll_slots(
            second, [first, second], {"mode": "native", "max_active": 1}))
        self.assertTrue(controller.should_poll_slots(
            second, [first, second], {"mode": "switch", "max_active": 1}))

    def test_metrics_poll_can_read_props_without_resetting_native_idle_timer(self):
        class Process:
            pid = 456
            def poll(self): return None

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return self.body

        entry = server(args={"port": 9001, "ctx-size": 65536, "metrics": True})
        controller = LlamaServerController()
        runtime = controller._entry(entry)
        runtime["process"] = Process()
        runtime["logs"].append(
            "I slot print_timing: prompt processing, n_tokens = 9707, "
            "progress = 0.99, t = 21.96 s / 442.09 tokens per second")
        runtime["logs"].append(
            "I slot print_timing: id 0 | n_gen = 1018, tg = 33.58 t/s, tg_3s = 30.51 t/s")
        urls = []

        def open_url(url, timeout):
            urls.append(url)
            if url.endswith("/metrics"):
                return Response(b"llamacpp:requests_processing 2\n")
            return Response(b'{"is_sleeping":false}')

        opener = type("Opener", (), {"open": lambda self, url, timeout:
                                     open_url(url, timeout)})()
        with patch("llama_server_controller.build_opener", return_value=opener):
            controller.poll_metrics(entry, poll_slots=False)
        self.assertEqual(urls, ["http://127.0.0.1:9001/props",
                                "http://127.0.0.1:9001/metrics"])
        metrics = controller.snapshot(entry)["metrics"]
        self.assertFalse(metrics["slots_available"])
        self.assertEqual(metrics["active_requests"], 2)
        self.assertEqual(metrics["values"]["pp_tps"], 442.09)
        self.assertEqual(metrics["values"]["tg_tps"], 33.58)

    def test_local_model_uses_model_option(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "model.gguf"
            model.touch()
            command = build_command(server(model_path=str(model)))
            self.assertEqual(command[1:3], ["--model", str(model)])

    def test_local_split_and_projector_use_disk_without_hf(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "model-00001-of-00002.gguf"
            second = Path(folder) / "model-00002-of-00002.gguf"
            projector = Path(folder) / "mmproj-f16.gguf"
            for path in (model, second, projector):
                path.write_bytes(b"synthetic")
            selected = server(model_path=str(model), model_source="local", mmproj_path=str(projector),
                              model_directory=folder, download_model=False)
            command = build_command(selected)
            self.assertEqual(command[1:5], ["--model", str(model), "--mmproj", str(projector)])
            self.assertNotIn("-hf", command)
            self.assertFalse(selected["download_model"])

    def test_hf_requires_opt_in_and_cache_is_set_only_for_child_process(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "AI_MODELS"
            entry = server(model_directory=str(destination), download_model=False)
            with self.assertRaisesRegex(ValueError, "downloads are off"):
                build_command(entry)
            self.assertFalse(destination.exists())
            with patch("llama_server_controller.subprocess.Popen") as popen:
                denied = LlamaServerController().start(entry)
            self.assertEqual(denied["status"], "failed")
            popen.assert_not_called()
            self.assertFalse(destination.exists())
            entry["download_model"] = True
            entry["env"] = {"LLAMA_CACHE": str(Path(folder) / "wrong-cache")}
            with patch("llama_server_controller.subprocess.Popen", side_effect=OSError("synthetic launch")) as popen:
                result = LlamaServerController().start(entry)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(popen.call_args.kwargs["env"]["LLAMA_CACHE"], str(destination))
            self.assertTrue(destination.is_dir())
            self.assertNotEqual(os.environ.get("LLAMA_CACHE"), str(destination))

    def test_inventory_selects_only_complete_first_shard_and_nearby_projector(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            snapshot = root / "models--org--repo" / "snapshots" / "revision"
            quant = snapshot / "Q4_K"
            quant.mkdir(parents=True)
            (root / ".locks" / "repo").mkdir(parents=True)
            (root / ".locks" / "repo" / "ignored.gguf").write_bytes(b"x")
            (snapshot / "mmproj-f16.gguf").write_bytes(b"x")
            for index in (1, 2):
                (quant / f"model-{index:05d}-of-00002.gguf").write_bytes(b"x")
            (snapshot / "unfinished-00001-of-00002.gguf").write_bytes(b"x")
            (root / "one.gguf").write_bytes(b"x")
            inventory = list_models(str(root))
            self.assertEqual(len(inventory["models"]), 2)
            self.assertEqual(inventory["incomplete"], 1)
            split = next(model for model in inventory["models"] if "model-00001" in model["path"])
            self.assertEqual(split["label"], "org/repo · Q4_K · model (2 parts)")
            self.assertEqual(len(split["projectors"]), 1)
            self.assertIn("models--org--repo", [entry["name"] for entry in list_folders(str(root))["folders"]])

    def test_missing_library_does_not_create_it_and_relative_folder_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "AI_MODELS"
            self.assertTrue(list_models(str(missing))["missing"])
            self.assertFalse(missing.exists())
            with self.assertRaisesRegex(ValueError, "absolute"):
                model_directory("relative/models")

    def test_example_options_use_supported_short_and_long_flags(self):
        result = server(model_path="unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL", args={
            "port": 8081, "ctx-size": 131072, "parallel": 1, "cors-origins": "localhost",
            "load-mode": "mmap", "lazy-mode": "on", "override-tensor": "per_layer_token_embd=CPU",
            "n-gpu-layers": 99, "n-cpu-moe": 40, "no-mmproj-offload": True,
            "flash-attn": "on", "cache-type-k": "q8_0", "cache-type-v": "q8_0",
            "temp": 1.0, "top-p": 0.95, "top-k": 20, "min-p": 0.0,
            "reasoning-effort": "low", "reasoning-budget": 8192, "sleep-idle-seconds": 120,
        })
        command = build_command(result)
        self.assertEqual(command[1:3], ["-hf", result["model_path"]])
        for option, value in (("--cors-origins", "localhost"), ("--load-mode", "mmap"),
                              ("--lazy-mode", "on"), ("-ot", "per_layer_token_embd=CPU"),
                              ("-ngl", "99"), ("--n-cpu-moe", "40"), ("-c", "131072"),
                              ("-np", "1"), ("-fa", "on"), ("-ctk", "q8_0"),
                              ("-ctv", "q8_0"), ("--min-p", "0.0"),
                              ("--sleep-idle-seconds", "120")):
            with self.subTest(option=option):
                self.assertEqual(command[command.index(option)+1], value)
        self.assertIn("--no-mmproj-offload", command)
        self.assertNotIn("--hf", command)

    def test_discovery_prefers_saved_executable_then_bounded_common_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "llama-laptop" / "bin" / ("llama-server.exe" if os.name == "nt" else "llama-server")
            binary.parent.mkdir(parents=True)
            binary.touch()
            with patch("llama_server_controller.shutil.which", return_value=None), patch("llama_server_controller.Path.home", return_value=Path(folder)):
                self.assertEqual(find_llama_server_executable(), str(binary))
                self.assertEqual(find_llama_server_executable([{"executable": str(binary)}]), str(binary))

    @patch("llama_server_controller.subprocess.Popen", side_effect=OSError("bad executable"))
    def test_launch_failure_is_saved_for_webui(self, _popen):
        controller = LlamaServerController()
        result = controller.start(server())
        self.assertEqual(result["status"], "failed")
        self.assertIn("bad executable", result["error"])
        self.assertTrue(any("Launch failed:" in line for line in result["logs"]))

    def test_snapshot_marks_disabled_even_without_a_process(self):
        controller = LlamaServerController()
        result = controller.snapshot({**server(), "enabled": False})
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(result["pid"], None)

    def test_ps1_converter_expands_simple_variables_without_running_script(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bin").mkdir()
            script = root / "start-test.ps1"
            script.write_text(
                '$env:LLAMA_CACHE = "$PSScriptRoot\\models"\n'
                '$repo = "$env:LLAMA_CACHE\\repo"\n'
                '& "$PSScriptRoot\\bin\\llama-server.exe" `\n'
                '  --model "$repo\\model.gguf" `\n'
                '  --host 127.0.0.1 `\n'
                '  --port 9123 `\n'
                '  -c 32768\n',
                encoding="utf-8",
            )
            converted = _convert(script)
            self.assertEqual(converted["name"], "Start Test")
            self.assertEqual(converted["model_path"], str(root / "models" / "repo" / "model.gguf"))
            self.assertEqual(converted["args"]["port"], "9123")
            self.assertEqual(converted["args"]["ctx-size"], "32768")
            self.assertEqual(converted["executable"], str((root / "bin" / "llama-server.exe").resolve()))
            self.assertEqual(converted["env"], {"LLAMA_CACHE": str(root / "models")})


if __name__ == "__main__":
    unittest.main()
