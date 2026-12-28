"""CPython smoke test for the staged, real Nexus Flask application.

This validates import closure, route registration, templates, locale assets and
security headers without pretending to emulate Workers Fetch or D1.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from flask.sessions import SecureCookieSession, SessionInterface
from jinja2 import meta
from web.app_factory import create_cloudflare_web_app
from worker_routes import (
    WORKER_ENABLED_FLASK_ENDPOINTS,
    WORKER_OPTIONAL_PUBLIC_ENDPOINTS,
    WORKER_ROUTE_CONTRACTS,
)


class SmokeSessionInterface(SessionInterface):
    """Test-only interface satisfying the production session contract."""

    nexus_server_side_sessions = True
    nexus_opaque_cookie_sessions = True
    nexus_encrypted_session_payloads = True

    def open_session(self, app, request):
        return SecureCookieSession()

    def save_session(self, app, session, response):
        return None

    def consume_oauth_state(self, session, expected_state):
        return False

    def rotate_session(self, session):
        return None

    def revoke_session(self, session):
        return None


class SmokeBotService:
    def health_snapshot(self):
        return {"status": "alive", "service": "nexus-flask-smoke"}

    def public_status_snapshot(self):
        return {
            "online": True,
            "guild_count": 12,
            "latency_ms": 31,
            "uptime": "3h 12m",
        }


class StagedFlaskApplicationSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_cloudflare_web_app(
            session_interface=SmokeSessionInterface(),
            environ={"FLASK_SECRET_KEY": "local-smoke-only-not-a-production-secret"},
            bot_service=SmokeBotService(),
        )
        cls.app.config.update(TESTING=True)
        cls.client = cls.app.test_client()

    def test_real_app_factory_registers_public_health_route(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"status": "alive", "service": "nexus-flask-smoke"},
        )

    def test_worker_route_allowlist_matches_real_flask_registration(self):
        registered = self.app.view_functions
        self.assertTrue(WORKER_ENABLED_FLASK_ENDPOINTS.issubset(registered))
        self.assertTrue(WORKER_OPTIONAL_PUBLIC_ENDPOINTS.issubset(registered))
        self.assertEqual(WORKER_ENABLED_FLASK_ENDPOINTS, {"home", "favicon", "static_nexus_css"})
        self.assertEqual(WORKER_OPTIONAL_PUBLIC_ENDPOINTS, {"public_status_page"})
        for endpoint in WORKER_ENABLED_FLASK_ENDPOINTS | WORKER_OPTIONAL_PUBLIC_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                rule_methods = set()
                for rule in self.app.url_map.iter_rules():
                    if rule.endpoint == endpoint:
                        rule_methods.update(rule.methods or ())
                self.assertTrue(rule_methods)
                self.assertEqual(
                    rule_methods,
                    set(WORKER_ROUTE_CONTRACTS[endpoint]["methods"]),
                )

    def test_every_staged_template_compiles_and_static_dependencies_resolve(self):
        """Check the exact template tree loaded by the staged Flask application."""
        template_names = sorted(self.app.jinja_env.list_templates())
        self.assertTrue(template_names, "The staged Flask app has no templates")

        failures = []
        for name in template_names:
            with self.subTest(template=name):
                try:
                    self.app.jinja_env.get_template(name)
                    source, _, _ = self.app.jinja_env.loader.get_source(
                        self.app.jinja_env, name
                    )
                    references = meta.find_referenced_templates(
                        self.app.jinja_env.parse(source)
                    )
                    for reference in references:
                        # Dynamic references are resolved only while rendering a request.
                        if reference is None:
                            continue
                        try:
                            self.app.jinja_env.get_template(reference)
                        except Exception as exc:
                            failures.append(
                                f"{name} -> {reference}: {type(exc).__name__}: {exc}"
                            )
                except Exception as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")

        self.assertFalse(
            failures,
            "Staged Flask template validation failed:\\n" + "\\n".join(failures),
        )

    def test_real_status_template_renders_staged_assets(self):
        response = self.client.get("/status")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"All systems operational", response.data)
        self.assertIn(b"Servers</span><strong>12</strong>", response.data)
        self.assertIn(b"Latency</span><strong>31<small>ms</small></strong>", response.data)
        self.assertIn(b"Uptime</span><strong>3h 12m</strong>", response.data)

    def test_staged_favicon_is_served(self):
        response = self.client.get("/favicon.ico")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.mimetype.startswith("image/"))
        self.assertTrue(response.data)

    def test_staged_stylesheet_is_served_with_versioned_cache_policy(self):
        version = self.app.config["STATIC_ASSET_VERSION"]
        response = self.client.get(f"/static/nexus.css?v={version}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/css")
        self.assertIn(b":root", response.data)
        self.assertEqual(
            response.headers["Cache-Control"],
            "public, max-age=31536000, immutable",
        )
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_security_headers_cover_success_and_error_responses(self):
        expected = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        }
        for path, status in (("/", 200), ("/status", 200), ("/__missing_smoke_route__", 404)):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, status)
                for name, value in expected.items():
                    self.assertEqual(response.headers.get(name), value)


if __name__ == "__main__":
    unittest.main()
