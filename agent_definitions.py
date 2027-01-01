"""Syntactic, OS-agnostic validation and wire conversion for agent-hosted definitions."""
from __future__ import annotations

from copy import deepcopy
import math
import re
import secrets

from llama_server_controller import DEFAULT_ARGS, is_hf_repo

# Shape rules mirror llama_server_controller.validate_server so stored definitions stay
# consistent. The agent's local policy (executable approvals, model roots, SAFE_ARGS,
# bind hosts) is authoritative and deliberately NOT duplicated here; the agent
# re-validates on its own OS and refuses nonconforming definitions with a failed result.
ARG_NAME = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
DEFINITION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
AGENT_ID = re.compile(r"[0-9a-f]{64}")
WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
RESERVED_ARGS = frozenset({"host", "model", "hf", "hf-repo"})
INTEGER_STRING_KEYS = frozenset({
    "port", "ctx-size", "parallel", "reasoning-budget", "top-k", "n-gpu-layers",
    "n-cpu-moe", "sleep-idle-seconds", "image-max-tokens", "image-min-tokens"})
FLOAT_STRING_KEYS = frozenset({"temp", "top-p", "min-p"})
REASONING_EFFORTS = frozenset({
    "default", "auto", "minimal", "low", "medium", "high", "xhigh", "max"})
MAX_PATH_LENGTH = 2048


def is_remote_target(value: object) -> bool:
    """True iff value is a str of exactly 64 lowercase hex chars (an approved agent identity)."""
    return isinstance(value, str) and AGENT_ID.fullmatch(value) is not None


def remote_path_problem(value: object, *, require_gguf: bool = False) -> str | None:
    """Return None if value is an acceptable OS-agnostic absolute path string, otherwise a
    short human-readable problem string.

    String-shape only, never the filesystem: on the Windows dashboard a POSIX path such as
    /home/user/models.gguf is NOT "absolute" under pathlib semantics. Leading/trailing
    whitespace is tolerated (callers store the stripped value); length bounds apply to the
    raw string. The agent re-validates authoritatively on its own OS."""
    if not isinstance(value, str):
        return "Path must be text."
    if len(value) > MAX_PATH_LENGTH:
        return f"Path must be at most {MAX_PATH_LENGTH} characters."
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        return "Path cannot contain control characters."
    path = value.strip()
    if not path:
        return "Path cannot be blank."
    if path.startswith("~"):
        return "Path cannot start with ~."
    if path.startswith("\\\\") or path.startswith("//"):
        return "Network share (UNC) paths are not supported."
    if not path.startswith("/") and not WINDOWS_ABSOLUTE.match(path):
        return "Enter an absolute path (POSIX /... or a drive letter like C:\\...)."
    if require_gguf and not path.lower().endswith(".gguf"):
        return "Model files must use the .gguf extension."
    return None


def _clean_args(args: object) -> dict:
    """Normalize user-supplied advanced arguments with the local validate_server shape
    rules. The caller merges DEFAULT_ARGS afterwards, exactly like validate_server."""
    if not isinstance(args, dict) or len(args) > 100:
        raise ValueError("Advanced arguments must be an object with at most 100 options.")
    clean = {}
    for key, item in args.items():
        if not isinstance(key, str) or not ARG_NAME.fullmatch(key):
            raise ValueError(f"Invalid argument name: {key!s}")
        if key in RESERVED_ARGS:
            raise ValueError(f"Use the dedicated field instead of --{key}.")
        if key in INTEGER_STRING_KEYS and isinstance(item, str) and re.fullmatch(r"-?\d+", item):
            item = int(item)
        if key in FLOAT_STRING_KEYS and isinstance(item, str):
            try:
                item = float(item)
            except ValueError:
                pass
        if item is None or isinstance(item, dict):
            raise ValueError(f"Argument --{key} must have a simple value.")
        if key == "metrics" and not isinstance(item, bool):
            raise ValueError("metrics must be a checkbox value.")
        if isinstance(item, list):
            if not item or len(item) > 64:
                raise ValueError(f"Argument --{key} needs 1–64 values.")
            nested = isinstance(item[0], list)
            if nested and (len(item) > 32 or any(not isinstance(group, list)
                                                  or not 1 <= len(group) <= 16
                                                  for group in item)):
                raise ValueError(f"Repeated argument --{key} has an invalid value group.")
            groups = item if nested else [item]
            for group in groups:
                if any(isinstance(value, (list, dict, bool)) or value is None
                       or not isinstance(value, (str, int, float)) for value in group):
                    raise ValueError(f"Argument --{key} values must be text or numbers.")
                if any(isinstance(value, str) and (len(value) > 2048 or "\x00" in value)
                       for value in group):
                    raise ValueError(f"Argument --{key} contains an oversized or invalid value.")
                if any(isinstance(value, float) and not math.isfinite(value) for value in group):
                    raise ValueError(f"Argument --{key} values must be finite.")
            clean[key] = item
            continue
        if isinstance(item, str) and (len(item) > 2048 or "\x00" in item):
            raise ValueError(f"Argument --{key} is too long or contains a null byte.")
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            if not math.isfinite(item):
                raise ValueError(f"Argument --{key} must be finite.")
            clean[key] = item
        elif isinstance(item, (str, bool)):
            clean[key] = item
        else:
            raise ValueError(f"Argument --{key} has an unsupported value.")
    return clean


