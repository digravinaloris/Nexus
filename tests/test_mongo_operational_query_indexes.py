"""Operational query indexes for secondary MongoDB collections."""

from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_operational_store_query_indexes():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    expected = {
        "role_menus": {
            "idx_role_menus_guild_cleanup": [("guild_id", 1)],
        },
        "scheduled_announcements": {
            "idx_scheduled_announcements_guild_cleanup": [("guild_id", 1)],
        },
        "quarantine": {
            "idx_quarantine_guild_cleanup": [("guild_id", 1)],
        },
        "reminders": {
            "idx_reminders_guild_cleanup": [("guild_id", 1)],
        },
        "verification_challenges": {
            "idx_verification_challenges_guild_cleanup": [("guild_id", 1)],
        },
        "sticky_messages": {
            "idx_sticky_messages_guild_cleanup": [("guild_id", 1)],
        },
        "audit_log": {
            "idx_audit_log_guild_recent": [
                ("guild_id", 1), ("timestamp", -1),
            ],
        },
        "notes": {
            "idx_notes_member_latest": [
                ("guild_id", 1), ("user_id", 1), ("timestamp", -1),
            ],
        },
        "server_backups": {
            "idx_server_backups_guild_latest": [
                ("guild_id", 1), ("created_at", -1),
            ],
        },
        "quarantine": {
            "idx_quarantine_guild_cleanup": [("guild_id", 1)],
            "idx_quarantine_pending_review": [
                ("reviewed", 1), ("reminded", 1),
            ],
        },
        "scheduled_announcements": {
            "idx_scheduled_announcements_guild_cleanup": [("guild_id", 1)],
            "idx_scheduled_pending_delivery": [
                ("sent", 1), ("send_at", 1),
            ],
        },
        "reminders": {
            "idx_reminders_guild_cleanup": [("guild_id", 1)],
            "idx_reminders_pending_delivery": [
                ("sent", 1), ("due_at", 1),
            ],
        },
    }

    for collection_name, indexes in expected.items():
        actual = client["discordbot"][collection_name].index_information()
        for index_name, key in indexes.items():
            assert actual[index_name]["key"] == key
            assert actual[index_name].get("unique") is not True
