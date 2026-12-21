"""Regression tests for anti-raid ordering in the Discord member-join handler."""
import ast
from pathlib import Path


def test_raid_lock_precedes_quarantine_roles_autoroles_and_welcome():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_member_join"
    )

    calls = [
        node for node in ast.walk(handler)
        if isinstance(node, ast.Call)
    ]

    def call_line(name):
        matches = [
            node.lineno for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == name
        ]
        assert matches, f"Expected {name}() in on_member_join"
        return min(matches)

    def method_line(name):
        matches = [
            node.lineno for node in calls
            if isinstance(node.func, ast.Attribute) and node.func.attr == name
        ]
        assert matches, f"Expected .{name}() in on_member_join"
        return min(matches)

    assessment_line = call_line("record_join_and_assess_raid")
    username_pattern_line = call_line("record_join_name_and_check_pattern")
    lock_line = method_line("add")
    role_line = method_line("add_roles")
    welcome_line = call_line("send_welcome")
    kick_line = method_line("kick")

    # Preserve the existing account-age kick, then assess and lock before
    # any quarantine/autorole assignment or welcome side effect.
    assert kick_line < assessment_line
    assert username_pattern_line < assessment_line
    assert assessment_line < lock_line < role_line
    assert assessment_line < welcome_line

    welcome_guard = next(
        node for node in ast.walk(handler)
        if isinstance(node, ast.If)
        and any(
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "send_welcome"
            for child in ast.walk(node)
        )
    )
    guard_source = ast.get_source_segment(source, welcome_guard.test) or ""
    assert "is_guild_locked(bot.locked_guilds, bot.guild_lock_state_ready, member.guild.id)" in guard_source
