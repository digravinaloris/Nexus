"""Regression tests for setup wizard component authorization."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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


def test_setup_wizard_revalidates_requester_guild_admin_and_lock_state():
    source = (ROOT / "services" / "setup_wizard.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    method = _class_method(module, "SetupWizardView", "interaction_check")
    attributes = {
        node.attr for node in ast.walk(method)
        if isinstance(node, ast.Attribute)
    }
    assert {"guild_id", "author_id", "guild", "administrator", "locked_guilds",
            "guild_lock_state_ready"} <= attributes
    calls = [
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "guild_command_access_allowed"
    ]
    assert len(calls) == 1, (
        "SetupWizardView must re-check the shared fail-closed guild-lock policy "
        "for every component interaction"
    )


def test_setup_wizard_receives_live_bot_lock_state():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    calls = [
        node for node in ast.walk(module)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SetupWizardView"
    ]
    assert len(calls) == 1
    assert len(calls[0].args) == 3, (
        "SetupWizardView must receive the bot so it can revalidate live lock state"
    )
