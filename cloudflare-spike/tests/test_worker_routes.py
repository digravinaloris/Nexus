"""Tests for the Cloudflare Flask Worker route allowlist."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from flask import Flask, jsonify
from werkzeug.exceptions import ServiceUnavailable

from worker_routes import (
    WORKER_ENABLED_FLASK_ENDPOINTS,
    install_worker_route_gate,
    require_worker_route,
)


class WorkerRouteCapabilityTests(unittest.TestCase):
    def test_only_health_and_favicon_are_enabled(self):
        self.assertEqual(
            WORKER_ENABLED_FLASK_ENDPOINTS,
            frozenset({"home", "favicon"}),
        )

    def test_allowlisted_routes_are_accepted(self):
        for endpoint in sorted(WORKER_ENABLED_FLASK_ENDPOINTS):
            with self.subTest(endpoint=endpoint):
                self.assertIsNone(require_worker_route(endpoint))

    def test_every_other_route_fails_closed(self):
        for endpoint in (
            "dash_login",
            "dash_callback",
            "dash_home",
            "dash_guild_page",
            "health",
            "list_guilds",
            "ban_member_route",
            "verify_submit",
            "appeal_form_submit",
            "github_release_webhook",
            "static",
            None,
            "unknown_endpoint",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ServiceUnavailable):
                    require_worker_route(endpoint)

    def test_gate_returns_generic_503_before_route_handler(self):
        app = Flask(__name__)
        app.config["TESTING"] = True

        @app.get("/")
        def home():
            return jsonify({"ok": True})

        @app.get("/dashboard")
        def dashboard():
            return jsonify({"secret": "must-not-run"})

        install_worker_route_gate(app)
        client = app.test_client()

        self.assertEqual(client.get("/").status_code, 200)
        response = client.get("/dashboard")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"error": "route_not_available"})


if __name__ == "__main__":
    unittest.main()
