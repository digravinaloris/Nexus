import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _appeal_command_calls(command_name):
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    command = next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == command_name
    )
    return [
        (node.func.id, node.lineno)
        for node in ast.walk(command)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]


def test_slash_appeal_accept_claims_before_reversal_and_keeps_failed_finalization_locked():
    calls = _appeal_command_calls("appeal_accept")
    lines = {}
    for name, line in calls:
        lines.setdefault(name, []).append(line)

    assert min(lines["claim_sanction_appeal_by_case"]) < min(lines["reverse_sanction"])
    assert min(lines["reverse_sanction"]) < min(lines["resolve_sanction_appeal_by_case"])
    assert "release_sanction_appeal_claim_by_case" in lines


def test_slash_appeal_deny_uses_atomic_claim_before_resolution():
    calls = _appeal_command_calls("appeal_deny")
    lines = {}
    for name, line in calls:
        lines.setdefault(name, []).append(line)

    assert min(lines["claim_sanction_appeal_by_case"]) < min(lines["resolve_sanction_appeal_by_case"])
    assert "release_sanction_appeal_claim_by_case" in lines
