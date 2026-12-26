"""Concurrent creation tests for one active verification challenge per member."""

import datetime
import threading
from concurrent.futures import ThreadPoolExecutor

import security.verification as verification


def test_concurrent_challenge_creation_reuses_the_single_insert_winner(env, monkeypatch):
    now = datetime.datetime.now(datetime.timezone.utc)
    collection = env.col.verification_challenges
    barrier = threading.Barrier(2)

    class RacingCollection:
        def __getattr__(self, name):
            return getattr(collection, name)

        def find_one(self, query, *args, **kwargs):
            result = collection.find_one(query, *args, **kwargs)
            if set(query) == {"guild_id", "user_id", "used"}:
                barrier.wait(timeout=5)
            return result

        def delete_many(self, query, *args, **kwargs):
            result = collection.delete_many(query, *args, **kwargs)
            if set(query) == {"guild_id", "user_id", "used"}:
                barrier.wait(timeout=5)
            return result

        def insert_one(self, document, *args, **kwargs):
            return collection.insert_one(document, *args, **kwargs)

    monkeypatch.setattr(verification.col, "verification_challenges", RacingCollection())

    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens = list(pool.map(
            lambda _index: verification.create_challenge(111, 7, now=now),
            range(2),
        ))

    assert tokens[0] == tokens[1]
    active = collection.find({
        "guild_id": "111",
        "user_id": "7",
        "used": False,
    })
    assert len(list(active)) == 1
    assert collection.find_one({"token": tokens[0]})["active_key"] == "111:7"
