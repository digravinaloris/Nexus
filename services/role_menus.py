"""Discord UI components for persistent self-service role menus."""
import discord

from services.guild_lock_state import guild_command_access_allowed
from stores.role_menu_store import get_role_menu
from services.role_permissions import is_safe_self_service_role


_INVALID_MENU = "This role menu is invalid or no longer available."
_INVALID_SELECTION = "Your selection contains an invalid role. No roles were changed."
_UPDATE_FAILED = "Couldn't update your roles. Check the server's role permissions and hierarchy."


def _role_ids_from_menu(menu):
    """Return configured positive role IDs, or None for malformed stored data."""
    if not isinstance(menu, dict):
        return None
    items = menu.get("items")
    if not isinstance(items, list) or not items or len(items) > 25:
        return None

    role_ids = set()
    for item in items:
        if not isinstance(item, dict):
            return None
        raw_id = item.get("role_id")
        if isinstance(raw_id, bool):
            return None
        if isinstance(raw_id, int):
            role_id = raw_id
        elif (
            isinstance(raw_id, str)
            and raw_id.isascii()
            and raw_id.isdecimal()
            and len(raw_id) <= 20
        ):
            role_id = int(raw_id)
        else:
            return None
        if not 1 <= role_id <= (2**64 - 1):
            return None
        role_ids.add(role_id)
    return role_ids or None


def _selected_role_ids(values):
    if not isinstance(values, (list, tuple)) or len(values) > 25:
        return None
    selected = set()
    for value in values:
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or len(value) > 20
        ):
            return None
        role_id = int(value)
        if not 1 <= role_id <= (2**64 - 1):
            return None
        selected.add(role_id)
    return selected


class RoleMenuSelect(discord.ui.Select):
    """Persistent menu whose allowed roles are loaded from its stored message."""

    def __init__(self, options=None):
        super().__init__(
            placeholder="Select your roles...",
            min_values=0,
            max_values=len(options) if options else 1,
            options=options or [discord.SelectOption(label="placeholder", value="0")],
            custom_id="nexus_role_menu_select",
        )

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None or interaction.message is None:
            await interaction.response.send_message(_INVALID_MENU, ephemeral=True)
            return

        bot = interaction.client
        if not guild_command_access_allowed(
            getattr(bot, "locked_guilds", set()),
            getattr(bot, "guild_lock_state_ready", False),
            guild.id,
            interaction.user,
        ):
            await interaction.response.send_message(
                "🔒 Role changes are temporarily unavailable while server protection is initializing or active.",
                ephemeral=True,
            )
            return

        menu = get_role_menu(interaction.message.id)
        if not isinstance(menu, dict) or menu.get("guild_id") != str(guild.id):
            await interaction.response.send_message(_INVALID_MENU, ephemeral=True)
            return

        configured_ids = _role_ids_from_menu(menu)
        selected_ids = _selected_role_ids(self.values)
        if (
            configured_ids is None
            or selected_ids is None
            or guild.id in configured_ids
            or not selected_ids.issubset(configured_ids)
        ):
            await interaction.response.send_message(_INVALID_SELECTION, ephemeral=True)
            return

        member = interaction.user
        if getattr(member, "guild", guild) is None or member.guild.id != guild.id:
            await interaction.response.send_message(_INVALID_MENU, ephemeral=True)
            return

        roles = {role_id: guild.get_role(role_id) for role_id in configured_ids}
        # Every configured role can be removed when it is not selected. Validate
        # the complete menu before either adding or removing anything, not only
        # the selected roles, so corrupt/stale stored menus fail closed.
        if any(roles[role_id] is None for role_id in selected_ids) or any(
            role is not None and not is_safe_self_service_role(role, guild.me)
            for role in roles.values()
        ):
            await interaction.response.send_message(_INVALID_SELECTION, ephemeral=True)
            return
        to_add = [roles[role_id] for role_id in selected_ids]
        to_remove = [
            roles[role_id]
            for role_id in configured_ids - selected_ids
            if roles.get(role_id) is not None
        ]

        try:
            if to_add:
                await member.add_roles(*to_add, reason="Role menu")
            if to_remove:
                await member.remove_roles(*to_remove, reason="Role menu")
        except discord.HTTPException:
            await interaction.response.send_message(_UPDATE_FAILED, ephemeral=True)
            return

        await interaction.response.send_message("✅ Your roles have been updated.", ephemeral=True)


class RoleMenuView(discord.ui.View):
    def __init__(self, options=None):
        super().__init__(timeout=None)
        self.add_item(RoleMenuSelect(options))
