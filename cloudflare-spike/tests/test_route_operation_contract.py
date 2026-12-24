"""Keep Worker route security contracts aligned with real Flask handlers.

The AST check follows same-module helper calls to BotService operations. It
does not trace imported helpers across modules or claim behavioral parity.
"""

import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from worker_capabilities import WORKER_SUPPORTED_OPERATIONS
from worker_routes import (
    WORKER_ENABLED_FLASK_ENDPOINTS,
    WORKER_OPTIONAL_PUBLIC_ENDPOINTS,
    WORKER_ROUTE_CONTRACTS,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ROUTE_MODULES = (
    "web/auth.py",
    "web/account.py",
    "web/dashboard.py",
    "web/public.py",
    "web/verify.py",
    "web/github_webhook.py",
)


def _assigned_names(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names = set()
        for item in target.elts:
            names.update(_assigned_names(item))
        return names
    return set()


def _is_service_factory_call(node):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "get_bot_service"
    )


def _route_operations(route_node, function_index=None):
    """Return BotService calls through same-module helpers and local aliases."""
    function_index = function_index or {}
    visited = set()

    def visit_function(function):
        if function.name in visited:
            return set()
        visited.add(function.name)
        aliases = set()
        helper_calls = set()
        operations = set()

        class FunctionScanner(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                # Nested functions have their own local namespace.
                return

            visit_AsyncFunctionDef = visit_FunctionDef
            visit_Lambda = visit_FunctionDef

            def visit_Assign(self, node):
                if _is_service_factory_call(node.value):
                    for target in node.targets:
                        aliases.update(_assigned_names(target))
                self.generic_visit(node)

            def visit_AnnAssign(self, node):
                if _is_service_factory_call(node.value):
                    aliases.update(_assigned_names(node.target))
                self.generic_visit(node)

            def visit_Call(self, node):
                if isinstance(node.func, ast.Attribute):
                    receiver = node.func.value
                    if _is_service_factory_call(receiver) or (
                        isinstance(receiver, ast.Name) and receiver.id in aliases
                    ):
                        operations.add(node.func.attr)
                elif isinstance(node.func, ast.Name):
                    called_name = node.func.id
                    if called_name in function_index and called_name != function.name:
                        helper_calls.add(called_name)
                self.generic_visit(node)

        scanner = FunctionScanner()
        for statement in function.body:
            scanner.visit(statement)

        for helper_name in sorted(helper_calls):
            operations.update(visit_function(function_index[helper_name]))
        return operations

    return visit_function(route_node)


def _route_operation_map():
    """Return endpoint names mapped to same-module BotService operations."""
    endpoint_operations = {}
    for relative_path in ROUTE_MODULES:
        source_path = REPOSITORY_ROOT / relative_path
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        function_index = {
            node.name: node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for node in function_index.values():
            is_route = any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "route"
                for decorator in node.decorator_list
            )
            if is_route:
                endpoint_operations[node.name] = _route_operations(node, function_index)
    return endpoint_operations

class WorkerRouteOperationContractTests(unittest.TestCase):
    def test_route_operation_scanner_recognizes_local_service_aliases(self):
        route = ast.parse(
            "def route():\n"
            "    service = get_bot_service()\n"
            "    service.health_snapshot()\n"
        ).body[0]
        self.assertEqual(_route_operations(route), {"health_snapshot"})

    def test_route_operation_scanner_follows_same_module_helpers(self):
        module = ast.parse(
            "def route():\n"
            "    _load_snapshot()\n"
            "def _load_snapshot():\n"
            "    service = get_bot_service()\n"
            "    service.api_roles_snapshot()\n"
        )
        functions = {
            node.name: node
            for node in module.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertEqual(
            _route_operations(functions["route"], functions),
            {"api_roles_snapshot"},
        )

    def test_route_operation_scanner_handles_recursive_helper_cycles(self):
        module = ast.parse(
            "def route():\n"
            "    helper_a()\n"
            "def helper_a():\n"
            "    helper_b()\n"
            "def helper_b():\n"
            "    helper_a()\n"
            "    service = get_bot_service()\n"
            "    service.api_health_snapshot()\n"
        )
        functions = {
            node.name: node
            for node in module.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertEqual(
            _route_operations(functions["route"], functions),
            {"api_health_snapshot"},
        )

    @classmethod
    def setUpClass(cls):
        cls.route_operations = _route_operation_map()
        cls.worker_routes = (
            WORKER_ENABLED_FLASK_ENDPOINTS | WORKER_OPTIONAL_PUBLIC_ENDPOINTS
        )

    def test_current_route_operation_inventory_counts_match_reviewed_baseline(self):
        route_used = set().union(*self.route_operations.values())
        worker_covered = route_used & WORKER_SUPPORTED_OPERATIONS
        self.assertEqual(len(route_used), 50)
        self.assertEqual(len(worker_covered), 29)
        self.assertEqual(len(route_used - WORKER_SUPPORTED_OPERATIONS), 31)

    def test_public_verification_routes_use_only_token_bound_worker_operations(self):
        self.assertEqual(
            self.route_operations["verify_page"],
            {"verify_challenge_form_snapshot", "guild_name"},
        )
        self.assertEqual(
            self.route_operations["verify_submit"],
            {
                "verify_challenge_form_snapshot",
                "verify_record_failed_attempt",
                "verify_complete",
                "guild_name",
            },
        )

    def test_github_release_webhook_operation_is_in_route_inventory(self):
        self.assertEqual(
            self.route_operations["github_release_webhook"],
            {"api_handle_github_release"},
        )

    def test_google_account_routes_are_inventoried_and_stay_disabled(self):
        google_account_routes = {
            "account_settings",
            "account_google_link_start",
            "account_google_unlink",
            "login_google_start",
            "account_google_callback",
        }
        self.assertTrue(google_account_routes.issubset(self.route_operations))
        self.assertTrue(google_account_routes.isdisjoint(self.worker_routes))
        self.assertEqual(
            self.route_operations["account_settings"],
            {"account_google_link_status"},
        )
        self.assertIn(
            "account_create_pending_google_login",
            self.route_operations["login_google_start"],
        )

    def test_worker_route_names_exist_in_real_flask_route_modules(self):
        self.assertTrue(self.worker_routes)
        self.assertEqual(self.worker_routes, set(WORKER_ROUTE_CONTRACTS))
        self.assertTrue(self.worker_routes.issubset(self.route_operations))

    def test_every_worker_route_has_explicit_security_metadata(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                self.assertTrue(contract["methods"])
                self.assertEqual(contract["auth"], "public")
                self.assertTrue(contract["data_classification"])
                self.assertIsInstance(contract["operations"], frozenset)

    def test_declared_operations_match_scanned_flask_bot_service_calls(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    self.route_operations[endpoint],
                    contract["operations"],
                    f"{endpoint} changed its direct BotService calls; review its contract",
                )

    def test_enabled_routes_use_only_supported_scanned_bot_service_operations(self):
        for endpoint in sorted(self.worker_routes):
            unsupported = (
                WORKER_ROUTE_CONTRACTS[endpoint]["operations"]
                - WORKER_SUPPORTED_OPERATIONS
            )
            with self.subTest(endpoint=endpoint):
                self.assertFalse(
                    unsupported,
                    f"{endpoint} uses Worker-unsupported operations: "
                    f"{sorted(unsupported)}",
                )

    def test_routes_with_unsupported_direct_operations_stay_disabled(self):
        for endpoint, operations in sorted(self.route_operations.items()):
            unsupported = operations - WORKER_SUPPORTED_OPERATIONS
            if not unsupported:
                continue
            with self.subTest(endpoint=endpoint):
                self.assertNotIn(endpoint, self.worker_routes)


if __name__ == "__main__":
    unittest.main()
