""""Sticky-message channel uniqueness and legacy migration regressions."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_merges_duplicate_sticky_messages():
    client = mongomock.MongoClient()
    sticky = client["discordbot"]["sticky_messages"]
    sticky.insert_many([
        {
            "guild_id": "10", "channel_id": "100", "content": "Old rules",
            "last_message_id": "500", "last_reposted_at": "old-time",
        },
        {
            "guild_id": "10", "channel_id": "100", "content": "Updated rules",
            "last_message_id": "501", "last_reposted_at": "new-time",
        },
        {
            "guild_id": "10", "channel_id": "101", "content": "Other channel",
        },
    ])

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    rows = list(sticky.find({"channel_id": "100"}))
    assert len(rows) == 1
    assert rows[0]["guild_id"] == "10"
    assert rows[0]["content"] == "Updated rules"
    assert rows[0]["last_message_id"] == "501"
    assert rows[0]["last_reposted_at"] == "new-time"
    assert sticky.count_documents({"channel_id": "101"}) == 1

    assert sticky.index_information()["uniq_sticky_message_per_channel"]["unique"] is True
    with pytest.raises(DuplicateKeyError):
        sticky.insert_one({"guild_id": "10", "channel_id": "100", "content": "Duplicate"})


def test_sticky_message_unique_index_ignores_malformed_legacy_rows():
    client = mongomock.MongoClient()
    sticky = client["discordbot"]["sticky_messages"]
    sticky.insert_one({"channel_id": None, "content": "legacy"})

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    assert sticky.count_documents({"channel_id": None}) == 1
    index = sticky.index_information()["uniq_sticky_message_per_channel"]
    assert index["partialFilterExpression"] == {"channel_id": {"$type": "string"}}
"