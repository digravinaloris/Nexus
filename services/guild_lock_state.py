"""Fail-closed helpers for per-guild lock snapshot readiness."""


def is_guild_locked(locked_guilds, snapshot_ready, guild_id):
    """Treat every guild as locked until persisted lock state is available."""
    return not snapshot_ready or guild_id in locked_guilds
