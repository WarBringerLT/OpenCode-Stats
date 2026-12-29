"""Lifecycle management for locally configured llama-server processes."""
from __future__ import annotations

from collections import deque
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

from model_library import default_model_directory, model_directory


DEFAULT_ARGS = {
    "ctx-size": 65536,
    "port": 8080,
    "parallel": 1,
    "temp": 0.8,
    "top-k": 40,
    "top-p": 0.95,
    "reasoning-effort": "low",
    "reasoning-budget": 16384,
}
SHORT_OPTIONS = {"n-gpu-layers": "-ngl", "ctx-size": "-c", "parallel": "-np",
                 "flash-attn": "-fa", "cache-type-k": "-ctk", "cache-type-v": "-ctv",
                 "override-tensor": "-ot"}
ARG_NAME = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
MAX_LOG_LINES = 200
RESTART_BACKOFF = 30
ERROR_HINTS = (
    "failed to load model", "not enough memory", "out of memory",
    "failed to allocate", "error loading model", "error: ",
)
READY_HINTS = ("listening on", "server is listening", "main: server is listening")
HF_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*(?::[A-Za-z0-9._-]+)?$")


def is_hf_repo(value: str) -> bool:
    return bool(HF_REPO.fullmatch(value))


def validate_server(value: object) -> dict:
    """Validate and normalize the persisted, user-editable server definition."""
    if not isinstance(value, dict):
        raise ValueError("Server settings must be an object.")
    name = value.get("name")
    executable = value.get("executable")
    model_path = value.get("model_path")
    host = value.get("host", "127.0.0.1")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or any(ord(c) < 32 for c in name):
        raise ValueError("Enter a server name (1–64 characters).")
    if not isinstance(executable, str) or not executable.strip() or len(executable) > 1024:
        raise ValueError("Choose a llama-server executable.")
    if not isinstance(model_path, str) or not model_path.strip() or len(model_path) > 2048:
        raise ValueError("Enter a model file path or Hugging Face model identifier.")
    if any("\x00" in item for item in (executable, model_path)):
        raise ValueError("Executable and model paths cannot contain null bytes.")
    if not isinstance(host, str) or not host.strip() or len(host) > 253 or any(ord(c) < 32 for c in host):
        raise ValueError("Enter a valid host.")
    for key in ("enabled", "desired_running"):
        if key in value and not isinstance(value[key], bool):
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be true or false.")
    args = value.get("args", {})
    if not isinstance(args, dict) or len(args) > 100:
        raise ValueError("Advanced arguments must be an object with at most 100 options.")
    clean_args = {}
    for key, item in args.items():
        if not isinstance(key, str) or not ARG_NAME.fullmatch(key):
            raise ValueError(f"Invalid argument name: {key!s}")
        if key in {"host", "model", "hf", "hf-repo"}:
            raise ValueError(f"Use the dedicated field instead of --{key}.")
        if key in {"port", "ctx-size", "parallel", "reasoning-budget", "top-k", "n-gpu-layers", "n-cpu-moe", "sleep-idle-seconds", "image-max-tokens", "image-min-tokens"} and isinstance(item, str) and re.fullmatch(r"-?\d+", item):
            item = int(item)
        if key in {"temp", "top-p", "min-p"} and isinstance(item, str):
            try:
                item = float(item)
            except ValueError:
                pass
        if isinstance(item, (dict, list)) or item is None:
            raise ValueError(f"Argument --{key} must have a simple value.")
        if isinstance(item, str) and (len(item) > 2048 or "\x00" in item):
            raise ValueError(f"Argument --{key} is too long or contains a null byte.")
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            if not math.isfinite(item):
                raise ValueError(f"Argument --{key} must be finite.")
            clean_args[key] = item
        elif isinstance(item, (str, bool)):
            clean_args[key] = item
        else:
            raise ValueError(f"Argument --{key} has an unsupported value.")
    clean_args = {**DEFAULT_ARGS, **clean_args}
    env = value.get("env", {})
    if not isinstance(env, dict) or len(env) > 64:
        raise ValueError("Environment settings must be an object with at most 64 variables.")
    clean_env = {}
    for key, item in env.items():
        if not isinstance(key, str) or not ENV_NAME.fullmatch(key):
            raise ValueError(f"Invalid environment variable name: {key!s}")
        if not isinstance(item, str) or len(item) > 4096 or "\x00" in item:
            raise ValueError(f"Environment variable {key} must be text of at most 4096 characters.")
        clean_env[key] = item
    source = value.get("model_source")
    if source is None:
        source = "huggingface" if is_hf_repo(model_path.strip()) else "local"
    if source not in {"local", "huggingface"}:
        raise ValueError("Choose a local GGUF or a Hugging Face repository.")
    if source == "huggingface" and not is_hf_repo(model_path.strip()):
        raise ValueError("Hugging Face models use org/repo or org/repo:quant.")
    download = value.get("download_model", False)
    if not isinstance(download, bool):
        raise ValueError("Download permission must be a checkbox value.")
    directory = model_directory(value.get("model_directory") or clean_env.get("LLAMA_CACHE"))
    mmproj = value.get("mmproj_path", "")
    if not isinstance(mmproj, str) or len(mmproj) > 2048 or "\x00" in mmproj:
        raise ValueError("Projector path must be local text.")
    if mmproj and (source != "local" or "mmproj" in clean_args):
        raise ValueError("Choose a local model and only one projector option.")
    if "port" not in clean_args or isinstance(clean_args["port"], bool) or not isinstance(clean_args["port"], int) or not 1 <= clean_args["port"] <= 65535:
        raise ValueError("Port must be an integer from 1 to 65535.")
    if (isinstance(clean_args["ctx-size"], bool) or not isinstance(clean_args["ctx-size"], int)
            or clean_args["ctx-size"] not in {8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576}):
        raise ValueError("Context size must be one of 8K, 16K, 32K, 64K, 128K, 256K, 512K, or 1024K.")
    if isinstance(clean_args["parallel"], bool) or not isinstance(clean_args["parallel"], int) or not 1 <= clean_args["parallel"] <= 1024:
        raise ValueError("Parallel must be an integer from 1 to 1024.")
    if isinstance(clean_args["reasoning-budget"], bool) or not isinstance(clean_args["reasoning-budget"], int) or clean_args["reasoning-budget"] < 0:
        raise ValueError("Reasoning budget must be a non-negative integer.")
    if isinstance(clean_args.get("temp", DEFAULT_ARGS["temp"]), bool) or not isinstance(clean_args.get("temp", DEFAULT_ARGS["temp"]), (int, float)) or not 0 <= clean_args.get("temp", DEFAULT_ARGS["temp"]) <= 2:
        raise ValueError("Temperature must be a number between 0 and 2.")
    if isinstance(clean_args.get("top-k", DEFAULT_ARGS["top-k"]), bool) or not isinstance(clean_args.get("top-k", DEFAULT_ARGS["top-k"]), int) or clean_args.get("top-k", DEFAULT_ARGS["top-k"]) < 0:
        raise ValueError("Top-k must be a non-negative integer.")
    if isinstance(clean_args.get("top-p", DEFAULT_ARGS["top-p"]), bool) or not isinstance(clean_args.get("top-p", DEFAULT_ARGS["top-p"]), (int, float)) or not 0 <= clean_args.get("top-p", DEFAULT_ARGS["top-p"]) <= 1:
        raise ValueError("Top-p must be a number between 0 and 1.")
    effort = clean_args["reasoning-effort"]
    if not isinstance(effort, str) or effort.lower() not in {"auto", "low", "medium", "high"}:
        raise ValueError("Reasoning effort must be Auto, Low, Medium, or High.")
    clean_args["reasoning-effort"] = effort.lower()
    for key, minimum in (("n-cpu-moe", 0), ("sleep-idle-seconds", -1)):
        if key in clean_args and (isinstance(clean_args[key], bool) or not isinstance(clean_args[key], int) or clean_args[key] < minimum):
            raise ValueError(f"{key} must be an integer of at least {minimum}.")
    if "min-p" in clean_args and (isinstance(clean_args["min-p"], bool) or not isinstance(clean_args["min-p"], (int, float)) or not 0 <= clean_args["min-p"] <= 1):
        raise ValueError("Min-p must be a number between 0 and 1.")
    for key in ("cors-origins", "override-tensor"):
        if key in clean_args and not isinstance(clean_args[key], str):
            raise ValueError(f"{key} must be text.")
    if "no-mmproj-offload" in clean_args and not isinstance(clean_args["no-mmproj-offload"], bool):
        raise ValueError("no-mmproj-offload must be a checkbox value.")
    return {
        "id": value.get("id"),
        "name": name.strip(),
        "executable": executable.strip(),
        "model_path": model_path.strip(),
        "model_source": source,
        "model_directory": str(directory),
        "download_model": download if source == "huggingface" else False,
        "mmproj_path": mmproj.strip(),
        "host": host.strip(),
        "args": clean_args,
        "env": clean_env,
        "enabled": value.get("enabled", True) is True,
        "desired_running": value.get("desired_running", True) is True,
    }


