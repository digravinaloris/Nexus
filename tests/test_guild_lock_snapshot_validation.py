"""Regression tests for fail-closed persisted guild-lock snapshots."""
import ast
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


class FakeCollection:
    def __init__(self, document):
        self.document = document

    def find_one(self, query):
        assert query == {"_id": "guild_locks"}
        return self.document


def load_get_locked_guild_ids(document):
    source = (ROOT / "stores" / "config_store.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_locked_guild_ids"
    )
    isolated = ast.Module(body=[function], type_ignores=[])
    namespace = {"col": type("Core", (), {"bot_state": FakeCollection(document)})()}
    exec(compile(ast.fix_missing_locations(isolated), "<guild-lock-store>", "exec"), namespace)
    return namespace["get_locked_guild_ids"]


def test_missing_guild_lock_document_is_an_empty_snapshot():
    assert load_get_locked_guild_ids(None)() == set()


def test_valid_persisted_guild_locks_are_loaded_as_integer_ids():
    load = load_get_locked_guild_ids({"locked_guild_ids": ["123", 456]})
    assert load() == {123, 456}


def test_missing_lock_field_is_backward_compatible():
    assert load_get_locked_guild_ids({"_id": "guild_locks"})() == set()


@pytest.mark.parametrize(
    "document",
    [
        {"locked_guild_ids": "123"},
        {"locked_guild_ids": None},
        {"locked_guild_ids": ["not-an-id"]},
        {"locked_guild_ids": ["0"]},
        {"locked_guild_ids": [-1]},
        {"locked_guild_ids": [True]},
    ],
)
def test_corrupt_persisted_lock_snapshot_raises_instead_of_becoming_empty(document):
    with pytest.raises(ValueError):
        load_get_locked_guild_ids(document)()


def test_non_mapping_lock_document_fails_closed():
    with pytest.raises(ValueError):
        load_get_locked_guild_ids(["123"])()
