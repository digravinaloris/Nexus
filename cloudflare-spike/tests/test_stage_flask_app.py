"""Tests for the deterministic real-Flask Worker source staging allowlist."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from stage_flask_app import ASSET_DIRECTORIES, ASSET_FILES, SOURCE_FILES, stage_flask_source


class StageFlaskSourceTests(unittest.TestCase):
    def make_repository(self, root: Path) -> None:
        for relative in SOURCE_FILES:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# staged fixture\n", encoding="utf-8")
        for directory in ASSET_DIRECTORIES:
            filename = {
                "locales": "fr_fr.yml",
                "static": "nexus.css",
            }.get(directory, "index.html")
            path = root / directory / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture: true\n", encoding="utf-8")
        for name in ASSET_FILES:
            (root / name).write_bytes(b"png-fixture")

    def test_copies_only_allowlisted_source_and_runtime_assets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "repo"
            worker = Path(temporary) / "worker" / "src"
            root.mkdir()
            self.make_repository(root)
            (root / "main.py").write_text("must not be staged", encoding="utf-8")
            (root / "web" / "in_process_bot_service.py").write_text(
                "import discord", encoding="utf-8"
            )

            copied = stage_flask_source(root, worker)

            self.assertTrue((worker / "web" / "app_factory.py").is_file())
            self.assertFalse((worker / "web" / "account.py").exists())
            self.assertFalse((worker / "web" / "google_oauth.py").exists())
            self.assertTrue((worker / "templates" / "index.html").is_file())
            self.assertTrue((worker / "locales" / "fr_fr.yml").is_file())
            self.assertTrue((worker / "static" / "nexus.css").is_file())
            self.assertTrue((worker.parent / "public" / "static" / "nexus.css").is_file())
            self.assertTrue((worker / "Nexus.png").is_file())
            self.assertTrue((worker.parent / "public" / "Nexus.png").is_file())
            self.assertFalse((worker / "main.py").exists())
            self.assertFalse((worker / "web" / "in_process_bot_service.py").exists())
            self.assertEqual(len(copied), len(set(copied)))

    def test_removes_stale_files_inside_staged_packages(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "repo"
            worker = Path(temporary) / "worker" / "src"
            root.mkdir()
            self.make_repository(root)
            stale = worker / "web" / "stale_bot_adapter.py"
            stale.parent.mkdir(parents=True)
            stale.write_text("import discord", encoding="utf-8")

            stage_flask_source(root, worker)

            self.assertFalse(stale.exists())

    def test_replaces_stale_public_static_assets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "repo"
            worker = Path(temporary) / "worker" / "src"
            root.mkdir()
            self.make_repository(root)
            public_static = worker.parent / "public" / "static"
            public_static.mkdir(parents=True)
            stale = public_static / "stale.css"
            stale.write_text("must not survive staging", encoding="utf-8")

            stage_flask_source(root, worker)

            self.assertFalse(stale.exists())
            self.assertTrue((public_static / "nexus.css").is_file())

    def test_fails_closed_when_required_source_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "repo"
            worker = Path(temporary) / "worker" / "src"
            root.mkdir()
            self.make_repository(root)
            (root / SOURCE_FILES[0]).unlink()

            with self.assertRaises(FileNotFoundError):
                stage_flask_source(root, worker)


if __name__ == "__main__":
    unittest.main()
