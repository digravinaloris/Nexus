"""Fail-closed helpers for per-guild lock snapshot readiness."""


def is_guild_locked(locked_guilds, snapshot_ready, guild_id):
    """Treat every guild as locked until persisted lock state is available."""
    return not snapshot_ready or guild_id in locked_guilds


def guild_command_access_allowed(locked_guilds, snapshot_ready, guild_id, user):
    """Allow commands only after lock state loads; admins may bypass a guild lock."""
    if not snapshot_ready:
        return False
    if guild_id not in locked_guilds:
        return True
    permissions = getattr(user, "guild_permissions", None)
    return bool(getattr(permissions, "administrator", False))
