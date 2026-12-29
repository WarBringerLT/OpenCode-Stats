"""Focused tests for safe llama-server argv construction and validation."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from llama_server_controller import LlamaServerController, build_command, find_llama_server_executable, validate_server
from scripts.import_llama_ps1 import _convert


def server(**overrides):
    value = {
        "id": "test-server",
        "name": "Local test",
        "executable": "llama-server.exe",
        "model_path": "owner/model-gguf",
        "host": "127.0.0.1",
        "args": {"port": 9001, "ctx-size": 65536, "jinja": True},
        "enabled": True,
        "desired_running": True,
    }
    value.update(overrides)
    return validate_server(value)


class LlamaServerControllerTests(unittest.TestCase):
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

    def test_validation_rejects_bad_fields_and_option_names(self):
        for changes in (
            {"name": ""},
            {"executable": ""},
            {"model_path": ""},
            {"args": {"bad flag": 1}},
            {"args": {"port": 70000}},
            {"args": {"ctx-size": 48000}},
            {"args": {"temp": 3}},
            {"args": {"top-k": -1}},
            {"args": {"top-p": 1.1}},
            {"args": {"reasoning-budget": -1}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_server({**server(), **changes})

    def test_command_is_argv_and_hugging_face_model_uses_hf_option(self):
        command = build_command(server())
        self.assertEqual(command[:3], ["llama-server.exe", "-hf", "owner/model-gguf"])
        self.assertIn("-c", command)
        self.assertIn("65536", command)
        self.assertIn("--jinja", command)
        self.assertNotIn("shell", command)

    def test_local_model_uses_model_option(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "model.gguf"
            model.touch()
            command = build_command(server(model_path=str(model)))
            self.assertEqual(command[1:3], ["--model", str(model)])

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
