"""Regression tests for concurrent first-use case counter upserts."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

import core
from stores import sanctions_store


@pytest.fixture
def mongo_db():
    client = mongomock.MongoClient()
    database = client["discordbot"]
    core.init_db(client, database)
    yield database
    core.reset()


def test_case_counter_retries_when_another_worker_creates_guild_counter(monkeypatch, mongo_db):
    class RacingCollection:
        def __init__(self):
            self.calls = []

        def find_one_and_update(self, query, update, **kwargs):
            self.calls.append((query, update, kwargs))
            if len(self.calls) == 1:
                raise DuplicateKeyError("concurrent first insert won")
            return {"_id": "42", "seq": 2}

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "case_counters": collection})

    assert sanctions_store.get_next_case_id(42) == 2
    assert len(collection.calls) == 2
    assert collection.calls[0][0] == {"_id": "42"}
    assert collection.calls[0][1] == {"$inc": {"seq": 1}}
    assert collection.calls[0][2]["upsert"] is True
    assert collection.calls[0][2]["return_document"] == ReturnDocument.AFTER
    assert collection.calls[1][0] == {"_id": "42"}
    assert collection.calls[1][1] == {"$inc": {"seq": 1}}
    assert collection.calls[1][2]["upsert"] is False
    assert collection.calls[1][2]["return_document"] == ReturnDocument.AFTER


def test_case_counter_reraises_when_race_winner_cannot_be_found(monkeypatch, mongo_db):
    class RacingCollection:
        def __init__(self):
            self.calls = 0

        def find_one_and_update(self, _query, _update, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise DuplicateKeyError("concurrent first insert won")
            return None

    collection = RacingCollection()
    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "case_counters": collection})

    with pytest.raises(DuplicateKeyError, match="concurrent first insert won"):
        sanctions_store.get_next_case_id(42)
    assert collection.calls == 2