def build_command(server: dict) -> list[str]:
    """Build argv without a shell; model identifiers use llama.cpp's -hf option."""
    executable = str(Path(server["executable"]).expanduser())
    raw_model = str(server["model_path"]).strip()
    model = str(Path(raw_model).expanduser())
    args = server["args"]
    command = [executable]
    source = server["model_source"]
    if source == "local" and Path(model).is_file():
        command.extend(["--model", model])
        if server.get("mmproj_path"):
            projector = Path(server["mmproj_path"]).expanduser()
            if not projector.is_file():
                raise ValueError(f"Projector file was not found: {projector}")
            command.extend(["--mmproj", str(projector)])
    elif source == "huggingface":
        if not server["download_model"]:
            raise ValueError("Hugging Face downloads are off. Edit this server to choose a model folder and allow downloading, or select a local GGUF.")
        command.extend(["-hf", raw_model])
    else:
        raise ValueError(f"Model file was not found: {model}")
    command.extend(["--host", server["host"]])
    for key, value in args.items():
        option = SHORT_OPTIONS.get(key, f"--{key}")
        if isinstance(value, bool):
            if value:
                command.append(option)
        elif value != "":
            command.extend([option, str(value)])
    return command


def find_llama_server_executable(servers: list[dict] | None = None) -> str:
    """Check saved definitions, PATH and a small fixed set of local folders; never scan recursively."""
    for server in servers or []:
        candidate = server.get("executable", "")
        if isinstance(candidate, str) and Path(candidate).expanduser().is_file():
            return candidate
    installed = shutil.which("llama-server.exe" if os.name == "nt" else "llama-server")
    if installed:
        return installed
    filename = "llama-server.exe" if os.name == "nt" else "llama-server"
    home = Path.home()
    for root in (Path.cwd(), Path.cwd().parent, home / "llama.cpp", home / "llama-laptop",
                 home / "Downloads" / "llama.cpp", home / "Documents" / "llama.cpp"):
        for folder in (root, root / "bin", root / "build" / "bin", root / "build" / "bin" / "Release"):
            candidate = folder / filename
            if candidate.is_file():
                return str(candidate)
    return ""


