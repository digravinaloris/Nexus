"""Regression tests for guild-lock enforcement on application submissions."""
import ast
from pathlib import Path


def test_application_submission_uses_shared_fail_closed_guild_lock_policy():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    modal = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationModal"
    )
    callback = next(
        node for node in modal.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_submit"
    )
    assert callback.body, "ApplicationModal.on_submit must enforce the guild lock before side effects"
    guard = callback.body[0]
    assert isinstance(guard, ast.If)
    assert isinstance(guard.test, ast.UnaryOp) and isinstance(guard.test.op, ast.Not)
    call = guard.test.operand
    assert isinstance(call, ast.Await)
    assert isinstance(call.value, ast.Call)
    assert isinstance(call.value.func, ast.Name)
    assert call.value.func.id == "check_guild_command_lock"
    assert len(call.value.args) == 1
    assert isinstance(call.value.args[0], ast.Name)
    assert call.value.args[0].id == "interaction"
    assert any(
        isinstance(node, ast.Return)
        for node in ast.walk(guard)
    ), "ApplicationModal.on_submit must return when the guild lock blocks the submission"
