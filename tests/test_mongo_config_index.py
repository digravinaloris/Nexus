"""Guild configuration uniqueness and concurrent initialization regressions."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_merges_duplicate_guild_configs_and_adds_unique_index():
    client = mongomock.MongoClient()
    config = client["discordbot"]["config"]
    config.insert_many([
        {"guild_id": "10", "language": "fr", "welcome_channel_id": "100", "autorole": "200", "command_roles": {"ban": ["1"]}},
        {"guild_id": "10", "language": "en", "logs_channel": "staff-logs", "command_roles": {"kick": ["2"]}},
        {"guild_id": "20", "language": "fr"},
    ])

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    rows = list(config.find({"guild_id": "10"}))
    assert len(rows) == 1
    assert rows[0]["language"] == "en"
    assert rows[0]["welcome_channel_id"] == "100"
    assert rows[0]["autorole"] == "200"
    assert rows[0]["logs_channel"] == "staff-logs"
    assert rows[0]["command_roles"] == {"ban": ["1"], "kick": ["2"]}
    assert config.count_documents({"guild_id": "20"}) == 1

    indexes = config.index_information()
    assert indexes["uniq_config_per_guild"]["unique"] is True
    with pytest.raises(DuplicateKeyError):
        config.insert_one({"guild_id": "10", "language": "de"})


def test_get_config_recovers_when_another_worker_inserts_defaults(monkeypatch):
    import core
    from stores import config_store

    document = {"guild_id": "10", "language": "fr"}

    class RacingCollection:
        def __init__(self):
            self.reads = 0

        def find_one(self, _query):
            self.reads += 1
            return None if self.reads == 1 else document

        def insert_one(self, _document):
            raise DuplicateKeyError("concurrent insert won")

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "config": collection})
    try:
        assert config_store.get_config(10) is document
        assert collection.reads == 2
    finally:
        core.reset()


def test_config_update_retries_without_upsert_after_duplicate_key(monkeypatch):
    import core
    from stores import config_store

    class RacingCollection:
        def __init__(self):
            self.calls = []

        def update_one(self, query, update, **kwargs):
            self.calls.append((query, update, kwargs))
            if len(self.calls) == 1:
                raise DuplicateKeyError("concurrent insert won")
            return SimpleNamespace(matched_count=1, modified_count=1)

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "config": collection})
    try:
        config_store.update_config(10, "language", "fr")
        assert collection.calls[0][2]["upsert"] is True
        assert collection.calls[1][2]["upsert"] is False
        assert collection.calls[0][:2] == collection.calls[1][:2]
    finally:
        core.reset()
