"""Guild-scoped persistence cleanup when Nexus leaves a server.

Global bot state, account links, kill-switch tokens, and global command
templates are intentionally retained.
"""
from nexus_runtime.core import col


# Every collection below stores guild-owned data under a string guild_id.
_GUILD_SCOPED_COLLECTIONS = (
    "config",
    "warns",
    "locked_channels",
    "sanctions",
    "reaction_roles",
    "notes",
    "audit",
    "ban_appeals",
    "server_backups",
    "invite_uses",
    "role_menus",
    "scheduled",
    "quarantine",
    "reminders",
    "faq",
    "verification_challenges",
    "sticky_messages",
)


def cleanup_guild_data(guild_id):
    """Remove all persisted data owned by a guild that Nexus has left."""
    guild_id = str(guild_id)
    for collection_name in _GUILD_SCOPED_COLLECTIONS:
        getattr(col, collection_name).delete_many({"guild_id": guild_id})

    # Case counters use the guild ID as their MongoDB _id rather than a
    # separate guild_id field.
    col.case_counters.delete_one({"_id": guild_id})
