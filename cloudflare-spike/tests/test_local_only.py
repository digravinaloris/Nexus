"""Tests for the Cloudflare spike's local-only route gate."""

import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from local_only import local_test_route_allowed


class LocalOnlyRouteTests(unittest.TestCase):
    def test_fixture_routes_are_denied_without_explicit_local_flag(self):
        for path in (
            "/__spike",
            "/__spike/setup",
            "/__spike/flask-session/login",
            "/__spike/fetch-client/health_snapshot",
            "/internal/v1/dispatch",
        ):
            with self.subTest(path=path):
                self.assertFalse(local_test_route_allowed(path, None))
                self.assertFalse(
                    local_test_route_allowed(path, types.SimpleNamespace(SPIKE_LOCAL_TEST_MODE="false"))
                )
                self.assertFalse(
                    local_test_route_allowed(path, types.SimpleNamespace(SPIKE_LOCAL_TEST_MODE=True))
                )

    def test_fixture_routes_are_allowed_only_with_exact_local_flag(self):
        env = types.SimpleNamespace(SPIKE_LOCAL_TEST_MODE="true")
        for path in ("/__spike/setup", "/internal/v1/dispatch"):
            with self.subTest(path=path):
                self.assertTrue(local_test_route_allowed(path, env))

    def test_public_routes_are_not_affected_by_local_test_flag(self):
        for path in ("/", "/health", "/status", "/internal/v1/other"):
            with self.subTest(path=path):
                self.assertTrue(local_test_route_allowed(path, None))

    def test_all_fixture_subpaths_are_gated_even_when_unlisted(self):
        # The gate must protect new fixture routes automatically, without
        # requiring every future path to be added to the explicit path set.
        for path in (
            "/__spike/new-probe",
            "/__spike/admin/export",
            "/__spike/health",
            "/__spike/flask-session/unknown-action",
        ):
            with self.subTest(path=path):
                self.assertFalse(local_test_route_allowed(path, None))
                self.assertFalse(
                    local_test_route_allowed(path, types.SimpleNamespace(SPIKE_LOCAL_TEST_MODE="TRUE"))
                )
                self.assertTrue(
                    local_test_route_allowed(path, types.SimpleNamespace(SPIKE_LOCAL_TEST_MODE="true"))
                )


if __name__ == "__main__":
    unittest.main()
