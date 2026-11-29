"""Tests for the Cloudflare Worker BotService capability boundary."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from werkzeug.exceptions import ServiceUnavailable

from worker_capabilities import (
    WORKER_SUPPORTED_OPERATIONS,
    require_worker_operation,
)


class WorkerCapabilityTests(unittest.TestCase):
    def test_worker_capability_allowlist_is_explicit_and_unique(self):
        self.assertEqual(len(WORKER_SUPPORTED_OPERATIONS), 39)
        self.assertTrue(all(name.isidentifier() for name in WORKER_SUPPORTED_OPERATIONS))

    def test_every_allowlisted_operation_is_accepted(self):
        for method_name in sorted(WORKER_SUPPORTED_OPERATIONS):
            with self.subTest(method_name=method_name):
                self.assertIsNone(require_worker_operation(method_name))

    def test_unsupported_or_arbitrary_operations_fail_closed(self):
        for method_name in (
            "api_ban_member",
            "api_update_config",
            "api_record_audit",
            "api_claim_appeal_by_case",
            "dashboard_calendar_insert_event",
            "public_get_killswitch_token",
            "verify_mark_used",
            "api_handle_github_release",
            "__getattr__",
            "unknown_operation",
        ):
            with self.subTest(method_name=method_name):
                with self.assertRaises(ServiceUnavailable) as error:
                    require_worker_operation(method_name)
                self.assertEqual(error.exception.code, 503)
                self.assertIn("not enabled", error.exception.description)


if __name__ == "__main__":
    unittest.main()
