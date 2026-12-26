"""Regression tests for auto-role validation in the setup wizard."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_setup_wizard_rejects_unsafe_autoroles_before_persisting_them():
    source = (ROOT / "services" / "setup_wizard.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    view = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "SetupWizardView"
    )
    handler = next(
        node for node in view.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "pick_autorole"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_safe_self_service_role"
        and len(node.args) == 2
        and isinstance(node.args[1], ast.Attribute)
        and node.args[1].attr == "me"
        for node in ast.walk(handler)
    ), "the wizard must use the shared safety policy and live bot hierarchy"

    selected_role_writes = [
        node for node in ast.walk(handler)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "update_config"
        and len(node.args) >= 3
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "autorole"
        and isinstance(node.args[2], ast.Attribute)
        and node.args[2].attr == "id"
    ]
    assert len(selected_role_writes) == 1

    parents = {
        child: parent
        for parent in ast.walk(handler)
        for child in ast.iter_child_nodes(parent)
    }
    current = selected_role_writes[0]
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.If):
            condition = ast.get_source_segment(source, current.test) or ""
            if "is_safe_self_service_role" in condition:
                break
    else:
        raise AssertionError("selected roles must pass safety validation before persistence")


def test_setup_wizard_explains_why_an_unsafe_autorole_was_rejected():
    source = (ROOT / "services" / "setup_wizard.py").read_text(encoding="utf-8")
    assert "Choose an ordinary role below Nexus" in source
