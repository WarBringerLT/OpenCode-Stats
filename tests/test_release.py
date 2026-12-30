"""Release archive and installer safety checks use only synthetic local files."""
from pathlib import Path
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from scripts.apply_update import apply, process_running
from scripts.release import ROOT, allowed_path, build, tracked_files
from scripts.next_version import next_version
from scripts.next_supervisor_version import next_from_archive, next_supervisor_version
from app import create_app


class ReleaseTests(unittest.TestCase):
    def test_process_running_check_handles_live_and_missing_pids(self):
        self.assertTrue(process_running(os.getpid()))
        self.assertFalse(process_running(2_147_483_647))

    def test_version_odometer_rolls_patch_minor_and_major_digits(self):
        self.assertEqual(next_version("v1.2.0"), "1.2.1")
        self.assertEqual(next_version("1.2.9"), "1.3.0")
        self.assertEqual(next_version("1.9.9"), "2.0.0")
        with self.assertRaises(ValueError):
            next_version("1.10.0")

    def test_supervisor_version_advances_once_per_release_and_rolls_over(self):
        self.assertEqual(next_supervisor_version("1.1"), "1.2")
        self.assertEqual(next_supervisor_version("1.8"), "1.9")
        self.assertEqual(next_supervisor_version("1.9"), "2.0")
        self.assertEqual(next_supervisor_version("9.9"), "10.0")
        with self.assertRaises(ValueError):
            next_supervisor_version("1.10")

    def test_supervisor_version_reads_latest_release_archive_and_starts_at_11(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old.zip"
            with zipfile.ZipFile(old, "w") as archive:
                archive.writestr("VERSION", "1.5.6\n")
            self.assertEqual(next_from_archive(old), "1.1")

            current = root / "current.zip"
            with zipfile.ZipFile(current, "w") as archive:
                archive.writestr("SUPERVISOR_VERSION", "1.9\n")
            self.assertEqual(next_from_archive(current), "2.0")

    def test_release_archive_embeds_one_supervisor_version(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("scripts.release.OUTPUT", Path(directory)):
                archive_path = build("1.5.7", "1.2")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("VERSION"), b"1.5.7\n")
                self.assertEqual(archive.read("SUPERVISOR_VERSION"), b"1.2\n")
                self.assertEqual(archive.namelist().count("SUPERVISOR_VERSION"), 1)

    def test_status_exposes_installed_version(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, enable_monitor=False)
            app.testing = True
            response = app.test_client().get("/api/status")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["version"], (ROOT / "VERSION").read_text().strip())
            self.assertEqual(response.get_json()["supervisor_version"],
                             (ROOT / "SUPERVISOR_VERSION").read_text().strip())

    def test_release_selection_keeps_only_root_readme_and_no_local_state(self):
        names = {path.relative_to(ROOT).as_posix() for path in tracked_files()}
        self.assertIn("README.md", names)
        self.assertFalse(any(Path(name).name.lower() == "readme.md" and name != "README.md"
                             for name in names))
        self.assertFalse(any(name.startswith(("data/", ".tls/", ".venv/", "dist/"))
                             for name in names))

    def test_release_filter_rejects_credentials_and_database_sidecars(self):
        for name in (".env", ".env.production", "secret.key", "owner.pem",
                     "ca.crt", "server.cer", "ca.der", "certs/lan.crt",
                     "opencode.db-wal", "recovery-code.txt", "AI_MODELS/private.gguf"):
            with self.subTest(name=name):
                self.assertFalse(allowed_path(Path(name)))
        self.assertTrue(allowed_path(Path(".env.example")))

    def test_installer_rejects_protected_archive_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / "release.zip"
            with zipfile.ZipFile(archive_path, "w") as package:
                package.writestr("data/secret.key", b"must not replace local key")
            with self.assertRaisesRegex(ValueError, "protected local directory"):
                apply(archive_path, root, 99999999, root / "data")
            self.assertFalse((root / "data" / "secret.key").exists())

    def test_installer_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / "release.zip"
            with zipfile.ZipFile(archive_path, "w") as package:
                package.writestr("../outside.txt", b"unsafe")
            with self.assertRaisesRegex(ValueError, "Unsafe path"):
                apply(archive_path, root, 99999999, root / "data")
            self.assertFalse((root.parent / "outside.txt").exists())

    def test_installer_never_overwrites_project_model_library(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / "release.zip"
            (root / "AI_MODELS").mkdir()
            model = root / "AI_MODELS" / "model.gguf"
            model.write_bytes(b"original")
            with zipfile.ZipFile(archive_path, "w") as package:
                package.writestr("AI_MODELS/model.gguf", b"replacement")
            with self.assertRaisesRegex(ValueError, "protected local directory"):
                apply(archive_path, root, 99999999, root / "data")
            self.assertEqual(model.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
