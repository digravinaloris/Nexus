"""Contract tests for the standalone emergency fallback runtime."""

from fallback.main import create_bot, create_web_app


def test_fallback_health_endpoints_remain_json():
    client = create_web_app().test_client()
    for path in ("/", "/healthz"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.get_json() == {"service": "nexus-fallback", "status": "ok"}


def test_fallback_error_page_is_dark_minimal_and_has_no_gradient():
    client = create_web_app().test_client()
    response = client.get("/error")
    assert response.status_code == 503
    body = response.get_data(as_text=True)
    assert "Nexus fallback" in body
    assert "#05070b" in body
    assert "#60a5fa" in body
    assert "gradient" not in body.lower()


def test_fallback_404_uses_the_error_page():
    response = create_web_app().test_client().get("/does-not-exist")
    assert response.status_code == 404
    assert b"Service temporarily unavailable" in response.data


def test_fallback_bot_exposes_only_the_essential_moderation_commands():
    bot = create_bot()
    assert {name for name in ("addrole", "removerole", "kick", "ban") if bot.get_command(name)} == {
        "addrole", "removerole", "kick", "ban"
    }
    assert bot.intents.members
    assert bot.intents.message_content


class FakeRole:
    def __init__(self, position, *, managed=False, default=False):
        self.position = position
        self.managed = managed
        self._default = default

    def __ge__(self, other):
        return self.position >= other.position

    def is_default(self):
        return self._default


class FakeMember:
    def __init__(self, member_id, position):
        self.id = member_id
        self.top_role = FakeRole(position)


class FakeGuild:
    def __init__(self, owner_id, bot_position):
        self.owner_id = owner_id
        self.me = FakeMember(999, bot_position)


def test_fallback_role_changes_respect_invoker_and_target_hierarchy():
    from fallback.main import _can_manage_role

    moderator = FakeMember(1, 10)
    lower_member = FakeMember(2, 5)
    higher_member = FakeMember(3, 12)
    guild = FakeGuild(owner_id=99, bot_position=20)

    assert _can_manage_role(moderator, guild, lower_member, FakeRole(4))
    assert _can_manage_role(moderator, guild, moderator, FakeRole(4))
    assert not _can_manage_role(moderator, guild, lower_member, FakeRole(10))
    assert not _can_manage_role(moderator, guild, lower_member, FakeRole(12))
    assert not _can_manage_role(moderator, guild, higher_member, FakeRole(4))
    assert not _can_manage_role(moderator, guild, lower_member, FakeRole(4, managed=True))
    assert not _can_manage_role(moderator, guild, lower_member, FakeRole(4, default=True))


def test_fallback_guild_owner_can_manage_roles_below_bot_top():
    from fallback.main import _can_manage_role

    owner = FakeMember(99, 2)
    member = FakeMember(3, 15)
    guild = FakeGuild(owner_id=99, bot_position=20)
    assert _can_manage_role(owner, guild, member, FakeRole(18))
    assert not _can_manage_role(owner, guild, member, FakeRole(20))


def test_fallback_kick_and_ban_respect_invoker_and_bot_hierarchy():
    from fallback.main import _can_moderate_member

    moderator = FakeMember(1, 10)
    lower_member = FakeMember(2, 5)
    equal_member = FakeMember(3, 10)
    higher_member = FakeMember(4, 12)
    guild = FakeGuild(owner_id=99, bot_position=20)

    assert _can_moderate_member(moderator, guild, lower_member)
    assert not _can_moderate_member(moderator, guild, equal_member)
    assert not _can_moderate_member(moderator, guild, higher_member)
    assert not _can_moderate_member(moderator, guild, FakeMember(99, 1))
    guild.me.top_role = FakeRole(5)
    assert not _can_moderate_member(moderator, guild, lower_member)


def test_fallback_moderation_commands_use_shared_hierarchy_checks():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "fallback" / "main.py").read_text(encoding="utf-8")
    assert "if not _can_manage_role(ctx.author, ctx.guild, member, role):" in source
    assert "if not _can_moderate_member(ctx.author, ctx.guild, member):" in source
