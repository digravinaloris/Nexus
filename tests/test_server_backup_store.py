"""Regression tests for bounded server-backup retention and listing."""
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
from stores.server_backup_store import insert_server_backup, list_server_backups  # noqa: E402


@pytest.fixture
def mongo_db():
    client = mongomock.MongoClient()
    database = client["discordbot"]
    core.init_db(client, database)
    yield database
    core.reset()


def test_insert_server_backup_retains_only_five_newest_for_its_guild(mongo_db):
    guild_id = "123456789012345678"
    other_guild_id = "987654321098765432"

    mongo_db["server_backups"].insert_many([
        {
            "guild_id": guild_id,
            "created_at": timestamp,
            "snapshot": timestamp,
        }
        for timestamp in range(1007)
    ])
    mongo_db["server_backups"].insert_one({
        "guild_id": other_guild_id,
        "created_at": 1,
        "snapshot": "other guild",
    })

    insert_server_backup({
        "guild_id": guild_id,
        "created_at": 1007,
        "snapshot": 1007,
    })

    backups = list_server_backups(guild_id)
    assert [backup["created_at"] for backup in backups] == [1007, 1006, 1005, 1004, 1003]
    assert mongo_db["server_backups"].count_documents(
        {"guild_id": other_guild_id}
    ) == 1


def test_list_server_backups_returns_only_five_newest(mongo_db):
    guild_id = "123456789012345678"
    mongo_db["server_backups"].insert_many([
        {
            "guild_id": guild_id,
            "created_at": timestamp,
            "snapshot": timestamp,
        }
        for timestamp in range(8)
    ])

    backups = list_server_backups(guild_id)

    assert [backup["created_at"] for backup in backups] == [7, 6, 5, 4, 3]
