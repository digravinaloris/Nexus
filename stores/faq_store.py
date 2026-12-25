"""FAQ persistence helpers shared by REST routes and bot FAQ commands."""
from nexus_runtime.core import col


def get_faq(guild_id):
    """Fetch one guild's FAQ document without creating defaults."""
    return col.faq.find_one({"guild_id": str(guild_id)})


def add_faq_entry(guild_id, entry):
    """Atomically append a prepared FAQ entry, creating the guild document if needed."""
    col.faq.update_one(
        {"guild_id": str(guild_id)},
        {
            "$setOnInsert": {"enabled": False},
            "$push": {"entries": entry},
        },
        upsert=True,
    )


def remove_faq_entry(guild_id, entry_id):
    """Atomically remove an FAQ entry and report whether it existed."""
    result = col.faq.update_one(
        {"guild_id": str(guild_id), "entries.id": entry_id},
        {"$pull": {"entries": {"id": entry_id}}},
    )
    return result.modified_count == 1



def set_faq_enabled(guild_id, enabled):
    """Set FAQ auto-help enabled state, creating a minimal document if absent."""
    col.faq.update_one({"guild_id": str(guild_id)}, {"$set": {"enabled": enabled}}, upsert=True)



def get_or_create_faq(guild_id):
    """Fetch or create a guild FAQ document with the established default fields."""
    doc = get_faq(guild_id)
    if doc is None:
        doc = {"guild_id": str(guild_id), "enabled": False, "entries": []}
        col.faq.insert_one(doc)
    return doc



def save_faq_entries(guild_id, entries):
    """Persist the FAQ entries list, preserving other document fields."""
    col.faq.update_one({"guild_id": str(guild_id)}, {"$set": {"entries": entries}}, upsert=True)
