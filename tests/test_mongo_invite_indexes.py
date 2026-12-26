"""Invite tracking indexes and latest-join attribution regressions."""

import datetime
from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_invite_tracking_query_indexes():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    indexes = client["discordbot"]["invite_uses"].index_information()
    assert indexes["idx_invite_use_member_latest"]["key"] == [
        ("guild_id", 1), ("invited_user_id", 1), ("timestamp", -1),
    ]
    assert indexes["idx_invite_use_guild_inviter"]["key"] == [
        ("guild_id", 1), ("inviter_id", 1),
    ]
    assert indexes["idx_invite_use_member_latest"].get("unique") is not True
    assert indexes["idx_invite_use_guild_inviter"].get("unique") is not True


def test_get_invite_for_member_returns_latest_join_attribution(monkeypatch):
    import core
    from stores import invite_tracking_store

    client = mongomock.MongoClient()
    collection = client["discordbot"]["invite_uses"]
    older = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    newer = datetime.datetime(2026, 2, 1, tzinfo=datetime.timezone.utc)
    collection.insert_many([
        {
            "guild_id": "10", "invited_user_id": "20", "inviter_id": "30",
            "invite_code": "old", "timestamp": older,
        },
        {
            "guild_id": "10", "invited_user_id": "20", "inviter_id": "40",
            "invite_code": "new", "timestamp": newer,
        },
    ])

    monkeypatch.setattr(core.col, "_bound", {**core.col._bound, "invite_uses": collection})
    try:
        record = invite_tracking_store.get_invite_for_member(10, 20)
        assert record["inviter_id"] == "40"
        assert record["invite_code"] == "new"
    finally:
        core.reset()
