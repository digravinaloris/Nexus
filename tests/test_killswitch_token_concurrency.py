"""Concurrency regression tests for one-time kill-switch token mutations."""

import datetime
import threading
from concurrent.futures import ThreadPoolExecutor

from stores import killswitch_store


def _insert_token(collection, token, *, attempts=0):
    collection.insert_one({
        "token": token,
        "used": False,
        "attempts": attempts,
        "expires_at": datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(minutes=5),
    })


def _race_two_calls(callback):
    barrier = threading.Barrier(2)

    def invoke(_index):
        barrier.wait(timeout=5)
        return callback()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(invoke, range(2)))


def test_concurrent_killswitch_token_consumption_has_one_winner(env):
    collection = env.col.killswitch_tokens
    _insert_token(collection, "concurrent-consume")

    results = _race_two_calls(
        lambda: killswitch_store.mark_killswitch_token_used("concurrent-consume")
    )

    assert sorted(results) == [False, True]
    token = collection.find_one({"token": "concurrent-consume"})
    assert token["used"] is True
    assert token["attempts"] == 0


def test_concurrent_killswitch_attempts_cannot_exceed_limit(env):
    collection = env.col.killswitch_tokens
    _insert_token(collection, "concurrent-attempts", attempts=4)

    results = _race_two_calls(
        lambda: killswitch_store.increment_killswitch_attempts("concurrent-attempts")
    )

    assert sorted(result for result in results if result is not None) == [5]
    assert results.count(None) == 1
    token = collection.find_one({"token": "concurrent-attempts"})
    assert token["attempts"] == 5
    assert token["used"] is False
