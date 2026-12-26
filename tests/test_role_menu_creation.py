"""Regression tests for safe role-menu construction."""
import ast
from pathlib import Path


def test_role_menu_additem_rejects_unsafe_roles_before_persisting():
    tree = ast.parse(Path("main.py").read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "config_rolemenu_additem"
    )

    guard_index = next(
        index for index, node in enumerate(function.body)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and isinstance(node.test.operand, ast.Call)
        and isinstance(node.test.operand.func, ast.Name)
        and node.test.operand.func.id == "is_safe_self_service_role"
    )
    persist_index = next(
        index for index, node in enumerate(function.body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "update_config"
    )
    append_index = next(
        index for index, node in enumerate(function.body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "append"
    )

    assert guard_index < append_index < persist_index


def test_role_menu_additem_validates_pending_storage_shape():
    tree = ast.parse(Path("main.py").read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "config_rolemenu_additem"
    )
    source = ast.get_source_segment(Path("main.py").read_text(encoding="utf-8"), function)
    assert 'isinstance(items, list)' in source
    assert 'isinstance(item, dict)' in source
