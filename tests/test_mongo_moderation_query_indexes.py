"""Moderation store query indexes."""

from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_moderation_query_indexes():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    expected = {
        "sanctions": {
            "idx_sanctions_guild_recent": [
                ("guild_id", 1), ("timestamp", -1),
            ],
            "idx_sanctions_member_history": [
                ("guild_id", 1), ("user_id", 1), ("timestamp", -1),
            ],
            "idx_sanctions_guild_type_recent": [
                ("guild_id", 1), ("type", 1), ("timestamp", -1),
            ],
            "idx_sanctions_guild_case": [
                ("guild_id", 1), ("case_id", 1),
            ],
            "idx_sanctions_active_tempbans": [
                ("type", 1), ("unban_at", 1),
            ],
        },
        "ban_appeals": {
            "idx_ban_appeals_token": [("token", 1)],
            "idx_ban_appeals_guild_status_submitted": [
                ("guild_id", 1), ("status", 1), ("submitted_at", -1),
            ],
            "idx_ban_appeals_guild_case": [
                ("guild_id", 1), ("case_id", 1),
            ],
        },
        "locked_channels": {
            "idx_locked_channels_guild_channel": [
                ("guild_id", 1), ("channel_id", 1),
            ],
        },
    }

    for collection_name, indexes in expected.items():
        actual = client["discordbot"][collection_name].index_information()
        for index_name, key in indexes.items():
            assert actual[index_name]["key"] == key
            assert actual[index_name].get("unique") is not True
