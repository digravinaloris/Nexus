"""FAQ persistence helpers shared by REST routes and bot FAQ commands."""
from pymongo.errors import DuplicateKeyError

from nexus_runtime.core import col


def get_faq(guild_id):
    """Fetch one guild's FAQ document without creating defaults."""
    return col.faq.find_one({"guild_id": str(guild_id)})


def add_faq_entry(guild_id, entry):
    """Atomically append a prepared FAQ entry, creating the guild document if needed."""
    query = {"guild_id": str(guild_id)}
    update = {
        "$setOnInsert": {"enabled": False},
        "$push": {"entries": entry},
    }
    try:
        col.faq.update_one(query, update, upsert=True)
    except DuplicateKeyError:
        # Another process created the guild document after this upsert began.
        col.faq.update_one(query, {"$push": {"entries": entry}}, upsert=False)


def remove_faq_entry(guild_id, entry_id):
    """Atomically remove an FAQ entry and report whether it existed."""
    result = col.faq.update_one(
        {"guild_id": str(guild_id), "entries.id": entry_id},
        {"$pull": {"entries": {"id": entry_id}}},
    )
    return result.modified_count == 1



def set_faq_enabled(guild_id, enabled):
    """Set FAQ auto-help enabled state, creating a minimal document if absent."""
    query = {"guild_id": str(guild_id)}
    update = {"$set": {"enabled": enabled}}
    try:
        col.faq.update_one(query, update, upsert=True)
    except DuplicateKeyError:
        col.faq.update_one(query, update, upsert=False)



def get_or_create_faq(guild_id):
    """Fetch or create a guild FAQ document with the established default fields."""
    doc = get_faq(guild_id)
    if doc is None:
        doc = {"guild_id": str(guild_id), "enabled": False, "entries": []}
        try:
            col.faq.insert_one(doc)
        except DuplicateKeyError:
            # A concurrent command/listener won the first-document race.
            doc = get_faq(guild_id)
            if doc is None:
                raise
    return doc



def save_faq_entries(guild_id, entries):
    """Persist the FAQ entries list, preserving other document fields."""
    query = {"guild_id": str(guild_id)}
    update = {"$set": {"entries": entries}}
    try:
        col.faq.update_one(query, update, upsert=True)
    except DuplicateKeyError:
        col.faq.update_one(query, update, upsert=False)
