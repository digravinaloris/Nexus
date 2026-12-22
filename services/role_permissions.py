"""Role hierarchy checks for moderator-managed role grants."""

PRIVILEGED_ROLE_PERMISSIONS = (
    # Server administration, moderation, and permission-management surfaces.
    "administrator", "manage_guild", "view_audit_log", "manage_roles",
    "manage_channels", "manage_webhooks", "manage_messages", "manage_threads",
    "manage_nicknames", "ban_members", "kick_members", "moderate_members",
    "mention_everyone", "create_instant_invite",
    # Voice moderation and elevated voice privileges.
    "mute_members", "deafen_members", "move_members", "priority_speaker",
    # Server-wide events, expressions and other administrative surfaces.
    "manage_emojis_and_stickers", "manage_guild_expressions",
    "create_guild_expressions", "manage_events", "create_events",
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


SELF_SERVICE_BLOCKED_ROLE_PERMISSIONS = (
    # Server administration and moderation.
    "administrator", "manage_guild", "view_audit_log", "manage_roles",
    "manage_channels", "manage_webhooks", "manage_messages", "manage_threads",
    "manage_nicknames", "ban_members", "kick_members", "moderate_members",
    "mention_everyone", "create_instant_invite",
    # Voice moderation and elevated voice privileges.
    "mute_members", "deafen_members", "move_members", "priority_speaker",
    # Server-wide events, expressions and other administrative surfaces.
    "manage_emojis_and_stickers", "manage_guild_expressions",
    "create_guild_expressions", "manage_events", "create_events",
)


def is_safe_self_service_role(role, bot_member):
    """Allow only ordinary, unmanaged roles below the bot for public self-service menus."""
    if role is None or bot_member is None or getattr(role, "managed", False):
        return False
    is_default = getattr(role, "is_default", None)
    if callable(is_default) and is_default():
        return False
    bot_top_role = getattr(bot_member, "top_role", None)
    if bot_top_role is None or role >= bot_top_role:
        return False
    permissions = getattr(role, "permissions", None)
    return not any(
        getattr(permissions, permission, False)
        for permission in SELF_SERVICE_BLOCKED_ROLE_PERMISSIONS
    )



def can_use_self_service_role(actor, role, bot_member):
    """Require a currently authorized creator and a strictly safe public role."""
    if actor is None or role is None or bot_member is None:
        return False
    permissions = getattr(actor, "guild_permissions", None)
    if not (
        getattr(permissions, "administrator", False)
        or getattr(permissions, "manage_roles", False)
    ):
        return False
    return (
        is_safe_self_service_role(role, bot_member)
        and can_manage_role(actor, role, bot_member)
    )

def can_moderate_member(actor, target_member, bot_member, *, guild_owner_id=None):
    """Check invoker, target and bot hierarchy before a kick or ban."""
    if actor is None or target_member is None or bot_member is None:
        return False

    # The guild owner is never a valid moderation target.
    if guild_owner_id is not None and target_member.id == guild_owner_id:
        return False

    bot_top_role = getattr(bot_member, "top_role", None)
    target_top_role = getattr(target_member, "top_role", None)
    actor_top_role = getattr(actor, "top_role", None)
    if bot_top_role is None or target_top_role is None:
        return False
    if target_top_role >= bot_top_role:
        return False

    # The guild owner and Administrators may act across member hierarchy,
    # but neither may bypass the bot's own hierarchy or target the owner.
    actor_permissions = getattr(actor, "guild_permissions", None)
    is_administrator = bool(getattr(actor_permissions, "administrator", False))
    is_guild_owner = guild_owner_id is not None and actor.id == guild_owner_id
    if not (is_administrator or is_guild_owner):
        if actor_top_role is None or target_top_role >= actor_top_role:
            return False

    return True
