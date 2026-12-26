"""Verification challenge lookup and cleanup index regressions."""

from types import SimpleNamespace

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_verification_challenge_indexes():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    challenges = client["discordbot"]["verification_challenges"]
    indexes = challenges.index_information()

    token_index = indexes["uniq_verification_challenge_token"]
    assert token_index["key"] == [("token", 1)]
    assert token_index["unique"] is True
    assert token_index["partialFilterExpression"] == {"token": {"$type": "string"}}

    member_index = indexes["idx_verification_challenge_member_latest"]
    assert member_index["key"] == [
        ("guild_id", 1), ("user_id", 1), ("used", 1), ("created_at", -1),
    ]
    assert member_index.get("unique") is not True

    active_index = indexes["uniq_active_verification_challenge_per_member"]
    assert active_index["key"] == [("active_key", 1)]
    assert active_index["unique"] is True
    assert active_index["partialFilterExpression"] == {
        "active_key": {"$type": "string"},
        "used": False,
    }

    expiry_index = indexes["idx_verification_challenge_expiry_cleanup"]
    assert expiry_index["key"] == [("expires_at", 1)]
    assert expiry_index.get("unique") is not True


def test_verification_challenge_token_index_rejects_duplicate_tokens_but_ignores_malformed_rows():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    challenges = client["discordbot"]["verification_challenges"]
    challenges.insert_one({"token": "secure-token"})
    with pytest.raises(DuplicateKeyError):
        challenges.insert_one({"token": "secure-token"})

    challenges.insert_one({"token": None, "legacy": True})
    challenges.insert_one({"token": None, "legacy": True})
    assert challenges.count_documents({"token": None}) == 2


def test_active_challenge_index_allows_only_one_unused_challenge_per_member():
    client = mongomock.MongoClient()
    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())
    challenges = client["discordbot"]["verification_challenges"]
    challenges.insert_one({
        "guild_id": "111", "user_id": "7", "used": False,
        "active_key": "111:7", "token": "first",
    })
    with pytest.raises(DuplicateKeyError):
        challenges.insert_one({
            "guild_id": "111", "user_id": "7", "used": False,
            "active_key": "111:7", "token": "second",
        })

    # Consumed records are outside the partial index; a fresh challenge may replace them.
    challenges.update_one({"token": "first"}, {"$set": {"used": True}})
    challenges.insert_one({
        "guild_id": "111", "user_id": "7", "used": False,
        "active_key": "111:7", "token": "replacement",
    })
    assert challenges.count_documents({"active_key": "111:7", "used": False}) == 1
