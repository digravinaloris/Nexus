"""Contract tests for the standalone emergency fallback runtime."""

from pathlib import Path
import re

from fallback.main import create_bot, create_web_app


def test_fallback_runtime_has_a_minimal_standalone_dependency_set():
    requirements = (Path(__file__).resolve().parents[1] / "fallback" / "requirements.txt").read_text(encoding="utf-8")
    dependencies = {
        re.split(r"[<>=!~]", line.strip(), maxsplit=1)[0].lower()
        for line in requirements.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert dependencies == {"discord.py", "flask", "waitress"}
    readme = (Path(__file__).resolve().parents[1] / "fallback" / "README.md").read_text(encoding="utf-8")
    assert "-r fallback/requirements.txt" in readme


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
    def __init__(self, position, *, managed=False, default=False, permissions=None):
        self.position = position
        self.managed = managed
        self._default = default
        self.permissions = permissions or type("Permissions", (), {})()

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

    dangerous = FakeRole(4, permissions=type("Permissions", (), {"administrator": True})())
    manage_roles = FakeRole(4, permissions=type("Permissions", (), {"manage_roles": True})())
    assert not _can_manage_role(moderator, guild, lower_member, dangerous)
    assert not _can_manage_role(moderator, guild, lower_member, manage_roles)
    assert _can_manage_role(moderator, guild, lower_member, dangerous, allow_privileged=True)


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
    source = (Path(__file__).resolve().parents[1] / "fallback" / "main.py").read_text(encoding="utf-8")
    assert "if not _can_manage_role(ctx.author, ctx.guild, member, role):" in source
    assert "if not _can_moderate_member(ctx.author, ctx.guild, member):" in source


def test_fallback_health_server_uses_bounded_waitress(monkeypatch):
    from fallback import main as fallback_main

    captured = {}

    class FakeThread:
        def __init__(self, target, daemon):
            captured["daemon"] = daemon
            self.target = target

        def start(self):
            self.target()

    class FakeBot:
        def run(self, token):
            captured["token"] = token

    def fake_serve(app, **kwargs):
        captured["app"] = app
        captured.update(kwargs)

    monkeypatch.setenv("DISCORD_TOKEN", "test-token")
    monkeypatch.setenv("PORT", "12345")
    monkeypatch.setattr(fallback_main, "Thread", FakeThread)
    monkeypatch.setattr(fallback_main, "serve", fake_serve)
    monkeypatch.setattr(fallback_main, "create_bot", lambda: FakeBot())

    fallback_main.main()

    assert captured["daemon"] is True
    assert captured["token"] == "test-token"
    assert captured["host"] == "0.0.0.0"
    assert captured["port"] == 12345
    assert captured["threads"] == 4
    assert captured["connection_limit"] == 32
    assert captured["channel_timeout"] == 10
    assert captured["cleanup_interval"] == 10


def test_fallback_autorole_rejects_privileged_managed_default_and_high_roles():
    from fallback.main import _is_safe_autorole

    bot = FakeMember(999, 20)
    assert _is_safe_autorole(FakeRole(4), bot)
    assert not _is_safe_autorole(FakeRole(4, permissions=type("Permissions", (), {"administrator": True})()), bot)
    assert not _is_safe_autorole(FakeRole(4, permissions=type("Permissions", (), {"manage_roles": True})()), bot)
    assert not _is_safe_autorole(FakeRole(4, permissions=type("Permissions", (), {"view_audit_log": True})()), bot)
    assert not _is_safe_autorole(FakeRole(4, permissions=type("Permissions", (), {"manage_guild_expressions": True})()), bot)
    assert not _is_safe_autorole(FakeRole(4, permissions=type("Permissions", (), {"manage_soundboard": True})()), bot)
    assert not _is_safe_autorole(FakeRole(4, managed=True), bot)
    assert not _is_safe_autorole(FakeRole(4, default=True), bot)
    assert not _is_safe_autorole(FakeRole(20), bot)
    assert not _is_safe_autorole(FakeRole(4), None)


def test_fallback_join_handler_uses_safe_autorole_gate():
    source = (Path(__file__).resolve().parents[1] / "fallback" / "main.py").read_text(encoding="utf-8")
    assert "if _is_safe_autorole(role, member.guild.me):" in source


def test_fallback_automod_exempt_moderators_are_not_added_to_spam_history():
    source = (Path(__file__).resolve().parents[1] / "fallback" / "main.py").read_text(encoding="utf-8")
    handler = source.split("    @bot.event\n    async def on_message(message):", 1)[1].split(
        "    @bot.command(name=\"addrole\")", 1
    )[0]
    exemption = handler.index("if message.author.guild_permissions.manage_messages:")
    history = handler.index("recent_messages.setdefault(key, deque())")
    assert exemption < history
    assert "await bot.process_commands(message)\n            return" in handler[:history]


def test_fallback_automod_allows_fast_distinct_messages():
    from collections import deque
    from fallback.main import _is_repeated_message

    history = deque()
    for index in range(12):
        assert not _is_repeated_message(history, f"message {index}", index * 0.25)
    assert len(history) == 12


def test_fallback_automod_detects_six_repeated_messages_within_window():
    from collections import deque
    from fallback.main import _is_repeated_message

    history = deque()
    for index in range(5):
        assert not _is_repeated_message(history, "same message", index)
    assert _is_repeated_message(history, "same message", 5)


def test_fallback_automod_normalizes_case_and_whitespace():
    from collections import deque
    from fallback.main import _is_repeated_message

    history = deque()
    variants = ["Hello   world", "hello world", " HELLO WORLD ", "Hello world", "hello   WORLD"]
    for index, content in enumerate(variants):
        assert not _is_repeated_message(history, content, index)
    assert _is_repeated_message(history, "hello world", 5)


def test_fallback_automod_expires_old_repetitions():
    from collections import deque
    from fallback.main import _is_repeated_message

    history = deque()
    for index in range(5):
        assert not _is_repeated_message(history, "same", index)
    assert not _is_repeated_message(history, "same", 20)
    assert len(history) == 1


def test_fallback_automod_caps_per_user_history_and_stores_fixed_size_fingerprints():
    from collections import deque
    from fallback.main import MAX_TRACKED_MESSAGES_PER_USER, _is_repeated_message

    history = deque()
    for index in range(MAX_TRACKED_MESSAGES_PER_USER + 250):
        assert not _is_repeated_message(history, f"unique message {index}", index / 100)
    assert len(history) == MAX_TRACKED_MESSAGES_PER_USER
    assert all(isinstance(fingerprint, bytes) and len(fingerprint) == 32 for _, fingerprint in history)
