"""FAQ guild-document migration and concurrent-upsert regression tests."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_merges_duplicate_faq_documents_and_adds_unique_index():
    client = mongomock.MongoClient()
    faq = client["discordbot"]["faq"]
    shared = {"id": "abcd", "keywords": ["help"], "response": "First answer"}
    faq.insert_many([
        {
            "guild_id": "10",
            "enabled": False,
            "entries": [shared],
        },
        {
            "guild_id": "10",
            "enabled": True,
            "entries": [
                shared,
                {"id": "abcd", "keywords": ["rules"], "response": "Second answer"},
                {"id": "ef01", "keywords": ["support"], "response": "Contact staff"},
            ],
        },
    ])

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    documents = list(faq.find({"guild_id": "10"}))
    assert len(documents) == 1
    document = documents[0]
    assert document["enabled"] is True
    assert len(document["entries"]) == 3
    assert {entry["response"] for entry in document["entries"]} == {
        "First answer",
        "Second answer",
        "Contact staff",
    }
    assert len({entry["id"] for entry in document["entries"]}) == 3

    indexes = faq.index_information()
    assert indexes["uniq_faq_per_guild"]["unique"] is True
    with pytest.raises(DuplicateKeyError):
        faq.insert_one({"guild_id": "10", "enabled": False, "entries": []})


def test_add_faq_entry_retries_when_another_writer_wins_upsert(monkeypatch):
    import core
    from stores import faq_store

    class RacingCollection:
        def __init__(self):
            self.calls = []

        def update_one(self, query, update, **kwargs):
            self.calls.append((query, update, kwargs))
            if len(self.calls) == 1:
                raise DuplicateKeyError("concurrent insert won")
            return SimpleNamespace(modified_count=1)

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "faq": collection})
    try:
        entry = {"id": "abcd", "keywords": ["help"], "response": "Answer"}
        faq_store.add_faq_entry(10, entry)
        assert collection.calls[0][2]["upsert"] is True
        assert collection.calls[1][2]["upsert"] is False
        assert collection.calls[1][1] == {"$push": {"entries": entry}}
    finally:
        core.reset()


def test_get_or_create_faq_recovers_from_concurrent_first_insert(monkeypatch):
    import core
    from stores import faq_store

    document = {"guild_id": "10", "enabled": False, "entries": []}

    class RacingCollection:
        def insert_one(self, _document):
            raise DuplicateKeyError("concurrent insert won")

        def find_one(self, _query):
            return document

    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "faq": RacingCollection()})
    try:
        assert faq_store.get_or_create_faq(10) is document
    finally:
        core.reset()


def test_faq_upsert_helpers_retry_without_upsert_after_duplicate_key(monkeypatch):
    import core
    from stores import faq_store

    class RacingCollection:
        def __init__(self):
            self.calls = []

        def update_one(self, query, update, **kwargs):
            self.calls.append((query, update, kwargs))
            if len(self.calls) == 1:
                raise DuplicateKeyError("concurrent insert won")
            return SimpleNamespace(modified_count=1)

    for operation in (
        lambda: faq_store.set_faq_enabled(10, True),
        lambda: faq_store.save_faq_entries(10, [{"id": "abcd"}]),
    ):
        collection = RacingCollection()
        monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "faq": collection})
        try:
            operation()
            assert collection.calls[0][2]["upsert"] is True
            assert collection.calls[1][2]["upsert"] is False
        finally:
            core.reset()
