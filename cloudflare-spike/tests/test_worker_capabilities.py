"""Tests for the Cloudflare Worker BotService capability boundary."""

import ast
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
        self.assertEqual(len(WORKER_SUPPORTED_OPERATIONS), 59)
        self.assertTrue(all(name.isidentifier() for name in WORKER_SUPPORTED_OPERATIONS))

    def test_allowlist_is_a_subset_of_worker_client_public_methods(self):
        client_path = Path(__file__).resolve().parents[1] / "src" / "bot_service_client.py"
        tree = ast.parse(client_path.read_text(encoding="utf-8"))
        client_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "CloudflareFetchBotService"
        )
        client_operations = {
            node.name for node in client_class.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not node.name.startswith("_")
        }
        self.assertTrue(WORKER_SUPPORTED_OPERATIONS.issubset(client_operations))

    def test_retired_google_link_status_is_not_allowlisted(self):
        self.assertNotIn("account_google_link_status", WORKER_SUPPORTED_OPERATIONS)

    def test_identity_based_authorization_checks_require_signed_session_principal(self):
        enabled = {"is_guild_owner", "is_guild_admin"}
        self.assertTrue(enabled.issubset(WORKER_SUPPORTED_OPERATIONS))
        for method_name in enabled:
            with self.subTest(method_name=method_name):
                self.assertIsNone(require_worker_operation(method_name))

    def test_audit_record_write_is_explicitly_allowlisted(self):
        self.assertIn("api_record_audit", WORKER_SUPPORTED_OPERATIONS)

    def test_dashboard_audit_write_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_record_audit", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_logs_channel_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_logs_channel", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_numeric_settings_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_update_numeric_settings", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_resource_settings_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_update_resource_settings", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_moderation_list_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_moderation_lists", WORKER_SUPPORTED_OPERATIONS)

    def test_owner_only_language_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_language", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_autorole_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_autorole", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_template_import_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_apply_template_snapshot", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_feature_toggle_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_feature_toggles", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_automod_exemption_mutation_is_explicitly_allowlisted(self):
        self.assertIn("dashboard_set_automod_exempt_roles", WORKER_SUPPORTED_OPERATIONS)

    def test_owner_only_command_role_mutations_are_explicitly_allowlisted(self):
        self.assertTrue({
            "dashboard_add_command_role",
            "dashboard_remove_command_role",
        }.issubset(WORKER_SUPPORTED_OPERATIONS))

    def test_github_release_webhook_dispatch_is_explicitly_allowlisted(self):
        self.assertIn("api_handle_github_release", WORKER_SUPPORTED_OPERATIONS)

    def test_public_appeal_submission_is_explicitly_allowlisted(self):
        self.assertIn("public_submit_appeal", WORKER_SUPPORTED_OPERATIONS)
        self.assertIn("verify_record_failed_attempt", WORKER_SUPPORTED_OPERATIONS)
        self.assertIn("verify_complete", WORKER_SUPPORTED_OPERATIONS)

    def test_admin_only_appeal_claim_and_resolution_are_explicitly_allowlisted(self):
        self.assertTrue({
            "api_claim_appeal_by_case",
            "api_release_appeal_claim_by_case",
            "api_resolve_appeal_by_case",
        }.issubset(WORKER_SUPPORTED_OPERATIONS))

    def test_admin_only_appeal_acceptance_uses_case_id_only(self):
        self.assertIn("api_accept_appeal_by_case", WORKER_SUPPORTED_OPERATIONS)

    def test_removed_calendar_operations_are_not_allowlisted(self):
        retired = {
            "dashboard_calendar_has_duplicate_event",
            "dashboard_calendar_upcoming_events",
        }
        self.assertTrue(retired.isdisjoint(WORKER_SUPPORTED_OPERATIONS))

    def test_every_allowlisted_operation_is_accepted(self):
        for method_name in sorted(WORKER_SUPPORTED_OPERATIONS):
            with self.subTest(method_name=method_name):
                self.assertIsNone(require_worker_operation(method_name))

    def test_unsupported_or_arbitrary_operations_fail_closed(self):
        for method_name in (
            "api_ban_member",
            "api_update_config",
            "dashboard_calendar_insert_event",
            "dashboard_calendar_has_duplicate_event",
            "dashboard_calendar_upcoming_events",
            "public_get_killswitch_token",
            "verify_mark_used",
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
