"""Drift guard for the Cloudflare Worker route-to-BotService boundary."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTE_FILES = (
    "web/auth.py",
    "web/account.py",
    "web/dashboard.py",
    "web/public.py",
    "web/verify.py",
    "web/github_webhook.py",
)
INTERFACE = ROOT / "web" / "bot_service.py"
WORKER_CLIENT = ROOT / "cloudflare-spike" / "src" / "bot_service_client.py"
WORKER_CAPABILITIES = ROOT / "cloudflare-spike" / "src" / "worker_capabilities.py"

# These route operations are deliberately unavailable to the Worker until
# separately reviewed for OAuth state/credentials, privileged mutations,
# webhook side effects, owner notifications, or kill-switch authority.
DEFERRED_ROUTE_OPERATIONS = frozenset({
    "account_complete_pending_google_link",
    "account_consume_pending_google_login",
    "account_create_pending_google_link",
    "account_create_pending_google_login",
    "account_pending_google_code_verifier",
    "account_pending_google_discord_user_id",
    "account_pending_google_login_code_verifier",
    "account_pending_google_login_nonce_digest",
    "account_pending_google_nonce_digest",
    "account_refresh_discord_credentials",
    "account_resolve_google_identity",
    "account_unlink_google_for_discord_user",
    "api_accept_appeal",
    "api_claim_appeal_by_case",
    "api_handle_github_release",
    "api_log_dashboard_action",
    "api_notify_appeal_result",
    "api_release_appeal_claim_by_case",
    "api_resolve_appeal_by_case",
    "dashboard_apply_template_snapshot",
    "notify_owner_bruteforce",
    "notify_owner_killswitch",
    "public_get_killswitch_token",
    "public_increment_killswitch_attempts",
    "public_mark_killswitch_token_used",
    "public_set_global_lock",
    "set_guild_locked",
})


def _tree(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _interface_operations():
    tree = _tree(INTERFACE)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "BotService")
    return {
        node.name for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
    }


def _route_operations():
    operations = set()
    for relative in ROUTE_FILES:
        tree = _tree(ROOT / relative)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr.startswith("_"):
                continue
            operations.add(node.func.attr)
    return operations & _interface_operations()


def _worker_client_operations():
    tree = _tree(WORKER_CLIENT)
    cls = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "CloudflareFetchBotService"
    )
    return {
        node.name for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
    }


def _worker_capabilities():
    tree = _tree(WORKER_CAPABILITIES)
    result = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.isidentifier():
                result.add(node.value)
    return result


class RouteServiceCoverageTests(unittest.TestCase):
    def test_deferred_route_operations_match_the_reviewed_inventory(self):
        route_operations = _route_operations()
        worker_coverage = _worker_client_operations() & _worker_capabilities()
        self.assertEqual(route_operations - worker_coverage, DEFERRED_ROUTE_OPERATIONS)

    def test_every_worker_capability_has_a_client_implementation(self):
        self.assertTrue(_worker_capabilities().issubset(_worker_client_operations()))

    def test_worker_client_and_capability_allowlist_cover_the_same_route_slice(self):
        route_operations = _route_operations()
        worker_coverage = _worker_client_operations() & _worker_capabilities()
        self.assertEqual(len(route_operations), 66)
        self.assertEqual(len(worker_coverage & route_operations), 39)


if __name__ == "__main__":
    unittest.main()
