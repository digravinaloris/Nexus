"""Security regression tests for persistent self-service role menus."""
import asyncio
from types import SimpleNamespace

import services.role_menus as role_menus


class FakeRole:
    def __init__(self, role_id, permissions=None, position=None):
        self.id = role_id
        self.position = position if position is not None else role_id
        self.permissions = permissions or SimpleNamespace()
        self.managed = False

    def __ge__(self, other):
        return self.position >= other.position

    def is_default(self):
        return False


class FakeGuild:
    def __init__(self, guild_id, roles):
        self.id = guild_id
        self.roles = {role.id: role for role in roles}
        self.me = SimpleNamespace(top_role=FakeRole(999, position=999))
        self.lookups = []

    def get_role(self, role_id):
        self.lookups.append(role_id)
        return self.roles.get(role_id)


class FakeMember:
    def __init__(self, guild, administrator=False):
        self.guild = guild
        self.guild_permissions = SimpleNamespace(administrator=administrator)
        self.added = []
        self.removed = []

    async def add_roles(self, *roles, reason=None):
        self.added.extend(roles)

    async def remove_roles(self, *roles, reason=None):
        self.removed.extend(roles)


class FakeResponse:
    def __init__(self):
        self.messages = []

    async def send_message(self, message, ephemeral=False):
        self.messages.append((message, ephemeral))


def make_interaction(guild, locked_guilds=None, administrator=False, lock_state_ready=True):
    return SimpleNamespace(
        guild=guild,
        message=SimpleNamespace(id=500),
        user=FakeMember(guild, administrator=administrator),
        client=SimpleNamespace(locked_guilds=set(locked_guilds or []), guild_lock_state_ready=lock_state_ready),
        response=FakeResponse(),
    )


def run_callback(monkeypatch, menu, values, guild=None, locked_guilds=None, administrator=False, lock_state_ready=True):
    guild = guild or FakeGuild(100, [FakeRole(10), FakeRole(20)])
    monkeypatch.setattr(role_menus, "get_role_menu", lambda _message_id: menu)
    interaction = make_interaction(guild, locked_guilds=locked_guilds, administrator=administrator, lock_state_ready=lock_state_ready)
    asyncio.run(role_menus.RoleMenuSelect.callback(
        SimpleNamespace(values=values), interaction
    ))
    return interaction


def test_role_menu_rejects_a_menu_from_another_guild(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "999", "items": [{"role_id": 10}]},
        ["10"],
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert interaction.response.messages[0][1] is True


def test_role_menu_rejects_non_numeric_selection_without_changes(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["not-a-role"],
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "invalid role" in interaction.response.messages[0][0].lower()


def test_role_menu_rejects_role_not_in_configured_menu(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["999"],
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert interaction.guild.lookups == []


def test_role_menu_adds_selected_and_removes_unselected_configured_roles(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}, {"role_id": 20}]},
        ["10"],
    )
    assert [role.id for role in interaction.user.added] == [10]
    assert [role.id for role in interaction.user.removed] == [20]
    assert interaction.response.messages == [("✅ Your roles have been updated.", True)]
    assert interaction.guild.lookups.count(10) == 1
    assert interaction.guild.lookups.count(20) == 1


def test_role_menu_ignores_deleted_roles_safely(monkeypatch):
    guild = FakeGuild(100, [FakeRole(10)])
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}, {"role_id": 20}]},
        ["10"],
        guild=guild,
    )
    assert [role.id for role in interaction.user.added] == [10]
    assert interaction.user.removed == []
    assert interaction.response.messages == [("✅ Your roles have been updated.", True)]


def test_role_menu_rejects_corrupt_stored_items(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": "bad"}]},
        ["10"],
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert interaction.response.messages[0][1] is True


def test_role_menu_blocks_member_role_changes_during_raid_lock(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["10"],
        locked_guilds={100},
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "unavailable" in interaction.response.messages[0][0].lower()


def test_role_menu_allows_administrators_during_raid_lock(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["10"],
        locked_guilds={100},
        administrator=True,
    )
    assert [role.id for role in interaction.user.added] == [10]
    assert interaction.response.messages == [("✅ Your roles have been updated.", True)]


def test_role_menu_rejects_privileged_role_even_if_stored_in_menu(monkeypatch):
    guild = FakeGuild(100, [FakeRole(10, permissions=SimpleNamespace(administrator=True))])
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["10"],
        guild=guild,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "invalid role" in interaction.response.messages[0][0].lower()


def test_role_menu_rejects_privileged_unselected_role_before_any_changes(monkeypatch):
    guild = FakeGuild(100, [
        FakeRole(10),
        FakeRole(20, permissions=SimpleNamespace(administrator=True)),
    ])
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}, {"role_id": 20}]},
        ["10"],
        guild=guild,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "no roles were changed" in interaction.response.messages[0][0].lower()


def test_role_menu_rejects_higher_unselected_role_before_any_changes(monkeypatch):
    guild = FakeGuild(100, [
        FakeRole(10),
        FakeRole(20, position=1000),
    ])
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}, {"role_id": 20}]},
        ["10"],
        guild=guild,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "no roles were changed" in interaction.response.messages[0][0].lower()


def test_role_menu_rejects_role_at_or_above_bot_hierarchy(monkeypatch):
    guild = FakeGuild(100, [FakeRole(1000, position=1000)])
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 1000}]},
        ["1000"],
        guild=guild,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "invalid role" in interaction.response.messages[0][0].lower()


def test_role_menu_fails_closed_when_guild_lock_snapshot_is_not_ready(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["10"],
        lock_state_ready=False,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "unavailable" in interaction.response.messages[0][0].lower()


def test_role_menu_does_not_allow_admin_bypass_before_lock_snapshot_is_ready(monkeypatch):
    interaction = run_callback(
        monkeypatch,
        {"guild_id": "100", "items": [{"role_id": 10}]},
        ["10"],
        administrator=True,
        lock_state_ready=False,
    )
    assert interaction.user.added == []
    assert interaction.user.removed == []
    assert "unavailable" in interaction.response.messages[0][0].lower()
