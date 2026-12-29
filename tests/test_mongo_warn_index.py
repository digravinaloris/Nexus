"""Mongo initialization regression tests for warning counter uniqueness."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_merges_legacy_warning_duplicates_and_adds_unique_index():
    client = mongomock.MongoClient()
    warns = client["discordbot"]["warns"]
    warns.insert_many([
        {"guild_id": "10", "user_id": "20", "count": 2},
        {"guild_id": "10", "user_id": "20", "count": 3},
        {"guild_id": "10", "user_id": "21", "count": 1},
    ])

    initialize_mongo(
        lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace()
    )

    rows = list(warns.find({"guild_id": "10", "user_id": "20"}))
    assert len(rows) == 1
    assert rows[0]["count"] == 5
    assert warns.count_documents({"guild_id": "10", "user_id": "21"}) == 1

    indexes = warns.index_information()
    assert indexes["uniq_warning_counter_per_member"]["unique"] is True
    with pytest.raises(DuplicateKeyError):
        warns.insert_one({"guild_id": "10", "user_id": "20", "count": 1})


def test_warning_index_preserves_malformed_legacy_rows():
    client = mongomock.MongoClient()
    warns = client["discordbot"]["warns"]
    warns.insert_one({"guild_id": None, "user_id": None, "count": 1})

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    assert warns.count_documents({"guild_id": None, "user_id": None}) == 1
    index = warns.index_information()["uniq_warning_counter_per_member"]
    assert index["unique"] is True
    assert index["partialFilterExpression"] == {
        "guild_id": {"$type": "string"},
        "user_id": {"$type": "string"},
    }





def test_initialize_mongo_accepts_legacy_full_unique_warning_index():
    client = mongomock.MongoClient()
    warns = client["discordbot"]["warns"]
    warns.create_index(
        [("guild_id", 1), ("user_id", 1)],
        unique=True,
        name="uniq_warning_counter_per_member",
    )
    warns.insert_one({"guild_id": "10", "user_id": "20", "count": 2})

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    index = warns.index_information()["uniq_warning_counter_per_member"]
    assert index["unique"] is True
    assert "partialFilterExpression" not in index
    with pytest.raises(DuplicateKeyError):
        warns.insert_one({"guild_id": "10", "user_id": "20", "count": 1})


def test_increment_warns_retries_duplicate_key_from_concurrent_upsert(monkeypatch):
    import core
    from stores import sanctions_store

    class RacingCollection:
        def __init__(self):
            self.calls = []

        def find_one_and_update(self, query, update, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                raise DuplicateKeyError("concurrent insert won")
            return {"guild_id": query["guild_id"], "user_id": query["user_id"], "count": 2}

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "warns": collection})
    try:
        assert sanctions_store.increment_warns(10, 20) == 2
        assert collection.calls[0]["upsert"] is True
        assert collection.calls[1]["upsert"] is False
    finally:
        core.reset()
