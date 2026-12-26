"""Bounded-lifetime cleanup for the global Discord command cooldown cache."""


def prune_expired_command_cooldowns(
    cooldowns,
    now,
    cooldown_seconds,
    last_cleanup,
    cleanup_interval_seconds,
):
    """Remove expired entries at most once per cleanup interval.

    The caller owns the cache and stores the returned cleanup timestamp. Keeping
    the scan periodic avoids an O(n) pass on every Discord interaction.
    """
    if now - last_cleanup < cleanup_interval_seconds:
        return last_cleanup

    cutoff = now - cooldown_seconds
    expired_users = [
        user_id
        for user_id, invoked_at in cooldowns.items()
        if invoked_at <= cutoff
    ]
    for user_id in expired_users:
        del cooldowns[user_id]

    return now
