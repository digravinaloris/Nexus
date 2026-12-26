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
