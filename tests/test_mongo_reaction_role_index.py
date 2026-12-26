"""Reaction-role mapping uniqueness and legacy migration regressions."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_merges_duplicate_reaction_role_mappings():
    client = mongomock.MongoClient()
    mappings = client["discordbot"]["reaction_roles"]
    mappings.insert_many([
        {
            "guild_id": "10", "message_id": "100", "emoji": "🔥",
            "channel_id": "200", "role_id": "300", "creator_id": "400",
        },
        {
            "guild_id": "10", "message_id": "100", "emoji": "🔥",
            "channel_id": "201", "role_id": "301",
        },
        {
            "guild_id": "10", "message_id": "101", "emoji": "🔥",
            "channel_id": "202", "role_id": "302",
        },
    ])

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    rows = list(mappings.find({
        "guild_id": "10", "message_id": "100", "emoji": "🔥",
    }))
    assert len(rows) == 1
    assert rows[0]["channel_id"] == "201"
    assert rows[0]["role_id"] == "301"
    assert rows[0]["creator_id"] == "400"
    assert mappings.count_documents({
        "guild_id": "10", "message_id": "101", "emoji": "🔥",
    }) == 1

    assert mappings.index_information()["uniq_reaction_role_mapping"]["unique"] is True
    with pytest.raises(DuplicateKeyError):
        mappings.insert_one({
            "guild_id": "10", "message_id": "100", "emoji": "🔥",
            "channel_id": "999", "role_id": "999",
        })


def test_reaction_role_unique_index_is_scoped_to_complete_string_keys():
    client = mongomock.MongoClient()
    mappings = client["discordbot"]["reaction_roles"]
    mappings.insert_one({"guild_id": "10", "message_id": "100", "emoji": "🔥"})
    mappings.insert_one({"guild_id": "10", "message_id": "100"})

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    assert mappings.count_documents({"guild_id": "10", "message_id": "100"}) == 2
