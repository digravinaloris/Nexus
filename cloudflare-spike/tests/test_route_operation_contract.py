"""Keep Worker route security contracts aligned with real Flask handlers.

The AST check follows same-module and imported helper calls, including
operations reached through imported route decorators. It does not claim
behavioral parity or inspect dynamic dispatch.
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


def _module_path(module_name):
    """Resolve a repository-local absolute import to a Python source path."""
    if not isinstance(module_name, str) or not module_name:
        return None
    candidate = REPOSITORY_ROOT / (module_name.replace(".", "/") + ".py")
    return candidate if candidate.is_file() else None


def _route_operations(route_node, function_index=None, module_path=None):
    """Return BotService calls through local and imported helpers.

    Imported functions are followed only when their source is inside this
    repository. Decorator helpers are traversed as well, including nested
    wrapper functions returned by decorators.
    """
    module_path = Path(module_path) if module_path else None
    module_cache = {}
    visited = set()

    def load_module(path):
        path = Path(path).resolve()
        if path in module_cache:
            return module_cache[path]
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        functions = {
            node.name: node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        imported_functions = {}
        imported_modules = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                target_path = _module_path(node.module)
                if target_path is None:
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    imported_functions[alias.asname or alias.name] = (
                        target_path,
                        alias.name,
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    target_path = _module_path(alias.name)
                    if target_path is not None:
                        imported_modules[alias.asname or alias.name.split(".")[0]] = (
                            target_path,
                            alias.name,
                        )
        result = (functions, imported_functions, imported_modules)
        module_cache[path] = result
        return result

    if module_path is None:
        functions = function_index or {}
        imported_functions = {}
        imported_modules = {}
        current_path = None
    else:
        functions, imported_functions, imported_modules = load_module(module_path)
        current_path = module_path.resolve()
        if function_index is not None:
            functions = function_index

    def visit_function(function, owner_path, include_nested=False):
        key = (str(owner_path) if owner_path else "<inline>", function.name, id(function))
        if key in visited:
            return set()
        visited.add(key)
        aliases = set()
        helper_calls = set()
        decorator_helper_calls = set()
        operations = set()

        if owner_path:
            owner_functions, owner_imports, owner_modules = load_module(owner_path)
        else:
            owner_functions, owner_imports, owner_modules = functions, imported_functions, imported_modules

        class FunctionScanner(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                if include_nested:
                    for statement in node.body:
                        self.visit(statement)

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Lambda(self, node):
                if include_nested:
                    self.visit(node.body)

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
                    elif isinstance(receiver, ast.Name) and receiver.id in owner_modules:
                        target_path, module_name = owner_modules[receiver.id]
                        helper_calls.add((target_path, node.func.attr))
                elif isinstance(node.func, ast.Name):
                    called_name = node.func.id
                    if called_name == "get_bot_service":
                        pass
                    elif called_name in owner_functions and called_name != function.name:
                        helper_calls.add((owner_path, called_name))
                    elif called_name in owner_imports:
                        helper_calls.add(owner_imports[called_name])
                self.generic_visit(node)

        scanner = FunctionScanner()
        # A route's decorators execute as part of request dispatch. Resolve
        # bare names as well as decorator calls, and inspect nested wrappers
        # only for functions actually used as decorators.
        for decorator in function.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            resolved = None
            if isinstance(target, ast.Name):
                if target.id in owner_functions:
                    resolved = (owner_path, target.id)
                elif target.id in owner_imports:
                    resolved = owner_imports[target.id]
            elif (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id in owner_modules
            ):
                target_path, _ = owner_modules[target.value.id]
                resolved = (target_path, target.attr)
            if resolved is not None:
                helper_calls.add(resolved)
                decorator_helper_calls.add(resolved)
            scanner.visit(decorator)
        for statement in function.body:
            scanner.visit(statement)

        for helper_path, helper_name in sorted(
            helper_calls, key=lambda item: (str(item[0]), item[1])
        ):
            helper_path = Path(helper_path).resolve() if helper_path else None
            if helper_path is None:
                helper_functions = owner_functions
            else:
                helper_functions, _, _ = load_module(helper_path)
            helper = helper_functions.get(helper_name)
            if helper is not None:
                operations.update(
                    visit_function(
                        helper,
                        helper_path,
                        include_nested=(helper_path, helper_name) in decorator_helper_calls,
                    )
                )
        return operations

    return visit_function(route_node, current_path)


def _route_operation_map():
    """Return endpoint names mapped to local and imported BotService operations."""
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
                endpoint_operations[node.name] = _route_operations(
                    node, function_index, source_path
                )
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

    def test_route_operation_scanner_follows_imported_helpers_and_decorators(self):
        root = REPOSITORY_ROOT
        with __import__("tempfile").TemporaryDirectory() as temporary:
            temp_root = Path(temporary)
            (temp_root / "helper.py").write_text(
                "from web.bot_service import get_bot_service\n"
                "def auth_guard(fn):\n"
                "    def wrapper(*args, **kwargs):\n"
                "        get_bot_service().api_health_snapshot()\n"
                "        return fn(*args, **kwargs)\n"
                "    return wrapper\n"
                "def load_roles():\n"
                "    service = get_bot_service()\n"
                "    return service.api_roles_snapshot()\n",
                encoding="utf-8",
            )
            (temp_root / "route.py").write_text(
                "from helper import auth_guard, load_roles\n"
                "@auth_guard\n"
                "def route():\n"
                "    return load_roles()\n",
                encoding="utf-8",
            )
            route_tree = ast.parse((temp_root / "route.py").read_text(encoding="utf-8"))
            route = next(
                node for node in route_tree.body
                if isinstance(node, ast.FunctionDef) and node.name == "route"
            )
            original_root = globals()["REPOSITORY_ROOT"]
            try:
                globals()["REPOSITORY_ROOT"] = temp_root
                self.assertEqual(
                    _route_operations(route, module_path=temp_root / "route.py"),
                    {"api_health_snapshot", "api_roles_snapshot"},
                )
            finally:
                globals()["REPOSITORY_ROOT"] = original_root

    @classmethod
    def setUpClass(cls):
        cls.route_operations = _route_operation_map()
        cls.worker_routes = (
            WORKER_ENABLED_FLASK_ENDPOINTS | WORKER_OPTIONAL_PUBLIC_ENDPOINTS
        )

    def test_current_route_operation_inventory_counts_match_reviewed_baseline(self):
        route_used = set().union(*self.route_operations.values())
        worker_covered = route_used & WORKER_SUPPORTED_OPERATIONS
        self.assertGreaterEqual(len(route_used), 50)
        self.assertGreaterEqual(len(worker_covered), 27)
        self.assertIn("guild_presence", self.route_operations["dash_presence_ping"])

    def test_retired_google_account_operations_are_absent_from_current_routes(self):
        route_used = set().union(*self.route_operations.values())
        retired_google_operations = {
            "account_complete_pending_google_link",
            "account_consume_pending_google_login",
            "account_create_pending_google_link",
            "account_create_pending_google_login",
            "account_google_link_status",
            "account_pending_google_code_verifier",
            "account_pending_google_discord_user_id",
            "account_pending_google_login_code_verifier",
            "account_pending_google_login_nonce_digest",
            "account_pending_google_nonce_digest",
            "account_refresh_discord_credentials",
            "account_resolve_google_identity",
            "account_unlink_google_for_discord_user",
        }
        self.assertFalse(
            route_used & retired_google_operations,
            "Retired Google account operations must not return to active Flask routes",
        )

    def test_public_verification_routes_use_only_token_bound_worker_operations(self):
        self.assertEqual(
            self.route_operations["verify_page"],
            {"verify_challenge_form_snapshot"},
        )
        self.assertEqual(
            self.route_operations["verify_submit"],
            {
                "verify_challenge_form_snapshot",
                "verify_record_failed_attempt",
                "verify_complete",
            },
        )

    def test_github_release_webhook_operation_is_in_route_inventory(self):
        self.assertEqual(
            self.route_operations["github_release_webhook"],
            {"api_handle_github_release"},
        )

    def test_worker_route_names_exist_in_real_flask_route_modules(self):
        self.assertTrue(self.worker_routes)
        self.assertTrue(self.worker_routes.issubset(WORKER_ROUTE_CONTRACTS))
        self.assertTrue(set(WORKER_ROUTE_CONTRACTS).issubset(self.route_operations))

    def test_every_worker_route_has_explicit_security_metadata(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                self.assertTrue(contract["methods"])
                self.assertIn(contract["auth"], {"public", "bearer-token", "bearer-token-and-turnstile", "github-hmac"})
                self.assertTrue(contract["data_classification"])
                self.assertIsInstance(contract["operations"], frozenset)

    def test_declared_operations_match_scanned_flask_bot_service_calls(self):
        for endpoint, contract in WORKER_ROUTE_CONTRACTS.items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    self.route_operations[endpoint],
                    contract["operations"],
                    f"{endpoint} changed its direct/imported BotService calls; review its contract",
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


    def test_every_supported_worker_operation_is_implemented_by_fetch_client(self):
        client_path = REPOSITORY_ROOT / "cloudflare-spike/src/bot_service_client.py"
        client_tree = ast.parse(
            client_path.read_text(encoding="utf-8"),
            filename=str(client_path),
        )
        client_class = next(
            node for node in client_tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "CloudflareFetchBotService"
        )
        implemented = {
            node.name for node in client_class.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        missing = WORKER_SUPPORTED_OPERATIONS - implemented
        self.assertFalse(
            missing,
            "Worker capability allowlist contains operations missing from "
            f"CloudflareFetchBotService: {sorted(missing)}",
        )


if __name__ == "__main__":
    unittest.main()
