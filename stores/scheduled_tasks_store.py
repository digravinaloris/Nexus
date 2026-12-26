"""Persistence helpers for scheduled announcements and user reminders."""
from nexus_runtime.core import col


def create_announcement(guild_id, channel_id, content, send_at, author_id):
    return col.scheduled.insert_one({
        "guild_id": str(guild_id),
        "channel_id": str(channel_id),
        "content": content,
        "send_at": send_at,
        "author_id": str(author_id),
        "sent": False,
    })


def iter_due_announcements(now):
    """Return a Mongo cursor over due announcements without loading the queue."""
    return col.scheduled.find({
        "sent": False, "send_at": {"$lte": now},
    })


def get_due_announcements(now):
    """Return due announcements as a list for legacy callers."""
    return list(iter_due_announcements(now))


def mark_announcement_sent(announcement_id):
    """Mark a pending announcement sent once, after successful delivery."""
    result = col.scheduled.update_one(
        {"_id": announcement_id, "sent": False},
        {"$set": {"sent": True}},
    )
    return result.modified_count == 1


def create_reminder(user_id, guild_id, text, due_at, created_at):
    return col.reminders.insert_one({
        "user_id": str(user_id),
        "guild_id": str(guild_id) if guild_id is not None else None,
        "text": text,
        "due_at": due_at,
        "sent": False,
        "created_at": created_at,
    })


def iter_due_reminders(now):
    """Return a Mongo cursor over due reminders without loading the queue."""
    return col.reminders.find({
        "sent": False, "due_at": {"$lte": now},
    })


def get_due_reminders(now):
    """Return due reminders as a list for legacy callers."""
    return list(iter_due_reminders(now))


def mark_reminder_sent(reminder_id):
    """Mark a pending reminder sent once, after successful delivery."""
    result = col.reminders.update_one(
        {"_id": reminder_id, "sent": False},
        {"$set": {"sent": True}},
    )
    return result.modified_count == 1
