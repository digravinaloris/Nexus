"""Regression tests for binding sanction appeals to the sanctioned account."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _function(module, class_name, function_name):
    cls = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    return next(
        node for node in cls.body
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
        and node.name == function_name
    )


def test_appeal_button_rejects_users_other_than_sanctioned_account():
    module = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    callback = _function(module, "AppealButton", "callback")
    source = ast.unparse(callback)
    assert "appeal.get('user_id')" in source
    assert "interaction.user.id" in source
    assert "not assigned to your account" in source


def test_appeal_modal_rechecks_owner_before_submission():
    module = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    callback = _function(module, "AppealModal", "on_submit")
    source = ast.unparse(callback)
    assert "appeal.get('user_id')" in source
    assert "interaction.user.id" in source
    assert "submit_ban_appeal" in source
    assert "not assigned to your account" in source


def test_appeal_store_update_is_scoped_to_sanctioned_user():
    module = ast.parse((ROOT / "stores/sanctions_store.py").read_text(encoding="utf-8"))
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "submit_ban_appeal"
    )
    source = ast.unparse(function)
    assert "query['user_id'] = str(user_id)" in source
    assert "query = {'token': token, 'status': 'pending'}" in source