class LlamaServerController:
    """Own process handles and bounded console output for configured servers."""

    def __init__(self, logger=None):
        self.logger = logger
        self._lock = threading.RLock()
        self._runtime: dict[str, dict] = {}

    def _entry(self, server: dict) -> dict:
        with self._lock:
            return self._runtime.setdefault(server["id"], {
                "status": "stopped", "process": None, "logs": deque(maxlen=MAX_LOG_LINES),
                "error": "", "retry_at": 0.0, "launched_at": 0.0,
            })

    def _log(self, runtime: dict, line: str) -> None:
        line = line.rstrip()
        if not line:
            return
        runtime["logs"].append(line[:2000])
        if any(hint in line.lower() for hint in ERROR_HINTS):
            runtime["error"] = line[:2000]
            if runtime["process"] and runtime["process"].poll() is None:
                runtime["status"] = "failed"
                try:
                    runtime["process"].terminate()
                except OSError:
                    pass
            if self.logger:
                self.logger.warning("llama-server reported an error: %s", line[:1000])
        elif any(hint in line.lower() for hint in READY_HINTS) and runtime["status"] == "starting":
            runtime["status"] = "running"

    def _read_output(self, server_id: str, process: subprocess.Popen) -> None:
        try:
            for line in iter(process.stdout.readline, ""):
                with self._lock:
                    runtime = self._runtime.get(server_id)
                    if runtime is None or runtime["process"] is not process:
                        continue
                    self._log(runtime, line)
        except (OSError, ValueError):
            pass

    def _watch_exit(self, server_id: str, process: subprocess.Popen) -> None:
        code = process.wait()
        with self._lock:
            runtime = self._runtime.get(server_id)
            if runtime is None or runtime["process"] is not process:
                return
            if runtime["status"] != "stopping":
                if code:
                    runtime["error"] = runtime["error"] or f"llama-server exited with code {code}."
                    runtime["status"] = "failed"
                    if self.logger:
                        self.logger.warning("llama-server %s exited with code %s", server_id, code)
                else:
                    runtime["status"] = "stopped"
            runtime["retry_at"] = time.monotonic() + RESTART_BACKOFF
            runtime["process"] = None

    def start(self, server: dict) -> dict:
        server = validate_server(server)
        server_id = server.get("id")
        if not isinstance(server_id, str) or not server_id:
            raise ValueError("Server id is required.")
        runtime = self._entry(server)
        with self._lock:
            process = runtime["process"]
            if process is not None and process.poll() is None:
                return self.snapshot(server)
            runtime["error"] = ""
            runtime["status"] = "starting"
        try:
            command = build_command(server)
            env = {**os.environ, **server.get("env", {})}
            if server["model_source"] == "huggingface":
                destination = model_directory(server["model_directory"])
                destination.mkdir(parents=True, exist_ok=True)
                if not destination.is_dir():
                    raise ValueError(f"Model download folder is not a directory: {destination}")
                env["LLAMA_CACHE"] = str(destination)
            kwargs = {
                "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT, "text": True, "encoding": "utf-8",
                "errors": "replace", "bufsize": 1, "close_fds": True,
                "env": env,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            process = subprocess.Popen(command, **kwargs)
            with self._lock:
                runtime["process"] = process
                runtime["launched_at"] = time.monotonic()
                runtime["status"] = "starting"
                runtime["error"] = ""
            threading.Thread(target=self._read_output, args=(server_id, process),
                             daemon=True, name=f"llama-output-{server_id[:8]}").start()
            threading.Thread(target=self._watch_exit, args=(server_id, process),
                             daemon=True, name=f"llama-watch-{server_id[:8]}").start()
        except (OSError, ValueError) as exc:
            with self._lock:
                runtime["status"] = "failed"
                runtime["error"] = str(exc)[:2000]
                runtime["logs"].append(f"Launch failed: {runtime['error']}")
                runtime["retry_at"] = time.monotonic() + RESTART_BACKOFF
            if self.logger:
                self.logger.exception("Could not start llama-server %s", server_id)
        return self.snapshot(server)

    def stop(self, server: dict) -> dict:
        runtime = self._entry(server)
        with self._lock:
            process = runtime["process"]
            if process is None or process.poll() is not None:
                runtime["status"] = "stopped"
                runtime["process"] = None
                return self.snapshot(server)
            runtime["status"] = "stopping"
        try:
            process.terminate()
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        except OSError as exc:
            with self._lock:
                runtime["error"] = str(exc)[:2000]
                runtime["status"] = "failed"
        if process.poll() is not None:
            with self._lock:
                if runtime["process"] is process:
                    runtime["process"] = None
                    runtime["status"] = "stopped"
        return self.snapshot(server)

    def restart(self, server: dict) -> dict:
        self.stop(server)
        return self.start(server)

    def reconcile(self, servers: list[dict]) -> None:
        active = set()
        for server in servers:
            server_id = server.get("id")
            if not isinstance(server_id, str):
                continue
            active.add(server_id)
            runtime = self._entry(server)
            with self._lock:
                process = runtime["process"]
                running = process is not None and process.poll() is None
                retry_at = runtime["retry_at"]
            if not server.get("enabled") or not server.get("desired_running"):
                if running:
                    self.stop(server)
                elif not server.get("enabled"):
                    with self._lock:
                        runtime["status"] = "disabled"
            elif not running and time.monotonic() >= retry_at:
                self.start(server)
        with self._lock:
            stale = [sid for sid in self._runtime if sid not in active]
        for server_id in stale:
            self.forget(server_id)

    def snapshot(self, server: dict) -> dict:
        with self._lock:
            runtime = self._runtime.get(server["id"])
            if runtime is None:
                status = "disabled" if not server.get("enabled") else "stopped"
                pid, logs, error = None, [], ""
            else:
                process = runtime["process"]
                alive = process is not None and process.poll() is None
                status = runtime["status"]
                if not server.get("enabled"):
                    status = "disabled"
                elif alive and status in {"stopped", "failed"} and not runtime["error"]:
                    status = "running"
                pid = process.pid if alive else None
                logs = list(runtime["logs"])
                error = runtime["error"]
            return {**server, "status": status, "pid": pid, "logs": logs, "error": error}

    def forget(self, server_id: str) -> None:
        with self._lock:
            runtime = self._runtime.pop(server_id, None)
        if runtime and runtime["process"] is not None and runtime["process"].poll() is None:
            try:
                runtime["process"].terminate()
            except OSError:
                pass
