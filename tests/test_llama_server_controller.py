"""Focused tests for safe llama-server argv construction and validation."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from llama_server_controller import LlamaServerController, build_command, find_llama_server_executable, validate_server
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
