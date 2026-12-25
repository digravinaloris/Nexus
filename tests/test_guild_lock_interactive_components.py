"""Regression tests for guild-lock enforcement in interactive component callbacks."""
import ast
from pathlib import Path


def _class_method(module, class_name, method_name):
    cls = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == class_name
    )
    return next(
        node for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == method_name
    )


def test_state_changing_component_callbacks_apply_the_shared_guild_lock():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    expected = {
        ("TicketCloseView", "close_ticket"),
        ("TicketOpenModal", "on_submit"),
        ("TicketPanelView", "open_ticket"),
        ("RoleMappingView", "confirm"),
        ("ApplicationDecisionView", "accept"),
        ("ApplicationDecisionView", "refuse"),
    }
    for class_name, method_name in expected:
        method = _class_method(module, class_name, method_name)
        calls = [
            node for node in ast.walk(method)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "check_guild_command_lock"
        ]
        assert len(calls) == 1, (
            f"{class_name}.{method_name} must apply the shared guild-lock policy exactly once"
        )


def test_role_mapping_confirmation_is_bound_to_the_requesting_admin_and_guild():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    method = _class_method(module, "RoleMappingView", "confirm")
    attributes = {
        node.attr for node in ast.walk(method)
        if isinstance(node, ast.Attribute)
    }
    assert "guild_id" in attributes
    assert "requester_id" in attributes
    assert "administrator" in attributes
