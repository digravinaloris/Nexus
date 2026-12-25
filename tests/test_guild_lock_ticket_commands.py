"""Regression tests for the per-guild lock policy on ticket staff commands."""
import ast
from pathlib import Path
from types import SimpleNamespace

from services.guild_lock_state import guild_command_access_allowed


def _user(*, administrator=False):
    return SimpleNamespace(
        guild_permissions=SimpleNamespace(administrator=administrator)
    )


def test_guild_command_lock_fails_closed_until_snapshot_is_ready():
    assert not guild_command_access_allowed(set(), False, 123, _user(administrator=True))
    assert not guild_command_access_allowed({123}, False, 123, _user())


def test_unlocked_guild_allows_normal_ticket_staff():
    assert guild_command_access_allowed(set(), True, 123, _user())


def test_locked_guild_allows_administrators_but_blocks_support_staff():
    locked = {123}
    assert guild_command_access_allowed(locked, True, 123, _user(administrator=True))
    assert not guild_command_access_allowed(locked, True, 123, _user())


def test_all_ticket_staff_commands_apply_the_shared_guild_lock_check():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    expected = {
        "config_ticket_reopen",
        "config_ticket_assign",
        "config_ticket_unassign",
        "config_ticket_priority",
    }
    found = {
        node.name: node
        for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name in expected
    }
    assert set(found) == expected

    for name, function in found.items():
        calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "check_guild_command_lock"
        ]
        assert len(calls) == 1, f"{name} must apply the shared guild lock check exactly once"
