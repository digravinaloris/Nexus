"""Regression tests for persistent anti-nuke lock activation."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_anti_nuke_persists_lock_before_audit_and_notifications():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "on_audit_log_entry_create"
    )

    calls = [
        (node.lineno, node.func.id, node)
        for node in ast.walk(handler)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    persist_calls = [
        (line, node) for line, name, node in calls
        if name == "add_locked_guild_id"
    ]
    assert len(persist_calls) == 1, "Anti-nuke must persist the guild lock"
    persist_line, persist_node = persist_calls[0]
    assert len(persist_node.args) == 1
    assert ast.unparse(persist_node.args[0]) == "guild.id"

    memory_lock_lines = [
        node.lineno for node in ast.walk(handler)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add"
        and ast.unparse(node.func.value) == "bot.locked_guilds"
    ]
    audit_lines = [
        node.lineno for node in ast.walk(handler)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "record_audit"
    ]
    assert memory_lock_lines and audit_lines
    assert memory_lock_lines[0] < persist_line < audit_lines[0]

    # Persistence failure must not undo the in-memory lock or abort owner alerts.
    persist_try = next(
        node for node in ast.walk(handler)
        if isinstance(node, ast.Try)
        and any(
            isinstance(child, ast.Expr)
            and isinstance(child.value, ast.Call)
            and isinstance(child.value.func, ast.Name)
            and child.value.func.id == "add_locked_guild_id"
            for child in node.body
        )
    )
    assert persist_try.handlers
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "log_json"
        for handler_node in persist_try.handlers
        for node in ast.walk(handler_node)
    )
