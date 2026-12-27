"""Input validation tests for persisted per-guild locks."""

import pytest

from stores import config_store


@pytest.mark.parametrize("invalid_id", [True, False, 0, -1, 1.5, "1.5", "-1", "", None, "١٢٣", "１２３"])
@pytest.mark.parametrize("operation", ["add_locked_guild_id", "remove_locked_guild_id"])
def test_guild_lock_mutations_reject_non_integer_ids_without_writing(env, invalid_id, operation):
    callback = getattr(config_store, operation)

    with pytest.raises(ValueError, match="positive integer"):
        callback(invalid_id)

    assert env.col.bot_state.find_one({"_id": "guild_locks"}) is None


@pytest.mark.parametrize("guild_id", [123456789012345678, "123456789012345678"])
def test_guild_lock_mutations_accept_positive_integer_ids(env, guild_id):
    config_store.add_locked_guild_id(guild_id)

    assert config_store.get_locked_guild_ids() == {123456789012345678}

    config_store.remove_locked_guild_id(guild_id)
    assert config_store.get_locked_guild_ids() == set()