def _check_arg_bounds(clean: dict) -> None:
    """Numeric-bound checks from validate_server. The caller merges DEFAULT_ARGS first, so
    port/ctx-size/parallel/reasoning-budget/temp/top-k/top-p/reasoning-effort are always
    present and always checked. args["port"] keeps the agent's stricter 1024–65535 range as
    an early dashboard failure (local allows 1–65535; the agent policy enforces 1024–65535)."""
    if "port" in clean and (isinstance(clean["port"], bool) or not isinstance(clean["port"], int)
                            or not 1024 <= clean["port"] <= 65535):
        raise ValueError("Port must be an integer from 1024 to 65535.")
    if ("ctx-size" in clean and (isinstance(clean["ctx-size"], bool)
            or not isinstance(clean["ctx-size"], int)
            or not 0 <= clean["ctx-size"] <= 2_147_483_647)):
        raise ValueError("Context size must be an integer from 0 to 2147483647.")
    if ("parallel" in clean and (isinstance(clean["parallel"], bool)
            or not isinstance(clean["parallel"], int) or not 1 <= clean["parallel"] <= 1024)):
        raise ValueError("Parallel must be an integer from 1 to 1024.")
    if ("reasoning-budget" in clean and (isinstance(clean["reasoning-budget"], bool)
            or not isinstance(clean["reasoning-budget"], int)
            or clean["reasoning-budget"] < -1)):
        raise ValueError("Reasoning budget must be -1 (unlimited) or a non-negative integer.")
    if ("temp" in clean and (isinstance(clean["temp"], bool)
            or not isinstance(clean["temp"], (int, float)) or not 0 <= clean["temp"] <= 2)):
        raise ValueError("Temperature must be a number between 0 and 2.")
    if ("top-k" in clean and (isinstance(clean["top-k"], bool) or not isinstance(clean["top-k"], int)
            or clean["top-k"] < 0)):
        raise ValueError("Top-k must be a non-negative integer.")
    if ("top-p" in clean and (isinstance(clean["top-p"], bool)
            or not isinstance(clean["top-p"], (int, float)) or not 0 <= clean["top-p"] <= 1)):
        raise ValueError("Top-p must be a number between 0 and 1.")
    if "reasoning-effort" in clean:
        effort = clean["reasoning-effort"]
        if not isinstance(effort, str) or effort.lower() not in REASONING_EFFORTS:
            raise ValueError("Reasoning effort must be a supported llama-server effort level.")
        clean["reasoning-effort"] = effort.lower()
    gpu_layers = clean.get("n-gpu-layers")
    if gpu_layers is not None and (
            isinstance(gpu_layers, bool) or not isinstance(gpu_layers, (str, int))
            or (isinstance(gpu_layers, int) and gpu_layers < 0)
            or (isinstance(gpu_layers, str) and gpu_layers.lower() not in {"auto", "all"}
                and not re.fullmatch(r"\d+", gpu_layers))):
        raise ValueError("GPU layers must be a non-negative integer, auto, or all.")
    for key, minimum in (("n-cpu-moe", 0), ("sleep-idle-seconds", -1)):
        if key in clean and (isinstance(clean[key], bool) or not isinstance(clean[key], int)
                             or clean[key] < minimum):
            raise ValueError(f"{key} must be an integer of at least {minimum}.")
    if ("min-p" in clean and (isinstance(clean["min-p"], bool)
            or not isinstance(clean["min-p"], (int, float)) or not 0 <= clean["min-p"] <= 1)):
        raise ValueError("Min-p must be a number between 0 and 1.")
    for key in ("cors-origins", "override-tensor"):
        if key in clean and not isinstance(clean[key], str):
            raise ValueError(f"{key} must be text.")
    if "no-mmproj-offload" in clean and not isinstance(clean["no-mmproj-offload"], bool):
        raise ValueError("no-mmproj-offload must be a checkbox value.")


