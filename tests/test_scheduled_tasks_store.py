"""Regression tests for scheduled announcement and reminder persistence."""
import datetime
import os
import sys

import mongomock
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nexus_runtime import core
from stores import scheduled_tasks_store

UTC = datetime.timezone.utc


@pytest.fixture
def mongo_db():
    client = mongomock.MongoClient()
    database = client["discordbot"]
    core.init_db(client, database)
    yield database
    core.reset()


def test_announcement_is_marked_sent_only_once_after_delivery(mongo_db):
    task_id = scheduled_tasks_store.create_announcement(
        1, 2, "Release update", datetime.datetime.now(UTC), 3
    ).inserted_id

    # A failed/missing delivery does not call the completion operation.
    assert scheduled_tasks_store.get_due_announcements(datetime.datetime.now(UTC))
    assert mongo_db["scheduled_announcements"].find_one({"_id": task_id})["sent"] is False

    assert scheduled_tasks_store.mark_announcement_sent(task_id) is True
    assert scheduled_tasks_store.mark_announcement_sent(task_id) is False
    assert scheduled_tasks_store.get_due_announcements(datetime.datetime.now(UTC)) == []


def test_reminder_is_marked_sent_only_once_after_delivery(mongo_db):
    task_id = scheduled_tasks_store.create_reminder(
        4, 1, "Check the deployment", datetime.datetime.now(UTC), datetime.datetime.now(UTC)
    ).inserted_id

    assert scheduled_tasks_store.get_due_reminders(datetime.datetime.now(UTC))
    assert mongo_db["reminders"].find_one({"_id": task_id})["sent"] is False

    assert scheduled_tasks_store.mark_reminder_sent(task_id) is True
    assert scheduled_tasks_store.mark_reminder_sent(task_id) is False
    assert scheduled_tasks_store.get_due_reminders(datetime.datetime.now(UTC)) == []
