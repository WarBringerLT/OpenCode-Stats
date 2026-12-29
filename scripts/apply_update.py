"""Install a staged release archive after the web process exits, then restart it."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile


def apply(archive_path: Path, root: Path, parent_pid: int, data_dir: Path) -> None:
    # The parent is allowed a short grace period to finish its encrypted response.
    for _ in range(120):
        try:
            os.kill(parent_pid, 0)
        except OSError:
            break
        time.sleep(0.25)
    else:
        raise RuntimeError("The dashboard process did not exit; update cancelled.")

    protected = {"data", ".tls", ".git", ".venv", "dist", "build", "__pycache__"}
    try:
        with tempfile.TemporaryDirectory(prefix=".opencode-update-stage-", dir=root) as stage_name, \
                tempfile.TemporaryDirectory(prefix=".opencode-update-backup-", dir=root) as backup_name:
            stage, backup = Path(stage_name), Path(backup_name)
            with zipfile.ZipFile(archive_path) as package:
                entries = package.infolist()
                if len(entries) > 2000 or sum(item.file_size for item in entries) > 100_000_000:
                    raise ValueError("Release archive exceeds safety limits.")
                seen = set()
                for item in entries:
                    if "\\" in item.filename or ":" in item.filename or "\x00" in item.filename:
                        raise ValueError("Unsafe path in release archive.")
                    relative = PurePosixPath(item.filename)
                    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
                        raise ValueError("Unsafe path in release archive.")
                    normalized = relative.as_posix().rstrip("/")
                    if normalized in seen:
                        raise ValueError("Duplicate path in release archive.")
                    seen.add(normalized)
                    if any(part in protected for part in relative.parts):
                        raise ValueError("Release archive contains a protected local directory.")
                    target = stage.joinpath(*relative.parts)
                    if item.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with package.open(item) as source, target.open("wb") as destination:
                            shutil.copyfileobj(source, destination)
            if not all((stage / required).is_file() for required in ("VERSION", "run.py", "app.py")):
                raise ValueError("Release archive is missing required application files.")
            files = [source for source in stage.rglob("*") if source.is_file()]
            installed, backed_up = [], []
            try:
                for source in files:
                    relative = source.relative_to(stage)
                    destination = root / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.is_file():
                        prior = backup / relative
                        prior.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(destination, prior)
                        backed_up.append((prior, destination))
                    shutil.copy2(source, destination)
                    installed.append(destination)
            except OSError:
                for destination in reversed(installed):
                    destination.unlink(missing_ok=True)
                for prior, destination in backed_up:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(prior, destination)
                raise
            version = (root / "VERSION").read_text(encoding="utf-8").strip()
            data_dir.mkdir(exist_ok=True)
            (data_dir / "update-notice.txt").write_text(version, encoding="utf-8")
            subprocess.Popen([sys.executable, str(root / "run.py")], cwd=root,
                             close_fds=True, start_new_session=True)
    finally:
        archive_path.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        apply(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), int(sys.argv[3]), Path(sys.argv[4]).resolve())
    except (OSError, ValueError, RuntimeError, IndexError) as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
