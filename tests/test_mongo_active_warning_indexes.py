"""Active warning counter query index regression coverage."""

from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_active_warning_lookup_index():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    indexes = client["discordbot"]["warns"].index_information()
    assert indexes["idx_warns_guild_active_count"]["key"] == [
        ("guild_id", 1),
        ("count", 1),
    ]
    assert indexes["idx_warns_guild_active_count"].get("unique") is not True
