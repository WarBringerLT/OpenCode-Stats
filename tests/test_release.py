"""Release archive and installer safety checks use only synthetic local files."""
from pathlib import Path
import os
import tempfile
import unittest
import zipfile

from scripts.apply_update import apply, process_running
from scripts.release import ROOT, allowed_path, tracked_files
from scripts.next_version import next_version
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

    def test_status_exposes_installed_version(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, enable_monitor=False)
            app.testing = True
            response = app.test_client().get("/api/status")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["version"], (ROOT / "VERSION").read_text().strip())

    def test_release_selection_keeps_only_root_readme_and_no_local_state(self):
        names = {path.relative_to(ROOT).as_posix() for path in tracked_files()}
        self.assertIn("README.md", names)
        self.assertFalse(any(Path(name).name.lower() == "readme.md" and name != "README.md"
                             for name in names))
        self.assertFalse(any(name.startswith(("data/", ".tls/", ".venv/", "dist/"))
                             for name in names))

    def test_release_filter_rejects_credentials_and_database_sidecars(self):
        for name in (".env", ".env.production", "secret.key", "owner.pem",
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
