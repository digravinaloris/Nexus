"""Concurrency regression tests for atomic global kill-switch toggles."""

import threading
from concurrent.futures import ThreadPoolExecutor

from stores.config_store import get_global_lock, toggle_global_lock


def _race_toggles(count):
    barrier = threading.Barrier(count)

    def invoke(_index):
        barrier.wait(timeout=5)
        return toggle_global_lock()

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(invoke, range(count)))


def test_concurrent_global_lock_toggles_apply_every_transition(env):
    # Starting unlocked, two independent valid submissions must toggle twice.
    env.col.bot_state.delete_one({"_id": "global"})

    results = _race_toggles(2)

    assert sorted(results) == [False, True]
    assert get_global_lock() is False


def test_concurrent_odd_number_of_global_lock_toggles_preserves_all_transitions(env):
    env.col.bot_state.delete_one({"_id": "global"})

    results = _race_toggles(5)

    assert sorted(results) == [False, False, True, True, True]
    assert get_global_lock() is True


def test_global_lock_toggle_initializes_missing_document_atomically(env):
    env.col.bot_state.delete_one({"_id": "global"})

    assert toggle_global_lock() is True
    assert get_global_lock() is True
    assert env.col.bot_state.count_documents({"_id": "global"}) == 1



def test_global_lock_read_rejects_non_boolean_persisted_state(env):
    env.col.bot_state.insert_one({"_id": "global", "locked": "false"})

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        get_global_lock()


def test_global_lock_toggle_refuses_to_unlock_corrupt_persisted_state(env):
    env.col.bot_state.insert_one({"_id": "global", "locked": "false"})

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        toggle_global_lock()

    assert env.col.bot_state.find_one({"_id": "global"})["locked"] == "false"
