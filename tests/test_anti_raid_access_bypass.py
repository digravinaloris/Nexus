"""Regression tests for role-grant paths while anti-raid protection is active."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _module(path):
    return ast.parse((ROOT / path).read_text(encoding="utf-8"))


def _function(module, name):
    return next(
        node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _class_method(module, class_name, method_name):
    cls = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    return next(
        node for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == method_name
    )


def _guard_source(source, node):
    return ast.get_source_segment(source, node) or ""


def test_verify_button_refuses_non_admins_during_raid_lock():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    method = _class_method(_module("main.py"), "VerificationView", "verify")
    guards = [
        node for node in ast.walk(method)
        if isinstance(node, ast.If)
        and "bot.locked_guilds" in _guard_source(source, node.test)
        and "guild_permissions" in _guard_source(source, node.test)
        and "administrator" in _guard_source(source, node.test)
    ]
    assert guards, "Verify button must stop non-admin verification while the guild is locked"


def test_reaction_role_add_and_remove_are_paused_during_raid_lock():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = _module("main.py")
    for handler_name in ("on_raw_reaction_add", "on_raw_reaction_remove"):
        handler = _function(module, handler_name)
        guards = [
            node for node in ast.walk(handler)
            if isinstance(node, ast.If)
            and "payload.guild_id" in _guard_source(source, node.test)
            and "bot.locked_guilds" in _guard_source(source, node.test)
        ]
        assert guards, f"{handler_name} must not change reaction roles while the guild is locked"


def test_web_turnstile_grant_refuses_roles_during_raid_lock():
    source = (ROOT / "web/in_process_bot_service.py").read_text(encoding="utf-8")
    module = _module("web/in_process_bot_service.py")
    method = next(
        node for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "api_grant_verified"
    )
    body = _guard_source(source, method)
    assert 'int(guild_id) in getattr(bot, "locked_guilds", set())' in body
    assert "Verification is temporarily paused" in body
