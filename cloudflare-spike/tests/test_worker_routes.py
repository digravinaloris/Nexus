"""Tests for the Cloudflare Flask Worker route allowlist."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from flask import Flask, jsonify
from werkzeug.exceptions import ServiceUnavailable

from worker_routes import (
    WORKER_ENABLED_FLASK_ENDPOINTS,
    WORKER_GITHUB_WEBHOOK_ENDPOINTS,
    WORKER_LOCAL_TEST_ENDPOINTS,
    WORKER_OPTIONAL_PUBLIC_ENDPOINTS,
    WORKER_ROUTE_CONTRACTS,
    install_worker_route_gate,
    require_worker_route,
)


class WorkerRouteCapabilityTests(unittest.TestCase):
    def test_only_health_and_explicit_public_assets_are_enabled_by_default(self):
        self.assertEqual(
            WORKER_ENABLED_FLASK_ENDPOINTS,
            frozenset({"home", "favicon", "static_nexus_css"}),
        )

    def test_public_allowlists_never_enable_auth_protected_contracts(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                if contract["auth"] != "public":
                    self.assertNotIn(endpoint, WORKER_ENABLED_FLASK_ENDPOINTS)
                    self.assertNotIn(endpoint, WORKER_OPTIONAL_PUBLIC_ENDPOINTS)

    def test_github_release_webhook_requires_its_dedicated_flag(self):
        self.assertEqual(WORKER_GITHUB_WEBHOOK_ENDPOINTS, frozenset({"github_release_webhook"}))
        with self.assertRaises(ServiceUnavailable):
            require_worker_route("github_release_webhook")
        self.assertIsNone(
            require_worker_route("github_release_webhook", github_release_webhook_enabled=True)
        )

    def test_github_release_webhook_flag_does_not_enable_other_protected_routes(self):
        with self.assertRaises(ServiceUnavailable):
            require_worker_route("dash_home", github_release_webhook_enabled=True)

    def test_public_status_requires_its_explicit_flag(self):
        self.assertEqual(WORKER_OPTIONAL_PUBLIC_ENDPOINTS, frozenset({"public_status_page"}))
        with self.assertRaises(ServiceUnavailable):
            require_worker_route("public_status_page")
        self.assertIsNone(require_worker_route("public_status_page", public_status_enabled=True))

    def test_local_test_routes_require_a_loopback_request_host(self):
        app = Flask(__name__)

        @app.get("/__spike/probe")
        def runtime_import_boundary_probe():
            return jsonify({"test": True})

        install_worker_route_gate(app, local_test_mode=True)
        client = app.test_client()
        self.assertEqual(
            client.get("/__spike/probe", base_url="http://localhost").status_code,
            200,
        )
        response = client.get("/__spike/probe", base_url="https://example.com")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"error": "route_not_available"})

    def test_local_test_routes_are_separate_from_default_allowlist(self):
        self.assertTrue(WORKER_LOCAL_TEST_ENDPOINTS)
        self.assertTrue(WORKER_LOCAL_TEST_ENDPOINTS.isdisjoint(WORKER_ENABLED_FLASK_ENDPOINTS))
        for endpoint in sorted(WORKER_LOCAL_TEST_ENDPOINTS):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ServiceUnavailable):
                    require_worker_route(endpoint)
                self.assertIsNone(require_worker_route(endpoint, local_test_mode=True))

    def test_allowlisted_routes_are_accepted(self):
        for endpoint in sorted(WORKER_ENABLED_FLASK_ENDPOINTS):
            with self.subTest(endpoint=endpoint):
                self.assertIsNone(require_worker_route(endpoint))

    def test_every_other_route_fails_closed(self):
        for endpoint in (
            "dash_login", "dash_login_discord", "dash_callback", "dash_home", "dash_guild_page",
            "health", "list_guilds", "ban_member_route", "verify_submit",
            "appeal_form_submit", "github_release_webhook", "static",
            "unknown_endpoint",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ServiceUnavailable):
                    require_worker_route(endpoint)

    def test_unmatched_paths_keep_flasks_normal_404(self):
        app = Flask(__name__)
        install_worker_route_gate(app)
        response = app.test_client().get("/__missing__")
        self.assertEqual(response.status_code, 404)

    def test_github_release_webhook_is_post_only_when_explicitly_enabled(self):
        app = Flask(__name__)
        calls = []

        @app.route("/webhooks/github/releases", methods=["GET", "POST"])
        def github_release_webhook():
            calls.append("called")
            return "ok"

        install_worker_route_gate(app, github_release_webhook_enabled=True)
        client = app.test_client()
        self.assertEqual(client.get("/webhooks/github/releases").status_code, 405)
        self.assertEqual(calls, [])
        self.assertEqual(client.post("/webhooks/github/releases").status_code, 200)
        self.assertEqual(calls, ["called"])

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

    def test_public_contract_methods_are_enforced_before_handler(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        calls = []

        @app.route("/favicon.ico", methods=["GET", "POST"])
        def favicon():
            calls.append("called")
            return "icon"

        install_worker_route_gate(app)
        response = app.test_client().post("/favicon.ico")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(calls, [])

    def test_versioned_stylesheet_is_an_explicit_read_only_public_asset(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        calls = []

        @app.route("/static/nexus.css", methods=["GET", "POST"])
        def static_nexus_css():
            calls.append("called")
            return "body {}"

        install_worker_route_gate(app)
        client = app.test_client()
        self.assertEqual(client.get("/static/nexus.css?v=20261213-1").status_code, 200)
        response = client.post("/static/nexus.css")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(calls, ["called"])

    def test_unsupported_method_response_advertises_only_contract_methods(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        calls = []

        @app.route("/favicon.ico", methods=["GET", "HEAD", "OPTIONS", "POST", "TRACE"])
        def favicon():
            calls.append("called")
            return "icon"

        install_worker_route_gate(app)
        response = app.test_client().trace("/favicon.ico")

        self.assertEqual(response.status_code, 405)
        self.assertEqual(
            {method.strip() for method in response.headers["Allow"].split(",")},
            {"GET", "HEAD", "OPTIONS"},
        )
        self.assertEqual(calls, [])

    def test_local_test_routes_only_run_when_explicitly_enabled(self):
        app = Flask(__name__)

        @app.get("/__spike/probe")
        def runtime_import_boundary_probe():
            return jsonify({"test": True})

        install_worker_route_gate(app, local_test_mode=True)
        self.assertEqual(app.test_client().get("/__spike/probe").status_code, 200)


if __name__ == "__main__":
    unittest.main()
