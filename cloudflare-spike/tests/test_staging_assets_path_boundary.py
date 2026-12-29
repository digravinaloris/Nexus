"""Regression tests for staging asset path containment."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_staging_readiness import REQUIRED_SETTINGS, check_staging_readiness


class StagingAssetsPathBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project = self.root / "cloudflare-spike"
        self.project.mkdir()
        (self.project / "migrations").mkdir()
        (self.project / "migrations" / "0001_sessions.sql").write_text("-- fixture\n", encoding="utf-8")
        (self.project / "src").mkdir()
        (self.project / "src" / "flask_app_worker.py").write_text("# fixture", encoding="utf-8")
        self.config_path = self.project / "wrangler.staging.jsonc"
        self.config = {
            "name": "nexus-staging",
            "workers_dev": True,
            "main": "src/flask_app_worker.py",
            "compatibility_flags": ["python_workers"],
            "assets": {"directory": "./public", "binding": "ASSETS"},
            "d1_databases": [{
                "binding": "DB",
                "database_name": "nexus-staging",
                "database_id": "c27f2601-fb5d-4ce2-a566-399f5b7d93fe",
                "migrations_dir": "./migrations",
            }],
        }
        public = self.project / "public"
        (public / "static").mkdir(parents=True)
        (public / "Nexus.png").write_bytes(b"fixture")
        (public / "static" / "nexus.css").write_text(":root {}", encoding="utf-8")
        self.environ = {name: "configured" for name in REQUIRED_SETTINGS}
        self.environ.update({
            "FLASK_SECRET_KEY": "f" * 64,
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_CLIENT_ID": "7",
            "NEXUS_SESSION_ACTIVE_KEY_VERSION": "2",
            "NEXUS_REQUIRE_SERVER_SIDE_SESSIONS": "true",
            "NEXUS_SESSION_ENCRYPTION_KEY_V1": "a" * 64,
            "NEXUS_SESSION_ENCRYPTION_KEY_V2": "b" * 64,
            "NEXUS_BOT_SERVICE_HMAC_SECRET": "c" * 64,
            "DISCORD_REDIRECT_URI": "https://staging.example.test/callback",
            "PUBLIC_BASE_URL": "https://staging.example.test",
            "NEXUS_BOT_SERVICE_URL": "https://bot-staging.example.test",
        })
        self.write_config()

    def tearDown(self):
        self.temporary.cleanup()

    def write_config(self):
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")

    def test_assets_directory_outside_project_is_rejected_even_when_files_exist(self):
        outside = self.root / "outside-assets"
        (outside / "static").mkdir(parents=True)
        (outside / "Nexus.png").write_bytes(b"fixture")
        (outside / "static" / "nexus.css").write_text(":root {}", encoding="utf-8")
        self.config["assets"]["directory"] = "../outside-assets"
        self.write_config()

        errors = check_staging_readiness(self.config_path, self.environ)

        self.assertIn(
            "The configured static assets directory must stay inside the Cloudflare staging project.",
            errors,
        )
        self.assertFalse(any("missing favicon/logo" in error for error in errors))

    def test_required_asset_symlink_cannot_escape_assets_directory(self):
        outside = self.root / "outside-logo.png"
        outside.write_bytes(b"external")
        (self.project / "public" / "Nexus.png").unlink()
        (self.project / "public" / "Nexus.png").symlink_to(outside)
        
        errors = check_staging_readiness(self.config_path, self.environ)

        self.assertIn(
            "The staging asset must stay inside the configured assets directory: Nexus.png.",
            errors,
        )

    def test_required_asset_symlink_inside_assets_directory_is_allowed(self):
        public = self.project / "public"
        (public / "Nexus.png").unlink()
        (public / "logo.png").write_bytes(b"fixture")
        (public / "Nexus.png").symlink_to(public / "logo.png")

        errors = check_staging_readiness(self.config_path, self.environ)

        self.assertEqual(errors, [])

    def test_assets_directory_inside_project_remains_valid(self):
        errors = check_staging_readiness(self.config_path, self.environ)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
