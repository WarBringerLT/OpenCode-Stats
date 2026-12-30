"""Build a clean, versioned GitHub release archive from tracked project files."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist"
EXCLUDED_DIRS = {".git", ".venv", "__pycache__", "data", "ai_models", ".tls", "dist", "build"}
EXCLUDED_SUFFIXES = {
    ".pyc", ".sqlite", ".sqlite3", ".db", ".log", ".key", ".pem", ".crt", ".cer",
    ".der", ".p12", ".pfx",
    ".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm",
}


def allowed_path(rel: Path) -> bool:
    name = rel.name.lower()
    if name == "readme.md" and rel.as_posix().lower() != "readme.md":
        return False
    if any(part.lower() in EXCLUDED_DIRS for part in rel.parts):
        return False
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return False
    if name == "recovery-code.txt" or Path(name).suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    return True


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        check=True, capture_output=True,
    )
    paths = [ROOT / raw.decode("utf-8") for raw in result.stdout.split(b"\0") if raw]
    selected = []
    for path in paths:
        rel = path.relative_to(ROOT)
        if not allowed_path(rel) or not path.is_file():
            continue
        selected.append(path)
    return sorted(selected, key=lambda p: p.relative_to(ROOT).as_posix().lower())


def build(version: str, supervisor_version: str | None = None) -> Path:
    version = version.removeprefix("v")
    if not version or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_" for c in version):
        raise ValueError("Version may contain only letters, digits, dot, dash and underscore.")
    supervisor_version = supervisor_version or (ROOT / "SUPERVISOR_VERSION").read_text(
        encoding="ascii").strip()
    if not re.fullmatch(r"\d+\.[0-9]", supervisor_version):
        raise ValueError("Supervisor version must have the form major.minor with a one-digit minor.")
    files = tracked_files()
    if not files:
        raise RuntimeError("No tracked project files found. Run this from a Git checkout.")
    OUTPUT.mkdir(exist_ok=True)
    destination = OUTPUT / f"OpenCode-Stats_{version}.zip"
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            if path.name.lower() in {"version", "supervisor_version"}:
                continue
            archive.write(path, path.relative_to(ROOT).as_posix())
        archive.writestr("VERSION", version + "\n")
        archive.writestr("SUPERVISOR_VERSION", supervisor_version + "\n")
    print(f"Created {destination} ({len(files)} tracked files; root README.md included).")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Release version, for example 1.2.0")
    parser.add_argument("--supervisor-version",
                        help="Supervisor version to embed (normally calculated from the latest release).")
    args = parser.parse_args()
    try:
        build(args.version, args.supervisor_version)
    except (OSError, subprocess.CalledProcessError, RuntimeError, ValueError) as exc:
        print(f"Release build failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
