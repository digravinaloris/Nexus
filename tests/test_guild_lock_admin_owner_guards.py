"""Regression tests for guild-lock enforcement in shared admin/owner guards."""
import ast
from pathlib import Path


def _predicate_for_guard(module, guard_name):
    guard = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == guard_name
    )
    predicate = next(
        node for node in guard.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "predicate"
    )
    return predicate


def test_admin_guard_checks_guild_lock_before_granting_admin_access():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    predicate = _predicate_for_guard(module, "has_admin")
    calls = [
        node for node in ast.walk(predicate)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "check_guild_command_lock"
    ]
    assert len(calls) == 1, "has_admin must apply the shared fail-closed guild lock check"


def test_owner_guard_checks_guild_lock_before_granting_owner_access():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    predicate = _predicate_for_guard(module, "has_owner")
    calls = [
        node for node in ast.walk(predicate)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "check_guild_command_lock"
    ]
    assert len(calls) == 1, "has_owner must apply the shared fail-closed guild lock check"
