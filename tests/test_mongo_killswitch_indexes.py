"""Kill-switch token lookup index regression coverage."""

from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_killswitch_token_lookup_index():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    indexes = client["discordbot"]["killswitch_tokens"].index_information()
    token_index = indexes["idx_killswitch_tokens_token"]

    assert token_index["key"] == [("token", 1)]
    assert token_index.get("unique") is not True
