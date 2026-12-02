"""Keep Worker route security contracts aligned with real Flask handlers.

The AST check is intentionally limited to direct get_bot_service() calls. It
does not claim transitive-helper coverage or behavioral parity.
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
    "web/dashboard.py",
    "web/public.py",
    "web/rest_api.py",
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


def _route_operations(route_node):
    """Return direct BotService calls, including local service aliases."""
    aliases = set()

    class AliasCollector(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            # A nested function has its own local namespace.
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

    collector = AliasCollector()
    for statement in route_node.body:
        collector.visit(statement)

    operations = set()
    for statement in route_node.body:
        for call in ast.walk(statement):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            receiver = call.func.value
            if _is_service_factory_call(receiver) or (
                isinstance(receiver, ast.Name) and receiver.id in aliases
            ):
                operations.add(call.func.attr)
    return operations


def _route_operation_map():
    """Return endpoint names mapped to direct BotService operations."""
    endpoint_operations = {}
    for relative_path in ROUTE_MODULES:
        source_path = REPOSITORY_ROOT / relative_path
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_route = any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "route"
                for decorator in node.decorator_list
            )
            if is_route:
                endpoint_operations[node.name] = _route_operations(node)
    return endpoint_operations

class WorkerRouteOperationContractTests(unittest.TestCase):
    def test_route_operation_scanner_recognizes_local_service_aliases(self):
        route = ast.parse(
            "def route():\n"
            "    service = get_bot_service()\n"
            "    service.health_snapshot()\n"
        ).body[0]
        self.assertEqual(_route_operations(route), {"health_snapshot"})

    @classmethod
    def setUpClass(cls):
        cls.route_operations = _route_operation_map()
        cls.worker_routes = (
            WORKER_ENABLED_FLASK_ENDPOINTS | WORKER_OPTIONAL_PUBLIC_ENDPOINTS
        )

    def test_github_release_webhook_operation_is_in_route_inventory(self):
        self.assertEqual(
            self.route_operations["github_release_webhook"],
            {"api_handle_github_release"},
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

    def test_declared_operations_match_direct_flask_bot_service_calls(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    self.route_operations[endpoint],
                    contract["operations"],
                    f"{endpoint} changed its direct BotService calls; review its contract",
                )

    def test_enabled_routes_use_only_supported_direct_bot_service_operations(self):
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
