"""Tests for the read-only Cloudflare staging preflight."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_staging_readiness import REQUIRED_SETTINGS, check_staging_readiness


class StagingReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.config_dir = self.root / "cloudflare-spike"
        self.config_dir.mkdir()
        (self.config_dir / "migrations").mkdir()
        (self.config_dir / "migrations" / "0001_sessions.sql").write_text("-- fixture\n", encoding="utf-8")
        (self.config_dir / "src").mkdir()
        (self.config_dir / "src" / "flask_app_worker.py").write_text(
            "# staging entrypoint fixture\n", encoding="utf-8"
        )
        public_assets = self.config_dir / "public"
        (public_assets / "static").mkdir(parents=True)
        (public_assets / "Nexus.png").write_bytes(b"png-fixture")
        (public_assets / "static" / "nexus.css").write_text(
            ":root {}\n", encoding="utf-8"
        )
        self.config = self.config_dir / "wrangler.staging.jsonc"
        self.config.write_text(json.dumps({
            "name": "nexus-staging",
            "workers_dev": True,
            "main": "src/flask_app_worker.py",
            "compatibility_flags": ["python_workers"],
            "assets": {"directory": "./public/", "binding": "ASSETS"},
            "d1_databases": [{
                "binding": "DB",
                "database_name": "nexus-staging",
                "database_id": "c27f2601-fb5d-4ce2-a566-399f5b7d93fe",
                "migrations_dir": "./migrations",
            }],
        }), encoding="utf-8")
        self.environ = {name: "configured" for name in REQUIRED_SETTINGS}
        self.environ.update({
            "FLASK_SECRET_KEY": "f" * 64,
            "DISCORD_CLIENT_SECRET": "discord-staging-client-secret",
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

    def tearDown(self):
        self.temporary.cleanup()

    def test_valid_isolated_staging_configuration_passes(self):
        self.assertEqual(check_staging_readiness(self.config, self.environ), [])

    def test_non_object_wrangle_config_fails_with_actionable_error(self):
        self.config.write_text("[]", encoding="utf-8")
        self.assertEqual(
            check_staging_readiness(self.config, self.environ),
            ["Wrangler config must be a JSON object."],
        )

    def test_sensitive_settings_in_wrangle_vars_are_rejected_by_name_only(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["vars"] = {
            "FLASK_SECRET_KEY": "do-not-print-this-value",
            "DISCORD_CLIENT_SECRET": "another-secret-value",
            "NEXUS_SESSION_ENCRYPTION_KEY_V2": "key-material",
            "PUBLIC_BASE_URL": "https://staging.example.test",
        }
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "Sensitive settings must use Wrangler secrets, not plaintext vars: "
            "DISCORD_CLIENT_SECRET, FLASK_SECRET_KEY, NEXUS_SESSION_ENCRYPTION_KEY_V2.",
            errors,
        )
        self.assertFalse(any("do-not-print-this-value" in error for error in errors))
        self.assertFalse(any("another-secret-value" in error for error in errors))
        self.assertFalse(any("key-material" in error for error in errors))

    def test_non_object_wrangle_vars_fail_closed(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["vars"] = ["FLASK_SECRET_KEY"]
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("Wrangler vars configuration must be a JSON object.", errors)

    def test_non_object_d1_entry_fails_without_crashing(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["d1_databases"] = [None]
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("The staging D1 binding entry must be a JSON object.", errors)

    def test_non_object_assets_config_fails_without_crashing(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["assets"] = None
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("The Wrangler assets configuration must be a JSON object.", errors)

    def test_non_list_compatibility_flags_fail_closed(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["compatibility_flags"] = None
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "Wrangler config must enable the python_workers compatibility flag.",
            errors,
        )

    def test_reused_session_encryption_keys_fail_closed_without_exposing_values(self):
        secret = "d" * 64
        self.environ["NEXUS_SESSION_ENCRYPTION_KEY_V1"] = secret
        self.environ["NEXUS_SESSION_ENCRYPTION_KEY_V2"] = secret
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("NEXUS_SESSION_ENCRYPTION_KEY_V1, NEXUS_SESSION_ENCRYPTION_KEY_V2" in error for error in errors))
        self.assertFalse(any(secret in error for error in errors))

    def test_bot_service_hmac_must_not_reuse_a_session_encryption_key(self):
        self.environ["NEXUS_BOT_SERVICE_HMAC_SECRET"] = self.environ["NEXUS_SESSION_ENCRYPTION_KEY_V2"]
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("NEXUS_SESSION_ENCRYPTION_KEY_V2, NEXUS_BOT_SERVICE_HMAC_SECRET" in error for error in errors))

    def test_flask_and_discord_client_secrets_must_be_distinct(self):
        self.environ["DISCORD_CLIENT_SECRET"] = self.environ["FLASK_SECRET_KEY"]
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("FLASK_SECRET_KEY, DISCORD_CLIENT_SECRET" in error for error in errors))

    def test_placeholder_d1_id_fails_closed(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["d1_databases"][0]["database_id"] = "00000000-0000-0000-0000-000000000000"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("placeholder D1" in error for error in errors))

    def test_non_numeric_discord_client_id_is_rejected(self):
        self.environ["DISCORD_CLIENT_ID"] = "not-a-discord-id"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "DISCORD_CLIENT_ID must be a positive decimal Discord application ID.",
            errors,
        )

    def test_zero_discord_client_id_is_rejected(self):
        self.environ["DISCORD_CLIENT_ID"] = "0"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "DISCORD_CLIENT_ID must be a positive decimal Discord application ID.",
            errors,
        )

    def test_short_flask_secret_is_rejected_without_exposing_value(self):
        self.environ["FLASK_SECRET_KEY"] = "short-secret"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("FLASK_SECRET_KEY must contain at least 32 characters.", errors)
        self.assertFalse(any("short-secret" in error for error in errors))

    def test_missing_secret_is_reported_by_name_only(self):
        self.environ["DISCORD_CLIENT_SECRET"] = ""
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("Required staging setting is missing: DISCORD_CLIENT_SECRET.", errors)
        self.assertFalse(any("configured" in error for error in errors))

    def test_non_https_endpoints_fail_closed(self):
        self.environ["NEXUS_BOT_SERVICE_URL"] = "http://bot.internal"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("NEXUS_BOT_SERVICE_URL must be an HTTPS URL" in error for error in errors))

    def test_bot_service_url_must_be_an_https_origin_without_path_query_or_fragment(self):
        for value in (
            "https://bot-staging.example.test/api",
            "https://bot-staging.example.test?tenant=staging",
            "https://bot-staging.example.test#dispatch",
        ):
            with self.subTest(value=value):
                self.environ["NEXUS_BOT_SERVICE_URL"] = value
                errors = check_staging_readiness(self.config, self.environ)
                self.assertIn(
                    "NEXUS_BOT_SERVICE_URL must be an HTTPS origin without a path, query, or fragment.",
                    errors,
                )

    def test_bot_service_url_accepts_root_https_origin(self):
        for value in ("https://bot-staging.example.test", "https://bot-staging.example.test/"):
            with self.subTest(value=value):
                self.environ["NEXUS_BOT_SERVICE_URL"] = value
                errors = check_staging_readiness(self.config, self.environ)
                self.assertNotIn(
                    "NEXUS_BOT_SERVICE_URL must be an HTTPS origin without a path, query, or fragment.",
                    errors,
                )

    def test_discord_redirect_uri_must_share_public_base_origin(self):
        self.environ["DISCORD_REDIRECT_URI"] = "https://production.example.test/callback"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "DISCORD_REDIRECT_URI must use the same HTTPS origin as PUBLIC_BASE_URL.",
            errors,
        )

    def test_discord_redirect_uri_accepts_same_origin_with_explicit_default_port(self):
        self.environ["DISCORD_REDIRECT_URI"] = "https://staging.example.test:443/callback"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertNotIn(
            "DISCORD_REDIRECT_URI must use the same HTTPS origin as PUBLIC_BASE_URL.",
            errors,
        )

    def test_malformed_encryption_key_fails_closed(self):
        self.environ["NEXUS_SESSION_ENCRYPTION_KEY_V2"] = "not-a-key"
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("NEXUS_SESSION_ENCRYPTION_KEY_V2 must be exactly" in error for error in errors))

    def test_non_staging_worker_name_is_rejected(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["name"] = "nexus-production"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("Wrangler Worker name must be nexus-staging.", errors)

    def test_non_staging_database_name_is_rejected(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["d1_databases"][0]["database_name"] = "nexus-production"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("The D1 database name must be nexus-staging.", errors)

    def test_custom_domains_and_routes_are_rejected(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["routes"] = [{"pattern": "nexus.example.com/*", "zone_name": "example.com"}]
        config["custom_domains"] = ["nexus.example.com"]
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("Staging config must not define production routes or custom domains.", errors)

    def test_workers_dev_must_be_explicitly_enabled(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["workers_dev"] = False
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("Staging must deploy only to its workers.dev hostname.", errors)

    def test_native_worker_entrypoint_is_not_accepted_as_flask_staging(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["main"] = "src/worker.py"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertTrue(any("src/flask_app_worker.py" in error for error in errors))

    def test_missing_flask_worker_entrypoint_fails_closed(self):
        (self.config_dir / "src" / "flask_app_worker.py").unlink()
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "The configured Flask Worker entrypoint file is missing: src/flask_app_worker.py.",
            errors,
        )

    def test_missing_assets_directory_fails_closed(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["assets"]["directory"] = "./missing-assets"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn("The configured static assets directory is missing.", errors)

    def test_missing_favicon_fails_closed(self):
        (self.config_dir / "public" / "Nexus.png").unlink()
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "The staging assets bundle is missing favicon/logo: Nexus.png.",
            errors,
        )

    def test_missing_stylesheet_fails_closed(self):
        (self.config_dir / "public" / "static" / "nexus.css").unlink()
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "The staging assets bundle is missing versioned Nexus stylesheet: static/nexus.css.",
            errors,
        )


    def test_empty_migrations_directory_fails_closed(self):
        (self.config_dir / "migrations" / "0001_sessions.sql").unlink()
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "The configured D1 migrations directory must contain at least one SQL migration file.",
            errors,
        )

    def test_migrations_directory_symlink_cannot_escape_project(self):
        external = self.root / "external-migrations"
        external.mkdir()
        (external / "0001_sessions.sql").write_text("-- external fixture\\n", encoding="utf-8")
        migrations = self.config_dir / "migrations"
        (migrations / "0001_sessions.sql").unlink()
        migrations.rmdir()
        migrations.symlink_to(external, target_is_directory=True)
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "The configured D1 migrations directory must stay inside the Cloudflare staging project.",
            errors,
        )

    def test_migration_file_symlink_cannot_escape_migrations_directory(self):
        external = self.root / "external-session-migration.sql"
        external.write_text("-- external fixture\\n", encoding="utf-8")
        migration = self.config_dir / "migrations" / "0001_sessions.sql"
        migration.unlink()
        migration.symlink_to(external)
        errors = check_staging_readiness(self.config, self.environ)
        self.assertIn(
            "D1 migration files must stay inside the configured migrations directory: 0001_sessions.sql.",
            errors,
        )


if __name__ == "__main__":
    unittest.main()
