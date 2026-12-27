"""Regression tests for the Cloudflare Flask Worker's runtime settings."""

import ast
from pathlib import Path
import unittest


class WorkerRuntimeSettingsTests(unittest.TestCase):
    def test_worker_disables_threaded_dashboard_discord_logging(self):
        repository_root = Path(__file__).resolve().parents[2]
        source = repository_root / "cloudflare-spike" / "src" / "flask_app_worker.py"
        content = source.read_text(encoding="utf-8")
        self.assertIn(
            'app.config["NEXUS_DASHBOARD_DISCORD_LOG_ENABLED"] = False',
            content,
        )

    def test_fake_oauth_transport_checks_loopback_on_every_request(self):
        repository_root = Path(__file__).resolve().parents[2]
        source = repository_root / "cloudflare-spike" / "src" / "flask_app_worker.py"
        module = ast.parse(source.read_text(encoding="utf-8"))
        transport = next(
            node for node in module.body
            if isinstance(node, ast.ClassDef) and node.name == "_LocalOAuthTestTransport"
        )
        methods = {
            node.name: node for node in transport.body
            if isinstance(node, ast.FunctionDef)
        }
        self.assertIn("_require_loopback", methods)
        self.assertIn("require_loopback_test_host", ast.unparse(methods["_require_loopback"]))
        for method_name in ("get", "post"):
            with self.subTest(method=method_name):
                calls = [
                    node for node in ast.walk(methods[method_name])
                    if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "_require_loopback"
                ]
                self.assertEqual(len(calls), 1)

    def test_google_oauth_settings_are_not_forwarded(self):
        repository_root = Path(__file__).resolve().parents[2]
        source = repository_root / "cloudflare-spike" / "src" / "flask_app_worker.py"
        module = ast.parse(source.read_text(encoding="utf-8"))
        settings = None
        for node in module.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "_RUNTIME_SETTINGS"
                for target in node.targets
            ):
                settings = ast.literal_eval(node.value)
                break

        self.assertIsNotNone(settings)
        for name in (
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "GOOGLE_REDIRECT_URI",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY",
        ):
            with self.subTest(setting=name):
                self.assertNotIn(name, settings)


if __name__ == "__main__":
    unittest.main()
