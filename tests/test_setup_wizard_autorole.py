"""Regression tests for auto-role validation in the setup wizard."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_setup_wizard_rejects_unsafe_autoroles_before_persisting_them():
    source = (ROOT / "services" / "setup_wizard.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "pick_autorole"
    )
    safety_guard = next(
        (
            node for node in handler.body
            if isinstance(node, ast.If)
            and any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "is_safe_self_service_role"
                for call in ast.walk(node.test)
            )
        ),
        None,
    )
    assert safety_guard is not None, "the wizard must call the shared role safety policy"
    assert any(isinstance(node, ast.Return) for node in ast.walk(safety_guard)), (
        "unsafe selections must return before persisting a role"
    )

    selected_role_writes = [
        node for node in handler.body
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "update_config"
        and len(node.value.args) >= 3
        and isinstance(node.value.args[1], ast.Constant)
        and node.value.args[1].value == "autorole"
        and isinstance(node.value.args[2], ast.Attribute)
        and node.value.args[2].attr == "id"
    ]
    assert len(selected_role_writes) == 1
    assert handler.body.index(safety_guard) < handler.body.index(selected_role_writes[0]), (
        "selected roles must pass validation before persistence"
    )

    safety_call = next(
        call for call in ast.walk(safety_guard.test)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "is_safe_self_service_role"
    )
    assert len(safety_call.args) == 2
    assert isinstance(safety_call.args[1], ast.Attribute)
    assert safety_call.args[1].attr == "me"


def test_setup_wizard_explains_why_an_unsafe_autorole_was_rejected():
    source = (ROOT / "services" / "setup_wizard.py").read_text(encoding="utf-8")
    assert "Choose an ordinary role below Nexus" in source
