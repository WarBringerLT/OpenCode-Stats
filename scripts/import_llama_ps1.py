"""Convert llama-server PowerShell launch scripts into importable JSON.

This is a deliberately limited static parser. It never runs the supplied
PowerShell scripts or evaluates PowerShell expressions.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys


ALIASES = {
    "-m": "model",
    "-c": "ctx-size",
    "-np": "parallel",
    "-ngl": "n-gpu-layers",
    "-fa": "flash-attn",
    "-ctk": "cache-type-k",
    "-ctv": "cache-type-v",
    "-ot": "override-tensor",
}
NAME_LINE = re.compile(r"^\s*#\s*(?:HomeVault\s+)?(?:laptop\s+)?model\s+server\s*-\s*(.+?)\s*$", re.I)
ASSIGNMENT = re.compile(r'^\s*\$(?:(env):)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"([^"]*)"\s*$', re.I)
TOKEN = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
OPTION = re.compile(r"^--?([A-Za-z][A-Za-z0-9-]*)$")


def _expand(value: str, variables: dict[str, str], script_dir: Path) -> str:
    value = value.replace("$PSScriptRoot", str(script_dir))
    value = value.replace("${PSScriptRoot}", str(script_dir))
    for key, replacement in variables.items():
        value = re.sub(rf"\$env:{re.escape(key)}\b", lambda _: replacement, value, flags=re.I)
        value = re.sub(rf"\${re.escape(key)}\b", lambda _: replacement, value, flags=re.I)
    if os.sep != "\\":
        value = value.replace("\\", os.sep)
    return value


def _tokens(command: str) -> list[str]:
    return [next(group for group in match.groups() if group is not None)
            for match in TOKEN.finditer(command)]


def _convert(path: Path) -> dict:
    source = path.read_text(encoding="utf-8-sig")
    if len(source) > 1_000_000:
        raise ValueError("Script is larger than 1 MB.")
    lines = source.splitlines()
    variables: dict[str, str] = {}
    environment: dict[str, str] = {}
    commands: list[str] = []
    name = path.stem.replace("-", " ").title()
    for line in lines:
        named = NAME_LINE.match(line)
        if named:
            name = named.group(1).strip()[:64]
        assignment = ASSIGNMENT.match(line)
        if assignment:
            value = _expand(assignment.group(3), variables, path.parent)
            variables[assignment.group(2)] = value
            if assignment.group(1):
                environment[assignment.group(2)] = value
        if line.lstrip().startswith("& "):
            commands = [line]
        elif commands and commands[-1].rstrip().endswith("`"):
            commands.append(line)
        elif commands and line.lstrip() and not line.lstrip().startswith("#"):
            commands.append(line)
    if not commands:
        raise ValueError("No llama-server command beginning with `&` was found.")
    joined = " ".join(line.strip().rstrip("`").strip() for line in commands)
    tokens = _tokens(joined)
    if len(tokens) < 2:
        raise ValueError("The llama-server command is incomplete.")
    executable = _expand(tokens[1], variables, path.parent)
    executable = str(Path(executable).expanduser().resolve())
    server = {
        "name": name,
        "executable": executable,
        "model_path": "",
        "host": "127.0.0.1",
        "args": {},
        "env": environment,
        # An import must not start several memory-heavy models simultaneously.
        "enabled": False,
        "desired_running": False,
    }
    i = 2
    while i < len(tokens):
        option = tokens[i]
        if not OPTION.fullmatch(option):
            i += 1
            continue
        option = ALIASES.get(option.lower(), option.lstrip("-").lower())
        if i + 1 < len(tokens) and not OPTION.fullmatch(tokens[i + 1]):
            value = _expand(tokens[i + 1], variables, path.parent)
            i += 2
        else:
            value = True
            i += 1
        if option in {"model", "hf"}:
            server["model_path"] = value
        elif option == "host":
            server["host"] = value
        else:
            server["args"][option] = value
    if not server["model_path"]:
        raise ValueError("No -m/--model or -hf model source was found.")
    server["args"].setdefault("ctx-size", 65536)
    server["args"].setdefault("port", 8080)
    server["args"].setdefault("parallel", 1)
    server["args"].setdefault("temp", 0.8)
    server["args"].setdefault("top-k", 40)
    server["args"].setdefault("top-p", 0.95)
    server["args"].setdefault("reasoning-effort", "low")
    server["args"].setdefault("reasoning-budget", 16384)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scripts", nargs="+", type=Path, help="PowerShell launch scripts")
    parser.add_argument("-o", "--output", type=Path, default=Path("data/llama-servers-import.json"),
                        help="JSON output path (default: data/llama-servers-import.json)")
    args = parser.parse_args(argv)
    try:
        entries = [_convert(path) for path in args.scripts]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"Could not convert PowerShell scripts: {exc}", file=sys.stderr)
        return 2
    print(f"Converted {len(entries)} scripts to {args.output}")
    print("Review model and executable paths before importing; scripts were not executed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
