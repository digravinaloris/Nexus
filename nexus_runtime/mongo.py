"""MongoDB connection and collection initialization for the bot runtime.

The entrypoint owns the legacy module-level collection aliases for now. This
module centralizes the actual connection and stable core.col binding so that
initialization can move out of main.py without changing callers.
"""

import secrets

from . import core


COLLECTION_BINDINGS = {
    "warns_col": "warns",
    "config_col": "config",
    "locked_channels_col": "locked_channels",
    "sanctions_col": "sanctions",
    "reaction_roles_col": "reaction_roles",
    "notes_col": "notes",
    "audit_col": "audit_log",
    "bot_state_col": "bot_state",
    "killswitch_tokens_col": "killswitch_tokens",
    "case_counters_col": "case_counters",
    "sticky_messages_col": "sticky_messages",
    "ban_appeals_col": "ban_appeals",
    "server_backups_col": "server_backups",
    "invite_uses_col": "invite_uses",
    "role_menus_col": "role_menus",
    "scheduled_col": "scheduled_announcements",
    "quarantine_col": "quarantine",
    "reminders_col": "reminders",
    "templates_col": "templates",
    "account_links_col": "account_links",
}


def initialize_mongo(client_factory, mongo_uri, bot):
    """Connect to MongoDB and return the legacy collection aliases.

    client_factory is injected so the entrypoint's existing MongoClient
    patch point remains compatible with tests and alternate runtimes.
    """
    mongo = client_factory(mongo_uri, serverSelectionTimeoutMS=5000)
    database = mongo["discordbot"]
    collections = {
        alias: database[collection]
        for alias, collection in COLLECTION_BINDINGS.items()
    }

    # Collapse legacy duplicate warning rows before enforcing one counter per
    # guild/member pair. This keeps the accumulated warning total intact.
    warns = database["warns"]
    duplicate_groups = warns.aggregate([
        {
            "$group": {
                "_id": {"guild_id": "$guild_id", "user_id": "$user_id"},
                "ids": {"$push": "$_id"},
                "total": {"$sum": {"$ifNull": ["$count", 0]}},
            }
        },
        {"$match": {"$expr": {"$gt": [{"$size": "$ids"}, 1]}}},
    ])
    for group in duplicate_groups:
        ids = group["ids"]
        warns.update_one({"_id": ids[0]}, {"$set": {"count": group["total"]}})
        warns.delete_many({"_id": {"$in": ids[1:]}})
    warns.create_index(
        [("guild_id", 1), ("user_id", 1)],
        unique=True,
        name="uniq_warning_counter_per_member",
    )

    # Merge legacy duplicate FAQ documents before enforcing one document per guild.
    faq = database["faq"]
    faq_groups = faq.aggregate([
        {"$match": {"guild_id": {"$type": "string"}}},
        {"$sort": {"_id": 1}},
        {"$group": {"_id": "$guild_id", "documents": {"$push": "$$ROOT"}}},
        {"$match": {"$expr": {"$gt": [{"$size": "$documents"}, 1]}}},
    ])
    for group in faq_groups:
        documents = group["documents"]
        primary = documents[0]
        merged_entries = []
        used_entry_ids = {}
        for document in documents:
            entries = document.get("entries")
            if not isinstance(entries, list):
                continue
            for raw_entry in entries:
                if not isinstance(raw_entry, dict):
                    merged_entries.append(raw_entry)
                    continue
                entry = dict(raw_entry)
                entry_id = entry.get("id")
                if not isinstance(entry_id, str) or not entry_id:
                    merged_entries.append(entry)
                    continue
                previous = used_entry_ids.get(entry_id)
                if previous is None:
                    used_entry_ids[entry_id] = entry
                    merged_entries.append(entry)
                    continue
                if previous == entry:
                    continue
                replacement_id = secrets.token_hex(2)
                while replacement_id in used_entry_ids:
                    replacement_id = secrets.token_hex(2)
                entry["id"] = replacement_id
                used_entry_ids[replacement_id] = entry
                merged_entries.append(entry)

        faq.update_one(
            {"_id": primary["_id"]},
            {"$set": {
                "enabled": any(document.get("enabled") is True for document in documents),
                "entries": merged_entries,
            }},
        )
        faq.delete_many({"_id": {"$in": [document["_id"] for document in documents[1:]]}})

    # Only string guild IDs are addressable by FAQ store helpers. A partial
    # index leaves malformed legacy rows untouched while protecting all live writes.
    faq.create_index(
        [("guild_id", 1)],
        unique=True,
        partialFilterExpression={"guild_id": {"$type": "string"}},
        name="uniq_faq_per_guild",
    )

    # Merge legacy duplicate guild configuration documents before enforcing uniqueness.
    config = database["config"]
    config_groups = config.aggregate([
        {"$match": {"guild_id": {"$type": "string"}}},
        {"$sort": {"_id": 1}},
        {"$group": {"_id": "$guild_id", "documents": {"$push": "$$ROOT"}}},
        {"$match": {"$expr": {"$gt": [{"$size": "$documents"}, 1]}}},
    ])
    for group in config_groups:
        documents = group["documents"]
        primary = documents[0]
        merged = {}
        for document in documents:
            for key, value in document.items():
                if key == "_id":
                    continue
                if key in ("command_roles", "command_templates") and isinstance(value, dict):
                    merged.setdefault(key, {}).update(value)
                else:
                    merged[key] = value
        config.update_one({"_id": primary["_id"]}, {"$set": merged})
        config.delete_many({"_id": {"$in": [document["_id"] for document in documents[1:]]}})

    # Config helpers address one document per string guild ID. Leave malformed
    # legacy rows untouched while MongoDB enforces uniqueness for live records.
    config.create_index(
        [("guild_id", 1)],
        unique=True,
        partialFilterExpression={"guild_id": {"$type": "string"}},
        name="uniq_config_per_guild",
    )

    # Merge legacy duplicate reaction-role mappings before enforcing uniqueness.
    reaction_roles = database["reaction_roles"]
    reaction_role_groups = reaction_roles.aggregate([
        {"$match": {
            "guild_id": {"$type": "string"},
            "message_id": {"$type": "string"},
            "emoji": {"$type": "string"},
        }},
        {"$sort": {"_id": 1}},
        {"$group": {
            "_id": {
                "guild_id": "$guild_id",
                "message_id": "$message_id",
                "emoji": "$emoji",
            },
            "documents": {"$push": "$ROOT"},
        }},
        {"$match": {"$expr": {"$gt": [{"$size": "$documents"}, 1]}}},
    ])
    for group in reaction_role_groups:
        documents = group["documents"]
        primary = documents[0]
        merged = {}
        for document in documents:
            for key in ("channel_id", "role_id", "creator_id"):
                if key in document:
                    merged[key] = document[key]
        reaction_roles.update_one({"_id": primary["_id"]}, {"$set": merged})
        reaction_roles.delete_many({
            "_id": {"$in": [document["_id"] for document in documents[1:]]}
        })

    # One mapping per guild/message/emoji; malformed legacy rows remain untouched.
    reaction_roles.create_index(
        [("guild_id", 1), ("message_id", 1), ("emoji", 1)],
        unique=True,
        partialFilterExpression={
            "$and": [
                {"guild_id": {"$type": "string"}},
                {"message_id": {"$type": "string"}},
                {"emoji": {"$type": "string"}},
            ]
        },
        name="uniq_reaction_role_mapping",
    )

    # Ensure the Google identity can belong to exactly one Discord account.
    # MongoDB enforces this across concurrent workers/processes, not in Python.
    database["account_links"].create_index(
        [("google_issuer", 1), ("google_subject", 1)],
        unique=True,
        name="uniq_google_identity",
    )

    # Publish a complete collection set through the stable runtime object.
    core.init_db(mongo, database)

    # Cogs access bot.db only when handling an event/command, after on_ready.
    bot.db = database

    return {"mongo": mongo, "db": database, **collections}