def _normalize_remote_definition(value: object, agent_id: object) -> dict:
    """Field-for-field shape mirror of validate_server's persisted definition, with the
    OS-specific work (executable inspection, model stat, model_directory lookup) omitted:
    those are re-done authoritatively by the agent on its own OS."""
    if not isinstance(value, dict):
        raise ValueError("Server settings must be an object.")
    if not is_remote_target(agent_id):
        raise ValueError("The selected agent identity is not valid.")
    definition_id = value.get("id")
    if not isinstance(definition_id, str) or not DEFINITION_ID.fullmatch(definition_id):
        definition_id = secrets.token_urlsafe(12)
    name = value.get("name")
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 64
            or any(ord(char) < 32 for char in name)):
        raise ValueError("Enter a server name (1–64 characters).")
    executable = value.get("executable")
    problem = remote_path_problem(executable)
    if problem:
        raise ValueError(problem)
    source = value.get("model_source") or "local"
    download = value.get("download_model", False)
    if source not in ("local", "huggingface"):
        raise ValueError("Choose a local GGUF or an explicitly permitted Hugging Face download.")
    model_path = value.get("model_path")
    if source == "huggingface":
        if download is not True or not isinstance(model_path, str) or not is_hf_repo(model_path.strip()):
            raise ValueError("Remote downloads need a Hugging Face org/repo:quant and explicit permission.")
    else:
        if download:
            raise ValueError("Downloaded GGUF files do not need download permission.")
        download = False
        problem = remote_path_problem(model_path, require_gguf=True)
        if problem:
            raise ValueError(problem)
    host = value.get("host", "127.0.0.1")
    if (not isinstance(host, str) or not host.strip() or len(host) > 253
            or any(ord(char) < 32 for char in host)):
        raise ValueError("Enter a valid host.")
    for key in ("enabled", "desired_running"):
        if key in value and not isinstance(value[key], bool):
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be true or false.")
    # The port lives only in args["port"] (the agent reads args.get("port", 8080) and never a
    # top-level "port"). Merge the local DEFAULT_ARGS exactly like validate_server, then
    # enforce the remote bounds; a user-supplied top-level "port" is ignored, as locally.
    clean_args = {**DEFAULT_ARGS, **_clean_args(value.get("args", {}))}
    _check_arg_bounds(clean_args)
    mmproj = value.get("mmproj_path") or ""
    if not isinstance(mmproj, str):
        raise ValueError("Projector path must be text.")
    mmproj = mmproj.strip()
    if mmproj:
        problem = remote_path_problem(mmproj, require_gguf=True)
        if problem:
            raise ValueError(problem)
        if "mmproj" in clean_args:
            raise ValueError("Choose only one projector option.")
    env = value.get("env", {})
    if not isinstance(env, dict) or env:
        raise ValueError("Environment variables are not supported on remote agents.")
    directory = value.get("model_directory")
    if directory is None or directory == "":
        clean_directory = ""
    else:
        problem = remote_path_problem(directory)
        if problem:
            raise ValueError(problem)
        clean_directory = directory.strip()
    if source == "huggingface" and (not clean_directory or mmproj):
        raise ValueError("Remote downloads need an agent-local cache folder and no separate projector.")
    return {
        "id": definition_id,
        "execution_target": agent_id,
        "name": name.strip(),
        "executable": executable.strip(),
        "model_path": model_path.strip(),
        "model_source": source,
        "model_directory": clean_directory,
        "download_model": download,
        "mmproj_path": mmproj,
        "host": host.strip(),
        "args": clean_args,
        "env": {},
        "enabled": value.get("enabled", True) is True,
        "desired_running": value.get("desired_running", True) is True,
    }


def validate_remote_definition(value: object, agent_id: object) -> dict:
    """Validate a raw definition dict intended for host agent_id and return a NEW normalized
    dict to persist. Raises ValueError with a short user-safe message on any problem, never
    another exception, and never touches the filesystem."""
    try:
        return _normalize_remote_definition(value, agent_id)
    except ValueError:
        raise
    except Exception:
        raise ValueError("The server definition could not be validated.") from None


def wire_definition(server: dict) -> dict:
    """Convert a stored dashboard definition to the agent wire form. The agent policy
    requires execution_target local/missing and empty env; downloads are only
    allowed through agent-local policy. The port rides in args["port"] (the agent never reads a
    top-level "port"); mmproj_path/model_directory ride along only when non-empty.
    Never mutates the input."""
    wire = {
        "id": server.get("id"),
        "name": server.get("name"),
        "executable": server.get("executable"),
        "model_path": server.get("model_path"),
        "host": server.get("host", "127.0.0.1"),
        "args": deepcopy(server.get("args", {})),
        "enabled": server.get("enabled", True),
        "desired_running": server.get("desired_running", True),
        "execution_target": "local",
        "env": {},
        "download_model": server.get("download_model", False),
        "model_source": server.get("model_source", "local"),
    }
    mmproj = server.get("mmproj_path") or ""
    if mmproj:
        wire["mmproj_path"] = mmproj
    directory = server.get("model_directory") or ""
    if directory:
        wire["model_directory"] = directory
    return wire


def host_candidates(servers, agent_id):
    """All dicts in servers whose execution_target == agent_id, in input order."""
    return [server for server in servers if server.get("execution_target") == agent_id]
