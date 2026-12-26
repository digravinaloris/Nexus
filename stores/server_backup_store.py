"""Persistence helpers for server structure backups."""
from bson import ObjectId
from bson.errors import InvalidId

from nexus_runtime.core import col


def insert_server_backup(backup_doc):
    result = col.server_backups.insert_one(backup_doc)
    guild_id = str(backup_doc["guild_id"])
    old_backups = col.server_backups.find(
        {"guild_id": guild_id}
    ).sort("created_at", -1).skip(5)

    # Delete stale IDs in bounded batches to avoid one database round trip
    # per backup while keeping memory use independent of the backlog size.
    stale_ids = []
    for old in old_backups:
        stale_ids.append(old["_id"])
        if len(stale_ids) == 500:
            col.server_backups.delete_many({"_id": {"$in": stale_ids}})
            stale_ids = []
    if stale_ids:
        col.server_backups.delete_many({"_id": {"$in": stale_ids}})
    return result.inserted_id


def list_server_backups(guild_id):
    return list(
        col.server_backups.find({"guild_id": str(guild_id)})
        .sort("created_at", -1)
        .limit(5)
    )


def get_server_backup(guild_id, backup_id):
    try:
        object_id = ObjectId(backup_id)
    except (TypeError, InvalidId):
        return None
    return col.server_backups.find_one({
        "_id": object_id,
        "guild_id": str(guild_id),
    })
