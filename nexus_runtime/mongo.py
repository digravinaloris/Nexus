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
        {"$match": {
            "guild_id": {"$type": "string"},
            "user_id": {"$type": "string"},
        }},
        {"$group": {
            "_id": {"guild_id": "$guild_id", "user_id": "$user_id"},
            "count": {"$sum": 1},
        }},
        {"$match": {"count": {"$gt": 1}}},
    ])
    for group in duplicate_groups:
        key = group["_id"]
        primary_id = None
        total = 0
        documents = warns.find({
            "guild_id": key["guild_id"],
            "user_id": key["user_id"],
        }).sort("_id", 1)
        for document in documents:
            if primary_id is None:
                primary_id = document["_id"]
            value = document.get("count", 0)
            if isinstance(value, (int, float)):
                total += value
        if primary_id is None:
            continue
        warns.update_one({"_id": primary_id}, {"$set": {"count": total}})
        warns.delete_many({
            "guild_id": key["guild_id"],
            "user_id": key["user_id"],
            "_id": {"$ne": primary_id},
        })
    warning_index_name = "uniq_warning_counter_per_member"
    warning_index_keys = [("guild_id", 1), ("user_id", 1)]
    warning_index_filter = {
        "guild_id": {"$type": "string"},
        "user_id": {"$type": "string"},
    }
    existing_warning_index = warns.index_information().get(warning_index_name)
    if existing_warning_index is None:
        warns.create_index(
            warning_index_keys,
            unique=True,
            partialFilterExpression=warning_index_filter,
            name=warning_index_name,
        )
    else:
        existing_keys = [
            tuple(key) for key in existing_warning_index.get("key", ())
        ]
        existing_filter = existing_warning_index.get("partialFilterExpression")
        # A legacy full unique index on the same keys is stricter than the
        # partial index we now request, so it safely enforces the same writes.
        # Reuse it rather than asking MongoDB to mutate an existing index in place.
        if (
            existing_keys != warning_index_keys
            or existing_warning_index.get("unique") is not True
            or existing_filter not in (None, warning_index_filter)
        ):
            raise RuntimeError(
                "MongoDB index uniq_warning_counter_per_member has an "
                "incompatible existing definition"
            )

    # Dashboard and warn-list queries filter active counters by guild and count.
    warns.create_index(
        [("guild_id", 1), ("count", 1)],
        name="idx_warns_guild_active_count",
    )

    # Merge legacy duplicate FAQ documents before enforcing one document per guild.
    faq = database["faq"]
    faq_groups = faq.aggregate([
        {"$match": {"guild_id": {"$type": "string"}}},
        {"$group": {"_id": "$guild_id", "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
    ])
    for group in faq_groups:
        guild_id = group["_id"]
        documents = faq.find({"guild_id": guild_id}).sort("_id", 1)
        primary_id = None
        enabled = False
        merged_entries = []
        used_entry_ids = {}
        for document in documents:
            if primary_id is None:
                primary_id = document["_id"]
            enabled = enabled or document.get("enabled") is True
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

        if primary_id is None:
            continue
        faq.update_one(
            {"_id": primary_id},
            {"$set": {"enabled": enabled, "entries": merged_entries}},
        )
        faq.delete_many({"guild_id": guild_id, "_id": {"$ne": primary_id}})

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
        {"$group": {"_id": "$guild_id", "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
    ])
    for group in config_groups:
        guild_id = group["_id"]
        documents = config.find({"guild_id": guild_id}).sort("_id", 1)
        primary_id = None
        merged = {}
        for document in documents:
            if primary_id is None:
                primary_id = document["_id"]
            for key, value in document.items():
                if key == "_id":
                    continue
                if key in ("command_roles", "command_templates") and isinstance(value, dict):
                    merged.setdefault(key, {}).update(value)
                else:
                    merged[key] = value
        if primary_id is None:
            continue
        config.update_one({"_id": primary_id}, {"$set": merged})
        config.delete_many({"guild_id": guild_id, "_id": {"$ne": primary_id}})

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
    duplicate_reaction_roles = reaction_roles.aggregate([
        {"$match": {
            "guild_id": {"$type": "string"},
            "message_id": {"$type": "string"},
            "emoji": {"$type": "string"},
        }},
        {"$group": {
            "_id": {
                "guild_id": "$guild_id",
                "message_id": "$message_id",
                "emoji": "$emoji",
            },
            "count": {"$sum": 1},
        }},
        {"$match": {"count": {"$gt": 1}}},
    ])
    for group in duplicate_reaction_roles:
        key = group["_id"]
        documents = reaction_roles.find({
            "guild_id": key["guild_id"],
            "message_id": key["message_id"],
            "emoji": key["emoji"],
        }).sort("_id", 1)
        primary_id = None
        merged = {}
        for document in documents:
            if primary_id is None:
                primary_id = document["_id"]
            for field in ("channel_id", "role_id", "creator_id"):
                if field in document:
                    merged[field] = document[field]
        if primary_id is not None:
            reaction_roles.update_one({"_id": primary_id}, {"$set": merged})
            reaction_roles.delete_many({
                "guild_id": key["guild_id"],
                "message_id": key["message_id"],
                "emoji": key["emoji"],
                "_id": {"$ne": primary_id},
            })

    # One mapping per guild/message/emoji; malformed legacy rows remain untouched.
    reaction_roles.create_index(
        [("guild_id", 1), ("message_id", 1), ("emoji", 1)],
        unique=True,
        partialFilterExpression={
            "guild_id": {"$type": "string"},
            "message_id": {"$type": "string"},
            "emoji": {"$type": "string"},
        },
        name="uniq_reaction_role_mapping",
    )

    # Collapse legacy duplicate sticky-message records before enforcing one
    # configuration per channel. Keep the oldest document ID, but take the
    # current content and repost metadata from the newest legacy record.
    sticky_messages = database["sticky_messages"]
    duplicate_sticky_messages = sticky_messages.aggregate([
        {"$match": {"channel_id": {"$type": "string"}}},
        {"$group": {"_id": "$channel_id", "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
    ])
    for group in duplicate_sticky_messages:
        channel_id = group["_id"]
        documents = sticky_messages.find({
            "channel_id": channel_id,
        }).sort("_id", 1)
        primary_id = None
        latest = None
        for document in documents:
            if primary_id is None:
                primary_id = document["_id"]
            latest = document
        if primary_id is None or latest is None:
            continue
        merged = {
            key: latest[key]
            for key in ("guild_id", "content", "last_message_id", "last_reposted_at")
            if key in latest
        }
        sticky_messages.update_one({"_id": primary_id}, {"$set": merged})
        sticky_messages.delete_many({
            "channel_id": channel_id,
            "_id": {"$ne": primary_id},
        })

    # Sticky-message helpers address records by channel ID. The partial index
    # protects valid writes while leaving malformed legacy rows untouched.
    sticky_messages.create_index(
        [("channel_id", 1)],
        unique=True,
        partialFilterExpression={"channel_id": {"$type": "string"}},
        name="uniq_sticky_message_per_channel",
    )

    # Speed up invite attribution lookup (including re-joins) and per-guild
    # inviter leaderboard aggregation without restricting repeat join records.
    invite_uses = database["invite_uses"]
    invite_uses.create_index(
        [("guild_id", 1), ("invited_user_id", 1), ("timestamp", -1)],
        name="idx_invite_use_member_latest",
    )
    invite_uses.create_index(
        [("guild_id", 1), ("inviter_id", 1)],
        name="idx_invite_use_guild_inviter",
    )

    # Support the collection access patterns used by staff notes, backups,
    # quarantine review, and pending scheduled delivery without constraining writes.
    database["notes"].create_index(
        [("guild_id", 1), ("user_id", 1), ("timestamp", -1)],
        name="idx_notes_member_latest",
    )
    database["server_backups"].create_index(
        [("guild_id", 1), ("created_at", -1)],
        name="idx_server_backups_guild_latest",
    )
    database["quarantine"].create_index(
        [("reviewed", 1), ("reminded", 1)],
        name="idx_quarantine_pending_review",
    )
    database["scheduled_announcements"].create_index(
        [("sent", 1), ("send_at", 1)],
        name="idx_scheduled_pending_delivery",
    )
    database["reminders"].create_index(
        [("sent", 1), ("due_at", 1)],
        name="idx_reminders_pending_delivery",
    )

    # The dashboard activity feed filters audit entries by guild and newest timestamp.
    database["audit_log"].create_index(
        [("guild_id", 1), ("timestamp", -1)],
        name="idx_audit_log_guild_recent",
    )

    # Guild departure cleanup deletes by guild_id; these collections have
    # other leading query indexes, so add a dedicated cleanup lookup index.
    for collection_name in (
        "role_menus",
        "scheduled_announcements",
        "quarantine",
        "reminders",
        "verification_challenges",
        "sticky_messages",
    ):
        database[collection_name].create_index(
            [("guild_id", 1)],
            name=f"idx_{collection_name}_guild_cleanup",
        )

    # Verification challenges are resolved by token, or by member while reusing
    # a recent link. Index the expiry cleanup range as well as both lookup paths.
    verification_challenges = database["verification_challenges"]
    verification_challenges.create_index(
        [("token", 1)],
        unique=True,
        partialFilterExpression={"token": {"$type": "string"}},
        name="uniq_verification_challenge_token",
    )
    verification_challenges.create_index(
        [("guild_id", 1), ("user_id", 1), ("used", 1), ("created_at", -1)],
        name="idx_verification_challenge_member_latest",
    )
    # New challenge writes carry active_key. The partial unique index deliberately
    # ignores legacy rows until their member requests a replacement, avoiding a
    # destructive startup migration while serializing concurrent active inserts.
    verification_challenges.create_index(
        [("active_key", 1)],
        unique=True,
        partialFilterExpression={
            "active_key": {"$type": "string"},
            "used": False,
        },
        name="uniq_active_verification_challenge_per_member",
    )
    verification_challenges.create_index(
        [("expires_at", 1)],
        name="idx_verification_challenge_expiry_cleanup",
    )

    # Support the moderation history, case browser, and active-tempban queries.
    sanctions = database["sanctions"]
    sanctions.create_index(
        [("guild_id", 1), ("timestamp", -1)],
        name="idx_sanctions_guild_recent",
    )
    sanctions.create_index(
        [("guild_id", 1), ("user_id", 1), ("timestamp", -1)],
        name="idx_sanctions_member_history",
    )
    sanctions.create_index(
        [("guild_id", 1), ("type", 1), ("timestamp", -1)],
        name="idx_sanctions_guild_type_recent",
    )
    sanctions.create_index(
        [("guild_id", 1), ("case_id", 1)],
        name="idx_sanctions_guild_case",
    )
    sanctions.create_index(
        [("type", 1), ("unban_at", 1)],
        name="idx_sanctions_active_tempbans",
    )

    # Appeals are resolved by token or reviewed by guild/status in submission order.
    ban_appeals = database["ban_appeals"]
    ban_appeals.create_index(
        [("token", 1)],
        name="idx_ban_appeals_token",
    )
    ban_appeals.create_index(
        [("guild_id", 1), ("status", 1), ("submitted_at", -1)],
        name="idx_ban_appeals_guild_status_submitted",
    )
    ban_appeals.create_index(
        [("guild_id", 1), ("case_id", 1)],
        name="idx_ban_appeals_guild_case",
    )

    # Kill-switch tokens are looked up and atomically updated by their random token.
    database["killswitch_tokens"].create_index(
        [("token", 1)],
        name="idx_killswitch_tokens_token",
    )

    # Channel lock reads and updates always include both identifiers.
    database["locked_channels"].create_index(
        [("guild_id", 1), ("channel_id", 1)],
        name="idx_locked_channels_guild_channel",
    )

    # Support role-menu message resolution and public template marketplace queries.
    database["role_menus"].create_index(
        [("message_id", 1)],
        name="idx_role_menus_message",
    )
    templates = database["templates"]
    templates.create_index(
        [("code", 1)],
        name="idx_templates_code",
    )
    templates.create_index(
        [("public", 1), ("created_at", -1)],
        name="idx_templates_public_latest",
    )


    # Publish a complete collection set through the stable runtime object.
    core.init_db(mongo, database)

    # Cogs access bot.db only when handling an event/command, after on_ready.
    bot.db = database

    return {"mongo": mongo, "db": database, **collections}
