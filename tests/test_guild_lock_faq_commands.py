"""Regression tests for guild-lock enforcement on FAQ administration."""
import ast
from pathlib import Path
from types import SimpleNamespace

from services.guild_lock_state import guild_command_access_allowed


def _member(*, administrator):
    return SimpleNamespace(
        guild_permissions=SimpleNamespace(administrator=administrator)
    )


def test_faq_admin_commands_fail_closed_until_lock_snapshot_is_ready():
    assert not guild_command_access_allowed(set(), False, 42, _member(administrator=True))


def test_faq_admin_commands_are_blocked_for_non_admins_when_guild_is_locked():
    assert not guild_command_access_allowed({42}, True, 42, _member(administrator=False))


def test_faq_admin_commands_allow_admins_on_locked_guilds():
    assert guild_command_access_allowed({42}, True, 42, _member(administrator=True))


def test_faq_admin_commands_are_available_when_guild_is_unlocked():
    assert guild_command_access_allowed(set(), True, 42, _member(administrator=True))


def test_every_faq_command_uses_shared_guild_lock_policy_through_admin_guard():
    source = (Path(__file__).resolve().parents[1] / "cogs" / "faq.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    expected = {"faq_add", "faq_edit", "faq_remove", "faq_list", "faq_toggle"}
    found = {
        node.name: node
        for cls in module.body if isinstance(cls, ast.ClassDef) and cls.name == "Faq"
        for node in cls.body if isinstance(node, ast.AsyncFunctionDef) and node.name in expected
    }
    assert set(found) == expected
    for name, function in found.items():
        calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_require_admin"
        ]
        assert len(calls) == 1, f"{name} must use the shared admin/lock guard"
        assert len(calls[0].args) == 2, f"{name} must pass the bot lock state"
