"""Regression tests for fail-closed guild-lock enforcement on verification UI."""
import ast
from pathlib import Path


def test_verification_button_uses_shared_fail_closed_guild_lock_policy():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    view = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "VerificationView"
    )
    callback = next(
        node for node in view.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "verify"
    )
    calls = [
        node for node in ast.walk(callback)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "guild_command_access_allowed"
    ]
    assert len(calls) == 1, "VerificationView.verify must use the shared guild-lock policy"
    call = calls[0]
    assert len(call.args) == 4
    attributes = {
        node.attr for node in ast.walk(call)
        if isinstance(node, ast.Attribute)
    }
    assert {"locked_guilds", "guild_lock_state_ready", "guild_id", "user"} <= attributes
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_guild_locked"
        for node in ast.walk(callback)
    )
