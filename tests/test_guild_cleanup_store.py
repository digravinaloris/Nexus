"""Regression tests for complete guild data cleanup."""
import os
import sys

import pytest

if os.getenv("CI"):
    import mongomock
else:
    mongomock = pytest.importorskip("mongomock")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import nexus_runtime.core as core  # noqa: E402
from stores.guild_cleanup_store import cleanup_guild_data  # noqa: E402


@pytest.fixture
def mongo_db():
    client = mongomock.MongoClient()
    database = client["discordbot"]
    core.init_db(client, database)
    yield database
    core.reset()


def test_cleanup_removes_every_guild_scoped_collection_and_case_counter(mongo_db):
    guild_id = "123456789012345678"
    other_guild_id = "987654321098765432"
    guild_collections = (
        "config",
        "warns",
        "locked_channels",
        "sanctions",
        "reaction_roles",
        "notes",
        "audit_log",
        "ban_appeals",
        "server_backups",
        "invite_uses",
        "role_menus",
        "scheduled_announcements",
        "quarantine",
        "reminders",
        "faq",
        "verification_challenges",
        "sticky_messages",
    )

    for name in guild_collections:
        collection = mongo_db[name]
        collection.insert_one({"guild_id": guild_id, "marker": "removed"})
        collection.insert_one({"guild_id": other_guild_id, "marker": "preserved"})

    mongo_db["case_counters"].insert_one({"_id": guild_id, "seq": 8})
    mongo_db["case_counters"].insert_one({"_id": other_guild_id, "seq": 3})

    cleanup_guild_data(int(guild_id))

    for name in guild_collections:
        collection = mongo_db[name]
        assert collection.count_documents({"guild_id": guild_id}) == 0, name
        assert collection.count_documents({"guild_id": other_guild_id}) == 1, name

    assert mongo_db["case_counters"].find_one({"_id": guild_id}) is None
    assert mongo_db["case_counters"].find_one({"_id": other_guild_id})["seq"] == 3


def test_cleanup_preserves_global_state_and_personal_reminders(mongo_db):
    mongo_db["bot_state"].insert_one({"_id": "global", "value": True})
    mongo_db["account_links"].insert_one({"_id": "discord-user"})
    mongo_db["killswitch_tokens"].insert_one({"token": "global-token"})
    mongo_db["templates"].insert_one({"name": "global-template"})
    mongo_db["reminders"].insert_one({
        "user_id": "42", "guild_id": None, "text": "Personal reminder",
    })

    cleanup_guild_data("123456789012345678")

    assert mongo_db["bot_state"].count_documents({}) == 1
    assert mongo_db["account_links"].count_documents({}) == 1
    assert mongo_db["killswitch_tokens"].count_documents({}) == 1
    assert mongo_db["templates"].count_documents({}) == 1
    assert mongo_db["reminders"].count_documents({"guild_id": None}) == 1
