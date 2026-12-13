"""Role hierarchy checks for moderator-managed role grants."""

PRIVILEGED_ROLE_PERMISSIONS = (
    "administrator",
    "manage_guild",
    "ban_members",
    "kick_members",
    "manage_roles",
)


def can_manage_role(actor, role, bot_member, *, allow_privileged=False, target_member=None):
    """Check bot and invoker hierarchy before a role is granted or managed."""
    if actor is None or role is None or bot_member is None:
        return False

    if getattr(role, "managed", False):
        return False
    is_default = getattr(role, "is_default", None)
    if callable(is_default) and is_default():
        return False

    bot_top_role = getattr(bot_member, "top_role", None)
    if bot_top_role is None or role >= bot_top_role:
        return False

    # Never allow role changes on the guild owner, including by administrators.
    if target_member is not None:
        target_guild = getattr(target_member, "guild", None)
        target_owner_id = getattr(target_guild, "owner_id", None)
        if target_owner_id is not None and target_member.id == target_owner_id:
            return False

    actor_permissions = getattr(actor, "guild_permissions", None)
    if getattr(actor_permissions, "administrator", False):
        return True

    actor_top_role = getattr(actor, "top_role", None)
    if actor_top_role is None or role >= actor_top_role:
        return False

    if target_member is not None:
        if target_member.id != actor.id and target_member.top_role >= actor_top_role:
            return False

    role_permissions = getattr(role, "permissions", None)
    if not allow_privileged and any(
        getattr(role_permissions, permission, False)
        for permission in PRIVILEGED_ROLE_PERMISSIONS
    ):
        return False

    return True
