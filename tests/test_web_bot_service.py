import pytest
"""Tests for the web-to-bot service boundary."""
import core
from web.in_process_bot_service import InProcessBotService


def test_bot_service_interface_module_has_no_runtime_imports():
    import web.bot_service as interface_module

    assert "core" not in vars(interface_module)
    assert "discord" not in vars(interface_module)


def test_in_process_adapter_implements_every_service_contract_method():
    from web.bot_service import BotService

    interface_methods = {
        name for name, value in vars(BotService).items()
        if callable(value) and not name.startswith("_")
    }
    adapter_methods = {
        name for name, value in vars(InProcessBotService).items()
        if callable(value)
    }

    assert interface_methods <= adapter_methods


class FakeRole:
    def __init__(self, role_id):
        self.id = role_id


class FakeGuild:
    def __init__(self, guild_id, role_ids=()):
        self.id = guild_id
        self.roles = [FakeRole(role_id) for role_id in role_ids]

    def get_role(self, role_id):
        return next((role for role in self.roles if role.id == role_id), None)


class FakeBot:
    def __init__(self, ready=True, guilds=None):
        self.ready = ready
        self.guilds = guilds or []

    def is_ready(self):
        return self.ready

    def get_guild(self, guild_id):
        return next((guild for guild in self.guilds if getattr(guild, "id", None) == guild_id), None)


class FakeMongoAdmin:
    def __init__(self, error=None):
        self.error = error

    def command(self, name):
        assert name == "ping"
        if self.error:
            raise self.error


class FakeMongo:
    def __init__(self, error=None):
        self.admin = FakeMongoAdmin(error)


def test_dashboard_set_moderation_lists_validates_and_updates_only_supplied_lists(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_set_moderation_lists(
        "123", ["badword", "spam"], ["example.com"]
    )
    InProcessBotService().dashboard_set_moderation_lists("123", None, [])

    assert calls == [
        ("123", {"banned_words": ["badword", "spam"], "banned_domains": ["example.com"]}),
        ("123", {"banned_domains": []}),
    ]


@pytest.mark.parametrize("words,domains", [
    (None, None), (["Spam"], None), ([""], None), (["x" * 101], None),
    (["spam", "spam"], None), (["spam", "bad"], None),
    (None, ["https://example.com"]), (None, ["x" * 254]),
    (None, ["example.com", "example.com"]),
])
def test_dashboard_set_moderation_lists_rejects_unbounded_or_unnormalized_values(monkeypatch, words, domains):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_moderation_lists("123", words, domains)

    assert calls == []




def test_dashboard_update_resource_settings_validates_guild_channels_and_roles(monkeypatch):
    import types
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123, [789, 790])
    guild.me = object()
    guild.text_channels = [types.SimpleNamespace(id=456)]
    guild.voice_channels = [types.SimpleNamespace(id=457)]
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "is_safe_self_service_role", lambda role, bot_member: role.id in {789, 790} and bot_member is guild.me)
    monkeypatch.setattr(service_module, "get_config", lambda _guild_id: {"verified_role_id": None, "unverified_role_id": None})
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    updates = {
        "welcome_channel_id": 456,
        "member_count_channel_id": 457,
        "verified_role_id": 789,
        "unverified_role_id": 790,
        "quarantine_role_id": None,
        "quarantine_channel_id": None,
    }
    InProcessBotService().dashboard_update_resource_settings("123", updates)

    assert calls == [("123", updates)]


@pytest.mark.parametrize("updates", [
    {}, {"api_key": 123}, {"welcome_channel_id": True},
    {"welcome_channel_id": 999}, {"member_count_channel_id": 456},
    {"verified_role_id": 123}, {"quarantine_role_id": "789"},
])
def test_dashboard_update_resource_settings_rejects_invalid_resources(monkeypatch, updates):
    import types
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123, [789, 790])
    guild.me = object()
    guild.text_channels = [types.SimpleNamespace(id=456)]
    guild.voice_channels = [types.SimpleNamespace(id=457)]
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "is_safe_self_service_role", lambda *_args: False)
    monkeypatch.setattr(service_module, "get_config", lambda _guild_id: {"verified_role_id": None, "unverified_role_id": None})
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_update_resource_settings("123", updates)

    assert calls == []


def test_dashboard_update_resource_settings_rejects_duplicate_verification_roles(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123, [789])
    guild.me = object()
    guild.text_channels = []
    guild.voice_channels = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "is_safe_self_service_role", lambda *_args: True)
    monkeypatch.setattr(service_module, "get_config", lambda _guild_id: {"verified_role_id": 789, "unverified_role_id": None})
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises(ValueError, match="different"):
        InProcessBotService().dashboard_update_resource_settings("123", {"unverified_role_id": 789})

    assert calls == []



def test_dashboard_update_numeric_settings_validates_allowlisted_values(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_update_numeric_settings(
        "123", {"automod_spam_count": 25, "automod_caps_ratio": 0.8, "warn_escalation_enabled": True}
    )

    assert calls == [("123", {
        "automod_spam_count": 25, "automod_caps_ratio": 0.8, "warn_escalation_enabled": True
    })]


@pytest.mark.parametrize("updates", [
    {}, {"api_key": "secret"}, {"automod_spam_count": True},
    {"automod_spam_count": 1001}, {"automod_caps_ratio": float("nan")},
    {"automod_caps_ratio": 0.05}, {"warn_escalation_enabled": 1},
    {"quarantine_hold_minutes": 1441},
])
def test_dashboard_update_numeric_settings_rejects_invalid_values(monkeypatch, updates):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_update_numeric_settings("123", updates)

    assert calls == []



def test_dashboard_set_language_requires_supported_language_and_live_guild(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_set_language("123", "fr")

    assert calls == [("123", {"language": "fr"})]


@pytest.mark.parametrize("language", ["de", "", None, True, "FR"])
def test_dashboard_set_language_rejects_unsupported_language(monkeypatch, language):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_language("123", language)

    assert calls == []


def test_dashboard_set_logs_channel_requires_live_guild_text_channel(monkeypatch):
    import types
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123)
    guild.text_channels = [types.SimpleNamespace(id=456, name="server-logs")]
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_set_logs_channel("123", 456)

    assert calls == [("123", {"logs_channel": "server-logs"})]


@pytest.mark.parametrize("channel_id", ["456", True, 0, 2**64, 999])
def test_dashboard_set_logs_channel_rejects_invalid_or_foreign_channel(monkeypatch, channel_id):
    import types
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123)
    guild.text_channels = [types.SimpleNamespace(id=456, name="server-logs")]
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_logs_channel("123", channel_id)

    assert calls == []


def test_dashboard_set_autorole_validates_safe_guild_role_and_clear(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123, [456])
    guild.me = object()
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "is_safe_self_service_role", lambda role, bot_member: role.id == 456 and bot_member is guild.me)
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    service = InProcessBotService()
    service.dashboard_set_autorole("123", 456)
    service.dashboard_set_autorole("123", None)

    assert calls == [
        ("123", {"autorole": 456}),
        ("123", {"autorole": None}),
    ]


@pytest.mark.parametrize("role_id", ["456", True, 0, 2**64, 999])
def test_dashboard_set_autorole_rejects_invalid_or_unsafe_roles(monkeypatch, role_id):
    import web.in_process_bot_service as service_module

    calls = []
    guild = FakeGuild(123, [456])
    guild.me = object()
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[guild]))
    monkeypatch.setattr(service_module, "is_safe_self_service_role", lambda *_args: False)
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_autorole("123", role_id)

    assert calls == []


def test_dashboard_set_feature_toggles_updates_only_known_boolean_fields(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_set_feature_toggles(
        "123", {"antinuke_enabled": True, "remindme_enabled": False}
    )

    assert calls == [("123", {"antinuke_enabled": True, "remindme_enabled": False})]


@pytest.mark.parametrize("updates", [
    {}, {"api_key": True}, {"antinuke_enabled": 1}, {"antinuke_enabled": "true"},
    {"antinuke_enabled": True, "unknown_toggle": False},
])
def test_dashboard_set_feature_toggles_rejects_unknown_or_non_boolean_updates(monkeypatch, updates):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123)]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_feature_toggles("123", updates)

    assert calls == []


def test_dashboard_set_automod_exempt_roles_replaces_only_real_guild_roles(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [123, 456, 789])]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    InProcessBotService().dashboard_set_automod_exempt_roles("123", [123, 456])

    assert calls == [("123", {"allowed_roles": [123, 456]})]


@pytest.mark.parametrize("role_ids", [
    ["456"], [True], [0], [2**64], [456, 456], [999], [456] * 501,
])
def test_dashboard_set_automod_exempt_roles_rejects_malformed_or_foreign_roles(monkeypatch, role_ids):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [123, 456])]))
    monkeypatch.setattr(service_module, "update_config_fields", lambda *args: calls.append(args))

    with pytest.raises((ValueError, RuntimeError)):
        InProcessBotService().dashboard_set_automod_exempt_roles("123", role_ids)

    assert calls == []


def test_dashboard_add_command_role_validates_owner_selected_role_and_command(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [456])]))
    monkeypatch.setattr(service_module, "add_command_role", lambda *args: calls.append(args))

    InProcessBotService().dashboard_add_command_role("123", "ban", 456)

    assert calls == [("123", "ban", 456)]


def test_dashboard_add_command_role_rejects_everyone_role(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [123])]))
    monkeypatch.setattr(service_module, "add_command_role", lambda *args: calls.append(args))

    with pytest.raises(ValueError, match="does not belong"):
        InProcessBotService().dashboard_add_command_role("123", "ban", 123)

    assert calls == []


def test_dashboard_add_command_role_rejects_role_outside_guild(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [789])]))
    monkeypatch.setattr(service_module, "add_command_role", lambda *args: calls.append(args))

    with pytest.raises(ValueError, match="does not belong"):
        InProcessBotService().dashboard_add_command_role("123", "ban", 456)

    assert calls == []


@pytest.mark.parametrize("command", ["", "ban.field", "$set", "x" * 65])
def test_dashboard_command_role_operations_reject_unsafe_command_keys(monkeypatch, command):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[FakeGuild(123, [456])]))
    monkeypatch.setattr(service_module, "add_command_role", lambda *args: calls.append(("add", *args)))
    monkeypatch.setattr(service_module, "remove_command_role", lambda *args: calls.append(("remove", *args)))

    with pytest.raises(ValueError):
        InProcessBotService().dashboard_add_command_role("123", command, 456)
    with pytest.raises(ValueError):
        InProcessBotService().dashboard_remove_command_role("123", command, 456)

    assert calls == []


def test_verify_challenge_form_snapshot_projects_only_public_form_fields(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_valid_challenge", lambda token: {
        "token": "private-bearer-token",
        "guild_id": "123456789012345678",
        "user_id": "private-user-id",
        "attempts": 1,
        "max_attempts": 3,
        "expires_at": "private-expiry",
        "used": False,
        "_id": "mongo-private-id",
    })
    result = InProcessBotService().verify_challenge_form_snapshot("safe-token")

    assert result == {"guild_id": "123456789012345678", "attempts_left": 2}
    assert not ({"token", "user_id", "expires_at", "used", "_id"} & set(result))


@pytest.mark.parametrize("challenge", [
    {"guild_id": "not-an-id", "attempts": 0, "max_attempts": 3},
    {"guild_id": "123", "attempts": True, "max_attempts": 3},
    {"guild_id": "123", "attempts": 0, "max_attempts": 11},
])
def test_verify_challenge_form_snapshot_rejects_malformed_records(monkeypatch, challenge):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_valid_challenge", lambda token: challenge)
    with pytest.raises(ValueError, match="Malformed verification challenge"):
        InProcessBotService().verify_challenge_form_snapshot("safe-token")


def test_verify_complete_consumes_token_and_uses_stored_identity_for_grant_and_audit(monkeypatch):
    import web.in_process_bot_service as service_module

    challenge = {"guild_id": "123", "user_id": "456"}
    calls = []
    monkeypatch.setattr(service_module, "get_valid_challenge", lambda token: challenge if token == "secret-token" else None)
    monkeypatch.setattr(service_module, "mark_used", lambda token: calls.append(("consume", token)) or True)
    service = InProcessBotService()
    service.api_grant_verified = lambda guild_id, user_id: (
        calls.append(("grant", guild_id, user_id)) or (True, None)
    )
    service.api_record_audit = lambda *args: calls.append(("audit", *args))

    result = service.verify_complete("secret-token")

    assert result == {"granted": True, "error": None}
    assert calls == [
        ("consume", "secret-token"),
        ("grant", "123", "456"),
        ("audit", "123", "456", "Member (web verification)", "Verified via Cloudflare Turnstile"),
    ]


def test_verify_complete_rejects_replayed_or_missing_challenge(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_valid_challenge", lambda _token: {"guild_id": "123", "user_id": "456"})
    monkeypatch.setattr(service_module, "mark_used", lambda token: calls.append(("consume", token)) or False)
    service = InProcessBotService()
    service.api_grant_verified = lambda *_args: pytest.fail("replayed challenge must not grant roles")
    service.api_record_audit = lambda *_args: pytest.fail("replayed challenge must not be audited")

    assert service.verify_complete("secret-token") is None
    assert calls == [("consume", "secret-token")]


def test_verify_complete_rejects_malformed_stored_identity(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_valid_challenge", lambda _token: {"guild_id": "123", "user_id": "not-a-snowflake"})
    monkeypatch.setattr(service_module, "mark_used", lambda token: calls.append(("consume", token)) or True)
    service = InProcessBotService()
    service.api_grant_verified = lambda *_args: pytest.fail("malformed challenge identity must not grant roles")
    service.api_record_audit = lambda *_args: pytest.fail("malformed challenge identity must not be audited")

    result = service.verify_complete("secret-token")
    assert result == {"granted": False, "error": "The verification link is invalid. Please request a new one."}
    assert calls == [("consume", "secret-token")]


def test_verify_complete_validates_token_before_store_access(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_valid_challenge", lambda _token: pytest.fail("invalid token must not query storage"))
    with pytest.raises(ValueError, match="Invalid verification completion token"):
        InProcessBotService().verify_complete("bad token")


def test_public_template_snapshot_exposes_only_marketplace_metadata(monkeypatch):
    import datetime
    from web import in_process_bot_service

    created_at = datetime.datetime(2026, 11, 28, tzinfo=datetime.timezone.utc)
    monkeypatch.setattr(in_process_bot_service, "list_public_templates", lambda limit: [
        {
            "code": "a1b2c3d4",
            "name": "Community setup",
            "public": True,
            "created_guild_id": "123",
            "created_guild_name": "Example server",
            "created_by": "456",
            "created_at": created_at,
            "snapshot": {
                "feature_toggles": ["tickets", "automod"],
                "command_roles_by_name": {"ban": ["Moderator"]},
                "private_config": {"api_key": "must-not-leak"},
            },
            "_id": "mongo-object-id",
        },
        {"public": False, "snapshot": {}},
    ])
    result = InProcessBotService().dashboard_public_templates_snapshot()

    assert result == [{
        "code": "a1b2c3d4",
        "name": "Community setup",
        "created_guild_name": "Example server",
        "created_at": created_at,
        "feature_toggle_count": 2,
        "command_role_count": 1,
    }]
    assert "snapshot" not in result[0]
    assert "created_by" not in result[0]
    assert "_id" not in result[0]


def test_health_snapshot_reports_connected_dependencies(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[1, 2]))
    monkeypatch.setattr(core, "mongo", FakeMongo())

    assert InProcessBotService().health_snapshot() == {
        "status": "alive",
        "discord_gateway": "connected",
        "mongodb": "connected",
        "guild_count": 2,
    }


def test_api_appeal_snapshot_projects_only_valid_token_free_fields(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: {
        "token": "private-appeal-token",
        "guild_id": "123",
        "case_id": 42,
        "sanction_type": "ban",
        "user_id": "456",
        "status": "submitted",
        "appeal_text": "private appeal text",
        "ban_reason": "private moderation reason",
        "created_at": "private timestamp",
        "_id": "mongo-object-id",
    })

    result = InProcessBotService().api_appeal_snapshot("private-appeal-token")

    assert result == {
        "guild_id": "123",
        "case_id": 42,
        "sanction_type": "ban",
        "user_id": "456",
        "status": "submitted",
    }
    assert "token" not in result
    assert "_id" not in result
    assert "appeal_text" not in result


@pytest.mark.parametrize("overrides", [
    {"guild_id": "0"},
    {"user_id": "not-an-id"},
    {"case_id": True},
    {"case_id": 0},
    {"sanction_type": ""},
    {"status": "unknown"},
])
def test_api_appeal_snapshot_rejects_malformed_records(monkeypatch, overrides):
    import web.in_process_bot_service as service_module

    appeal = {
        "guild_id": "123", "case_id": 42, "sanction_type": "ban",
        "user_id": "456", "status": "submitted",
    }
    appeal.update(overrides)
    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: appeal)
    assert InProcessBotService().api_appeal_snapshot("private-token") is None


def test_public_appeal_form_snapshot_projects_only_allowlisted_fields(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: {
        "guild_id": "123", "case_id": 42, "status": "pending",
        "ban_reason": "reason shown to appellant", "user_id": "456",
        "token": "secret-token", "appeal_text": "private submitted text", "_id": "mongo-id",
    })
    assert InProcessBotService().public_appeal_form_snapshot("token-ok") == {
        "guild_id": "123", "case_id": 42, "status": "pending",
        "ban_reason": "reason shown to appellant",
    }


@pytest.mark.parametrize("overrides", [
    {"guild_id": "not-decimal"}, {"guild_id": str(2**64)}, {"case_id": True},
    {"case_id": 0}, {"status": "unknown"}, {"ban_reason": "x" * 1001},
])
def test_public_appeal_form_snapshot_rejects_malformed_records(monkeypatch, overrides):
    import web.in_process_bot_service as service_module

    record = {"guild_id": "123", "case_id": 42, "status": "pending", "ban_reason": "ok"}
    record.update(overrides)
    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: record)
    with pytest.raises(ValueError, match="Malformed public appeal form record"):
        InProcessBotService().public_appeal_form_snapshot("token-ok")


@pytest.mark.parametrize("record", [["not", "an", "appeal"], "malformed-record", 42, True])
def test_public_appeal_form_snapshot_rejects_non_dict_records(monkeypatch, record):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: record)
    with pytest.raises(ValueError, match="Malformed public appeal form record"):
        InProcessBotService().public_appeal_form_snapshot("token-ok")


@pytest.mark.parametrize("token", ["", "contains space", "line\nbreak", "x" * 257, 99])
def test_public_appeal_form_snapshot_rejects_invalid_tokens(monkeypatch, token):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: None)
    with pytest.raises(ValueError):
        InProcessBotService().public_appeal_form_snapshot(token)



def test_health_snapshot_keeps_liveness_when_dependencies_are_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False, guilds=[1]))
    monkeypatch.setattr(core, "mongo", FakeMongo(error=RuntimeError("database down")))

    assert InProcessBotService().health_snapshot() == {
        "status": "alive",
        "discord_gateway": "disconnected",
        "mongodb": "unreachable",
        "guild_count": 0,
    }


def test_health_snapshot_handles_uninitialized_runtime(monkeypatch):
    monkeypatch.setattr(core, "bot", None)
    monkeypatch.setattr(core, "mongo", None)

    assert InProcessBotService().health_snapshot() == {
        "status": "alive",
        "discord_gateway": "disconnected",
        "mongodb": "unreachable",
        "guild_count": 0,
    }


def test_guild_presence_reports_ready_and_present_guild(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(guilds=[1, 2]))
    monkeypatch.setattr(core.bot, "get_guild", lambda guild_id: object() if guild_id == 123 else None, raising=False)

    assert InProcessBotService().guild_presence("123") == {
        "bot_ready": True,
        "guild_present": True,
    }
    assert InProcessBotService().guild_presence("456") == {
        "bot_ready": True,
        "guild_present": False,
    }


def test_guild_presence_fails_closed_when_bot_is_not_ready_or_uninitialized(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False, guilds=[1]))
    assert InProcessBotService().guild_presence("123") == {
        "bot_ready": False,
        "guild_present": False,
    }

    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().guild_presence("123") == {
        "bot_ready": False,
        "guild_present": False,
    }


def test_available_guild_ids_filters_candidates_to_connected_bot(monkeypatch):
    class Guild:
        def __init__(self, guild_id):
            self.id = guild_id

    class ReadyBot:
        def is_ready(self):
            return True

        guilds = [Guild(123), Guild(456)]

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().available_guild_ids(["456", "789", "123"]) == ["456", "123"]


def test_available_guild_ids_returns_empty_when_bot_is_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False, guilds=[1, 2]))
    assert InProcessBotService().available_guild_ids(["1", "2"]) == []

    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().available_guild_ids(["1", "2"]) == []


def test_is_guild_owner_checks_current_guild_owner(monkeypatch):
    class Guild:
        owner_id = 42

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.is_guild_owner("123", "42") is True
    assert service.is_guild_owner("123", "43") is False
    assert service.is_guild_owner("456", "42") is False


def test_is_guild_admin_requires_owner_or_administrator_member(monkeypatch):
    from types import SimpleNamespace
    class Guild:
        owner_id = 42
        def get_member(self, user_id):
            return {43: SimpleNamespace(guild_permissions=SimpleNamespace(administrator=True)), 44: SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False))}.get(user_id)
    class ReadyBot:
        def is_ready(self): return True
        def get_guild(self, guild_id): return Guild() if guild_id == 123 else None
    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.is_guild_admin("123", "42") is True
    assert service.is_guild_admin("123", "43") is True
    assert service.is_guild_admin("123", "44") is False
    assert service.is_guild_admin("123", "45") is False
    assert service.is_guild_admin("456", "43") is False


def test_is_guild_admin_fails_closed_when_bot_is_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False, guilds=[]))
    assert InProcessBotService().is_guild_admin("123", "42") is False
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().is_guild_admin("123", "42") is False


def test_is_guild_owner_fails_closed_when_bot_is_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False, guilds=[]))
    assert InProcessBotService().is_guild_owner("123", "42") is False
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().is_guild_owner("123", "42") is False



def test_public_status_snapshot_is_transport_neutral_and_handles_missing_runtime(monkeypatch):
    class StatusBot:
        def is_ready(self):
            return True

        guilds = [object(), object(), object()]
        start_time = __import__("time").time() - 3700
        latency = 0.125

    monkeypatch.setattr(core, "bot", StatusBot())
    snapshot = InProcessBotService().public_status_snapshot()
    assert snapshot["online"] is True
    assert snapshot["guild_count"] == 3
    assert snapshot["latency_ms"] == 125
    assert snapshot["uptime"].startswith("1h")

    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().public_status_snapshot() == {
        "online": False, "guild_count": 0, "latency_ms": "—", "uptime": "unknown"
    }


def test_public_status_snapshot_sanitizes_non_finite_latency(monkeypatch):
    class StatusBot:
        def is_ready(self):
            return True

        guilds = []
        start_time = 0
        latency = float("nan")

    monkeypatch.setattr(core, "bot", StatusBot())
    assert InProcessBotService().public_status_snapshot()["latency_ms"] == "—"


def test_guild_name_returns_name_for_ready_guild(monkeypatch):
    class Guild:
        name = "Test server"

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.guild_name("123") == "Test server"
    assert service.guild_name("456") == "the server"


def test_guild_name_falls_back_when_bot_is_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().guild_name("123") == "the server"
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().guild_name("123") == "the server"


def test_api_health_snapshot_for_master_key(monkeypatch):
    class HealthBot:
        def is_ready(self):
            return True

        guilds = [object(), object(), object()]
        locked_guilds = {123}

    monkeypatch.setattr(core, "bot", HealthBot())
    assert InProcessBotService().api_health_snapshot() == {
        "online": True, "locked": True, "guild_count": 3
    }


def test_api_health_snapshot_for_guild_key(monkeypatch):
    class HealthBot:
        def is_ready(self):
            return False

        guilds = [object(), object()]
        locked_guilds = {123}

    monkeypatch.setattr(core, "bot", HealthBot())
    assert InProcessBotService().api_health_snapshot("123") == {
        "online": False, "locked": True, "guild_count": 1
    }
    assert InProcessBotService().api_health_snapshot("456") == {
        "online": False, "locked": False, "guild_count": 1
    }


def test_api_health_snapshot_handles_uninitialized_bot(monkeypatch):
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_health_snapshot() == {
        "online": False, "locked": False, "guild_count": 0
    }
    assert InProcessBotService().api_health_snapshot("123") == {
        "online": False, "locked": False, "guild_count": 1
    }


def test_api_guild_list_snapshot_returns_serializable_guild_fields(monkeypatch):
    class Icon:
        url = "https://cdn.example/icon.png"

    class Guild:
        def __init__(self, gid, name, members, icon=None):
            self.id = gid
            self.name = name
            self.member_count = members
            self.icon = icon

    guild_a = Guild(123, "Alpha", 10, Icon())
    guild_b = Guild(456, "Beta", 20)

    class ReadyBot:
        def is_ready(self):
            return True

        guilds = [guild_a, guild_b]

        def get_guild(self, guild_id):
            return next((g for g in self.guilds if g.id == guild_id), None)

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.api_guild_list_snapshot() == [
        {"id": "123", "name": "Alpha", "member_count": 10, "icon_url": "https://cdn.example/icon.png"},
        {"id": "456", "name": "Beta", "member_count": 20, "icon_url": None},
    ]
    assert service.api_guild_list_snapshot("123") == [
        {"id": "123", "name": "Alpha", "member_count": 10, "icon_url": "https://cdn.example/icon.png"}
    ]
    assert service.api_guild_list_snapshot("999") == []


def test_api_guild_list_snapshot_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_guild_list_snapshot() is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_guild_list_snapshot("123") is None


def test_api_text_channels_snapshot(monkeypatch):
    class Channel:
        def __init__(self, cid, name):
            self.id, self.name = cid, name

    class Guild:
        text_channels = [Channel(5, "general"), Channel(6, "staff")]

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.api_text_channels_snapshot("123") == [
        {"id": "5", "name": "general"}, {"id": "6", "name": "staff"}
    ]
    assert service.api_text_channels_snapshot("456") == []


def test_api_roles_snapshot_excludes_default_role(monkeypatch):
    class Role:
        def __init__(self, rid, name, default):
            self.id, self.name, self.default = rid, name, default

        def is_default(self):
            return self.default

    class Guild:
        roles = [Role(123, "@everyone", True), Role(9, "Mods", False)]

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.api_roles_snapshot("123") == [{"id": "9", "name": "Mods"}]
    assert service.api_roles_snapshot("456") == []


def test_api_channel_and_role_snapshots_return_none_when_offline(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    service = InProcessBotService()
    assert service.api_text_channels_snapshot("123") is None
    assert service.api_roles_snapshot("123") is None
    monkeypatch.setattr(core, "bot", None)
    assert service.api_text_channels_snapshot("123") is None
    assert service.api_roles_snapshot("123") is None


def test_api_members_snapshot_filters_bots_and_serializes_fields(monkeypatch):
    class Avatar:
        url = "https://cdn.example/avatar.png"

    class Member:
        def __init__(self, uid, name, bot=False, muted=False):
            self.id = uid
            self.display_name = name
            self.bot = bot
            self.avatar = Avatar()
            self.muted = muted

        def __str__(self):
            return "user-" + self.display_name.lower()

        @property
        def display_avatar(self):
            return self.avatar

        def is_timed_out(self):
            return self.muted

    class Guild:
        members = [Member(10, "Alice", muted=True), Member(11, "Nexus", bot=True)]

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().api_members_snapshot("123") == [
        {"id": "10", "name": "Alice", "username": "user-alice",
         "avatar_url": "https://cdn.example/avatar.png", "is_muted": True}
    ]
    assert InProcessBotService().api_members_snapshot("456") == []


def test_api_members_snapshot_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_members_snapshot("123") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_members_snapshot("123") is None


def test_set_guild_locked_persists_dashboard_changes(monkeypatch):
    import web.in_process_bot_service as service_module

    class LockBot:
        def is_ready(self):
            return True

        locked_guilds = set()

    calls = []
    monkeypatch.setattr(service_module, "add_locked_guild_id", lambda guild_id: calls.append(("add", guild_id)))
    monkeypatch.setattr(service_module, "remove_locked_guild_id", lambda guild_id: calls.append(("remove", guild_id)))
    bot = LockBot()
    monkeypatch.setattr(core, "bot", bot)
    service = InProcessBotService()
    assert service.set_guild_locked("123", True) is True
    assert bot.locked_guilds == {123}
    assert service.set_guild_locked("123", False) is True
    assert bot.locked_guilds == set()
    assert service.set_guild_locked("456", False) is True
    assert calls == [("add", 123), ("remove", 123), ("remove", 456)]


def test_set_guild_locked_fails_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().set_guild_locked("123", True) is False
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().set_guild_locked("123", False) is False


def test_verification_challenge_operations_are_exposed_by_bot_service(monkeypatch):
    import web.in_process_bot_service as service_module

    challenge = {"token": "verify-token", "guild_id": "123", "user_id": "456"}
    calls = []
    monkeypatch.setattr(service_module, "get_valid_challenge", lambda token: challenge if token == "verify-token" else None)
    monkeypatch.setattr(service_module, "record_failed_attempt", lambda token: calls.append(("failed", token)) or 2)
    monkeypatch.setattr(service_module, "mark_used", lambda token: calls.append(("used", token)) or True)

    service = InProcessBotService()
    assert service.verify_get_valid_challenge("verify-token") == challenge
    assert service.verify_get_valid_challenge("invalid") is None
    assert service.verify_record_failed_attempt("verify-token") == 2
    assert service.verify_mark_used("verify-token") is True
    assert calls == [("failed", "verify-token"), ("used", "verify-token")]


def test_api_config_snapshot_and_updates_use_config_store(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_config", lambda guild_id: {"guild_id": guild_id, "api_key": "secret"})

    service = InProcessBotService()
    assert service.api_config_snapshot("123") == {"guild_id": "123", "api_key": "secret"}
    assert not hasattr(service, "api_update_config")


def test_api_guild_stats_snapshot_serializes_guild_metrics(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        def __init__(self, timed_out=False):
            self.timed_out = timed_out

        def is_timed_out(self):
            return self.timed_out

    class Guild:
        id = 123
        name = "Alpha"
        member_count = 25
        members = [Member(True), Member(False)]
        locked_channels = []
        channels = []

        async def bans(self):
            yield object()
            yield object()

        def get_channel(self, channel_id):
            return None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        locked_guilds = {123}

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(
        service_module,
        "get_dashboard_warning_counts",
        lambda guild_id, since: {"warned_count": 1, "warns_today": 2},
    )
    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "get_sanction_stats", lambda guild_id, days: [(str(i), i) for i in range(days)])
    snapshot = InProcessBotService().api_guild_stats_snapshot("123")
    assert snapshot == {
        "guild_id": "123", "name": "Alpha", "member_count": 25,
        "ban_count": 2, "muted_count": 1, "open_tickets_count": 0,
        "warned_count": 1, "warns_today": 2, "activity_7d": [0, 1, 2, 3, 4, 5, 6],
        "locked": True,
    }
    assert InProcessBotService().api_guild_stats_snapshot("456") == {}


def test_api_guild_stats_snapshot_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_guild_stats_snapshot("123") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_guild_stats_snapshot("123") is None


def test_api_unmute_member_uses_service_and_logs(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        def __init__(self):
            self.calls = []

        async def timeout(self, duration):
            self.calls.append(duration)

    member = Member()
    logged = []

    class Guild:
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    async def fake_log_unmute(g, m):
        logged.append((g, m))
    monkeypatch.setattr(service_module, "log_unmute", fake_log_unmute)
    assert InProcessBotService().api_unmute_member("123", "10") == (True, None)
    assert member.calls == [None]
    assert logged == [(guild, member)]


def test_api_unmute_member_reports_missing_member_or_guild(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Guild:
        def get_member(self, uid):
            return None

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_unmute_member("123", "10") == (False, "Member not found")
    assert InProcessBotService().api_unmute_member("456", "10") == (False, "Guild not found")


def test_api_unmute_member_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_unmute_member("123", "10") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_unmute_member("123", "10") is None


def test_api_broadcast_service_sends_embed_and_mention(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Channel:
        def __init__(self):
            self.sent = []

        async def send(self, content=None, embed=None):
            self.sent.append((content, embed))

    class Role:
        name = "Mods"
        mention = "<@&9>"

    channel = Channel()

    class Guild:
        roles = [Role()]

        def get_channel(self, cid):
            return channel if cid == 5 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_broadcast("123", "5", "Hello staff", "Mods") == (True, None)
    content, embed = channel.sent[0]
    assert content == "<@&9>"
    assert embed.description == "Hello staff"
    assert embed.footer.text == "📢 Sent from Nexus"


def test_api_broadcast_service_returns_not_found_for_missing_channel_or_guild(monkeypatch):
    class Guild:
        roles = []

        def get_channel(self, cid):
            return None

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()
    assert service.api_broadcast("123", "5", "hi") == (False, "Channel not found")
    assert service.api_broadcast("456", "5", "hi") == (False, "Guild not found")


def test_api_broadcast_service_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_broadcast("123", "5", "hi") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_broadcast("123", "5", "hi") is None


def test_api_mute_member_applies_timeout_and_logs(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 2

        def __init__(self):
            self.calls = []

        async def timeout(self, duration, reason=None):
            self.calls.append((duration, reason))

    member = Member()
    sanctions = []
    muted_logs = []

    class Guild:
        me = type("BotMember", (), {"top_role": 5})()

        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_sanction", lambda *args: sanctions.append(args))
    async def fake_log_mute(g, m, minutes, reason):
        muted_logs.append((g, m, minutes, reason))
    monkeypatch.setattr(service_module, "log_mute", fake_log_mute)

    import datetime
    assert InProcessBotService().api_mute_member("123", "10", 30, "test reason") == (True, None)
    assert member.calls == [(datetime.timedelta(minutes=30), "test reason")]
    assert sanctions == [("123", "10", "mute", "test reason (30 min)", "mobile_app")]
    assert muted_logs == [(guild, member, 30, "test reason")]


def test_api_mute_member_checks_member_and_role_hierarchy(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 9

        async def timeout(self, duration, reason=None):
            raise AssertionError("too-high member must not be timed out")

    member = Member()
    class Guild:
        me = type("BotMember", (), {"top_role": 5})()
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_mute_member("123", "99", 10, "x") == (False, "Member not found")
    assert InProcessBotService().api_mute_member("123", "10", 10, "x") == (False, "Role too high")


def test_api_mute_member_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_mute_member("123", "10", 10, "x") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_mute_member("123", "10", 10, "x") is None


def test_api_ban_member_applies_ban_and_logs(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 2

        def __init__(self):
            self.calls = []

        async def ban(self, reason=None):
            self.calls.append(reason)

    member = Member()
    sanctions = []
    ban_logs = []

    class Guild:
        me = type("BotMember", (), {"top_role": 5})()

        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_sanction", lambda *args: sanctions.append(args))
    async def fake_log_ban(g, m, reason):
        ban_logs.append((g, m, reason))
    monkeypatch.setattr(service_module, "log_ban", fake_log_ban)

    assert InProcessBotService().api_ban_member("123", "10", "bad behavior") == (True, None)
    assert member.calls == ["bad behavior"]
    assert sanctions == [("123", "10", "ban", "bad behavior", "mobile_app")]
    assert ban_logs == [(guild, member, "bad behavior")]


def test_api_ban_member_checks_member_and_role_hierarchy(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 10

        async def ban(self, reason=None):
            raise AssertionError("too-high member must not be banned")

    member = Member()
    class Guild:
        me = type("BotMember", (), {"top_role": 5})()
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_ban_member("123", "99", "x") == (False, "Member not found")
    assert InProcessBotService().api_ban_member("123", "10", "x") == (False, "Role too high")


def test_api_ban_member_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_ban_member("123", "10", "x") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_ban_member("123", "10", "x") is None


def test_api_kick_member_applies_kick_and_logs(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 2

        def __init__(self):
            self.calls = []

        async def kick(self, reason=None):
            self.calls.append(reason)

    member = Member()
    sanctions = []
    kick_logs = []

    class Guild:
        me = type("BotMember", (), {"top_role": 5})()

        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_sanction", lambda *args: sanctions.append(args))
    async def fake_log_kick(g, m, reason):
        kick_logs.append((g, m, reason))
    monkeypatch.setattr(service_module, "log_kick", fake_log_kick)

    assert InProcessBotService().api_kick_member("123", "10", "bad behavior") == (True, None)
    assert member.calls == ["bad behavior"]
    assert sanctions == [("123", "10", "kick", "bad behavior", "mobile_app")]
    assert kick_logs == [(guild, member, "bad behavior")]


def test_api_kick_member_checks_member_and_role_hierarchy(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 10

        async def kick(self, reason=None):
            raise AssertionError("too-high member must not be kicked")

    member = Member()
    class Guild:
        me = type("BotMember", (), {"top_role": 5})()
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_kick_member("123", "99", "x") == (False, "Member not found")
    assert InProcessBotService().api_kick_member("123", "10", "x") == (False, "Role too high")


def test_api_kick_member_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_kick_member("123", "10", "x") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_kick_member("123", "10", "x") is None


def test_api_warn_member_records_warning_and_attempts_discord_log(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        pass

    member = Member()
    records = []
    logs = []

    class Guild:
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "increment_warns", lambda gid, uid: (records.append((gid, uid, 4)) or 4))
    monkeypatch.setattr(service_module, "log_sanction", lambda *args: records.append(args))
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    async def fake_log_warn(g, m, reason, count):
        logs.append((g, m, reason, count))
    monkeypatch.setattr(service_module, "log_warn", fake_log_warn)

    assert InProcessBotService().api_warn_member("123", "10", "spam") == (True, 4)
    assert records == [("123", "10", 4), ("123", "10", "warn", "spam", "mobile_app")]
    assert logs == [(guild, member, "spam", 4)]


def test_api_warn_member_succeeds_when_sanction_history_fails(monkeypatch, capsys):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        pass

    member = Member()

    class Guild:
        def get_member(self, user_id):
            return member if user_id == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    warnings = []
    async def successful_discord_log(*_args):
        return None

    def fail_sanction_history(*_args):
        raise RuntimeError("private sanction database diagnostics")

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "increment_warns", lambda gid, uid: (warnings.append((gid, uid, 4)) or 4))
    monkeypatch.setattr(service_module, "log_sanction", fail_sanction_history)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_warn", successful_discord_log)

    assert InProcessBotService().api_warn_member("123", "10", "spam") == (True, 4)
    assert warnings == [("123", "10", 4)]
    output = capsys.readouterr().out
    assert "Failed to persist warn sanction" in output
    assert "RuntimeError" in output
    assert "private sanction database diagnostics" not in output


def test_api_warn_member_succeeds_and_sanitizes_discord_log_failure(monkeypatch, capsys):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        pass

    member = Member()

    class Guild:
        def get_member(self, user_id):
            return member if user_id == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    warnings = []

    async def fail_discord_log(*_args):
        raise RuntimeError("private Discord logging transport diagnostics")

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(
        service_module, "increment_warns",
        lambda gid, uid: (warnings.append((gid, uid, 4)) or 4),
    )
    monkeypatch.setattr(service_module, "log_sanction", lambda *_args: None)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_warn", fail_discord_log)

    assert InProcessBotService().api_warn_member("123", "10", "spam") == (True, 4)
    assert warnings == [("123", "10", 4)]
    output = capsys.readouterr().out
    assert "Failed to send warn log" in output
    assert "RuntimeError" in output
    assert "private Discord logging transport diagnostics" not in output


def test_api_warn_member_handles_missing_member_and_guild(monkeypatch):
    class Guild:
        def get_member(self, uid):
            return None

    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return Guild() if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().api_warn_member("123", "10", "x") == (False, "Member not found")
    assert InProcessBotService().api_warn_member("456", "10", "x") == (False, "Guild not found")


def test_api_warn_member_returns_none_when_bot_unavailable(monkeypatch):
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_warn_member("123", "10", "x") is None
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_warn_member("123", "10", "x") is None


def test_api_unwarn_member_decrements_and_best_effort_logs(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    warnings = {"count": 2}
    records = []
    logs = []

    class Member:
        pass

    member = Member()
    class Guild:
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    def fake_decrement_warns(gid, uid):
        warnings["count"] -= 1
        records.append((gid, uid, warnings["count"]))
        return warnings["count"] if warnings["count"] >= 0 else None
    monkeypatch.setattr(service_module, "decrement_warns", fake_decrement_warns)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    async def fake_log_unwarn(g, m, count):
        logs.append((g, m, count))
    monkeypatch.setattr(service_module, "log_unwarn", fake_log_unwarn)

    assert InProcessBotService().api_unwarn_member("123", "10") == (True, 1)
    assert warnings["count"] == 1
    assert records == [("123", "10", 1)]
    assert logs == [(guild, member, 1)]


def test_api_unwarn_member_succeeds_and_sanitizes_log_failure(monkeypatch, capsys):
    import web.in_process_bot_service as service_module

    warnings = {"count": 1}

    class Member:
        pass

    member = Member()

    class Guild:
        def get_member(self, uid):
            return member if uid == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    def decrement_warns(gid, uid):
        warnings["count"] -= 1
        return warnings["count"] if warnings["count"] >= 0 else None

    monkeypatch.setattr(service_module, "decrement_warns", decrement_warns)

    async def failing_log(g, m, count):
        raise RuntimeError("private Discord logging transport details")

    monkeypatch.setattr(service_module, "log_unwarn", failing_log)

    def fail_run_coroutine(coro):
        import asyncio
        try:
            return asyncio.run(coro)
        except Exception:
            raise

    monkeypatch.setattr(service_module, "run_coroutine", fail_run_coroutine)

    assert InProcessBotService().api_unwarn_member("123", "10") == (True, 0)
    assert warnings["count"] == 0
    output = capsys.readouterr().out
    assert "Failed to send unwarn log (RuntimeError)" in output
    assert "private Discord logging transport details" not in output


def test_api_unwarn_member_handles_zero_and_bot_offline(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "decrement_warns", lambda gid, uid: None)
    assert InProcessBotService().api_unwarn_member("123", "10") == (False, "No warnings to remove")
    records = []
    monkeypatch.setattr(service_module, "decrement_warns", lambda gid, uid: (records.append(0) or 0))
    monkeypatch.setattr(core, "bot", FakeBot(ready=False))
    assert InProcessBotService().api_unwarn_member("123", "10") == (True, 0)
    assert records == [0]
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_unwarn_member("123", "10") == (True, 0)



def test_api_accept_appeal_reverses_and_best_effort_dms(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    class Guild:
        name = "Test server"

    guild = Guild()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return guild if gid == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    calls = []
    async def fake_reverse(g, sanction_type, user_id, case_id):
        calls.append(("reverse", g, sanction_type, user_id, case_id))
        return "restored"
    async def fake_dm(user_id, guild_name, case_id, accepted, result):
        calls.append(("dm", user_id, guild_name, case_id, accepted, result))
    monkeypatch.setattr(service_module, "reverse_sanction", fake_reverse)
    monkeypatch.setattr(service_module, "_dm_user_appeal_result", fake_dm)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))

    assert InProcessBotService().api_accept_appeal("123", "10", "ban", 7) == (True, "restored")
    assert calls == [("reverse", guild, "ban", "10", 7)]


def test_api_accept_appeal_by_case_uses_only_claimed_host_record(monkeypatch):
    import web.in_process_bot_service as service_module

    calls = []
    appeal = {
        "guild_id": "123", "case_id": 7, "status": "processing",
        "user_id": "10", "sanction_type": "ban",
    }
    monkeypatch.setattr(service_module, "get_ban_appeal_by_case", lambda guild_id, case_id: appeal)
    monkeypatch.setattr(
        InProcessBotService, "api_accept_appeal",
        lambda self, guild_id, user_id, sanction_type, case_id: (
            calls.append((guild_id, user_id, sanction_type, case_id)) or (True, "restored")
        ),
    )
    result = InProcessBotService().api_accept_appeal_by_case("123", 7)
    assert result == {"success": True, "message": "restored"}
    assert calls == [("123", "10", "ban", 7)]


@pytest.mark.parametrize("changes", [
    {"status": "submitted"},
    {"guild_id": "456"},
    {"user_id": "not-a-snowflake"},
    {"sanction_type": "BAN"},
])
def test_api_accept_appeal_by_case_rejects_unclaimed_or_malformed_host_record(monkeypatch, changes):
    import web.in_process_bot_service as service_module

    appeal = {
        "guild_id": "123", "case_id": 7, "status": "processing",
        "user_id": "10", "sanction_type": "ban",
    }
    appeal.update(changes)
    monkeypatch.setattr(service_module, "get_ban_appeal_by_case", lambda *_args: appeal)
    monkeypatch.setattr(
        InProcessBotService, "api_accept_appeal",
        lambda *_args: pytest.fail("sanction reversal must not run for invalid appeal data"),
    )
    assert InProcessBotService().api_accept_appeal_by_case("123", 7) == {
        "success": False, "message": "Appeal is not claimed or its record is invalid"
    }


def test_api_accept_appeal_by_case_rejects_invalid_case_arguments(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(
        service_module, "get_ban_appeal_by_case",
        lambda *_args: pytest.fail("invalid case must be rejected before lookup"),
    )
    for guild_id, case_id in (("bad", 7), ("123", True), ("123", 0), ("18446744073709551616", 1)):
        with pytest.raises(ValueError):
            InProcessBotService().api_accept_appeal_by_case(guild_id, case_id)


def test_api_accept_appeal_handles_missing_runtime_and_guild(monkeypatch):
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_accept_appeal("123", "10", "ban", 7) == (False, "Bot not ready")
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return None
    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().api_accept_appeal("123", "10", "ban", 7) == (False, "Guild not found")


def test_api_accept_appeal_returns_failure_when_sanction_reversal_fails(monkeypatch):
    import web.in_process_bot_service as service_module
    class Guild:
        name = "Test"
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return Guild()
    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "reverse_sanction", lambda *args: (_ for _ in ()).throw(RuntimeError("failure")))
    assert InProcessBotService().api_accept_appeal("123", "10", "ban", 7) == (False, "Unable to resolve appeal")


def test_api_deny_appeal_best_effort_dm(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module
    class Guild:
        name = "Server"
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, gid):
            return Guild()
    monkeypatch.setattr(core, "bot", ReadyBot())
    calls = []
    async def fake_dm(*args):
        calls.append(args)
    monkeypatch.setattr(service_module, "_dm_user_appeal_result", fake_dm)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    assert InProcessBotService().api_notify_appeal_result("123", "10", "5", False) == (True, None)
    assert calls == [(10, "Server", "5", False, None)]



def test_api_guild_id_candidates_returns_string_ids_for_ready_bot(monkeypatch):
    class Guild:
        def __init__(self, guild_id):
            self.id = guild_id

    guilds = [Guild(123), Guild(456)]
    class ReadyBot:
        def is_ready(self):
            return True
        @property
        def guilds(self):
            return guilds
    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().api_guild_id_candidates() == ["123", "456"]


def test_api_guild_id_candidates_fails_closed_when_unavailable(monkeypatch):
    class OfflineBot:
        def is_ready(self):
            return False
    monkeypatch.setattr(core, "bot", OfflineBot())
    assert InProcessBotService().api_guild_id_candidates() == []
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_guild_id_candidates() == []

def test_set_guild_locked_updates_runtime_state(monkeypatch):
    import web.in_process_bot_service as service_module

    # This test isolates runtime behavior; persistence has dedicated tests below.
    monkeypatch.setattr(service_module, "add_locked_guild_id", lambda _guild_id: None)
    monkeypatch.setattr(service_module, "remove_locked_guild_id", lambda _guild_id: None)

    class LockingBot(FakeBot):
        def __init__(self, ready=True):
            super().__init__(ready=ready)
            self.locked_guilds = set()

    bot = LockingBot()
    monkeypatch.setattr(core, "bot", bot)
    service = InProcessBotService()

    assert service.set_guild_locked("123", True) is True
    assert bot.locked_guilds == {123}
    assert service.api_health_snapshot("123")["locked"] is True

    assert service.set_guild_locked("123", False) is True
    assert bot.locked_guilds == set()
    assert service.api_health_snapshot("123")["locked"] is False


def test_set_guild_locked_fails_closed_when_runtime_is_unavailable(monkeypatch):
    bot = FakeBot(ready=False)
    monkeypatch.setattr(core, "bot", bot)
    assert InProcessBotService().set_guild_locked("123", True) is False

    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().set_guild_locked("123", True) is False


def test_api_grant_verified_applies_verification_through_service(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module
    import verification

    guild = object()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    calls = []
    async def fake_grant(target_guild, user_id):
        calls.append((target_guild, user_id))
        return True, None

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(verification, "grant_verified", fake_grant)
    assert InProcessBotService().api_grant_verified("123", "456") == (True, None)
    assert calls == [(guild, "456")]


def test_api_grant_verified_refuses_to_grant_roles_during_raid_lock(monkeypatch):
    import web.in_process_bot_service as service_module
    import verification

    class Guild:
        id = 123

    class ReadyBot:
        locked_guilds = {123}

        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    def unexpected_grant(*args, **kwargs):
        raise AssertionError("verification roles must not be granted during a raid lock")

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(verification, "grant_verified", unexpected_grant)
    result = InProcessBotService().api_grant_verified("123", "456")
    assert result == (
        False,
        "Verification is temporarily paused while this server is protected against a raid.",
    )


def test_api_grant_verified_fails_closed_when_runtime_or_guild_is_missing(monkeypatch):
    service = InProcessBotService()
    monkeypatch.setattr(core, "bot", None)
    assert service.api_grant_verified("123", "456") == (False, "Bot not ready")

    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, guild_id):
            return None
    monkeypatch.setattr(core, "bot", ReadyBot())
    assert service.api_grant_verified("123", "456") == (False, "Guild not found")


def test_api_post_appeal_for_review_uses_bot_runtime(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    guild = object()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    calls = []
    async def fake_post(target_guild, appeal, appeal_text):
        calls.append((target_guild, appeal, appeal_text))

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "post_appeal_for_review", fake_post)
    appeal = {"case_id": 7}
    assert InProcessBotService().api_post_appeal_for_review("123", appeal, "details") == (True, None)
    assert calls == [(guild, appeal, "details")]


def test_api_post_appeal_for_review_fails_closed_without_runtime(monkeypatch):
    service = InProcessBotService()
    monkeypatch.setattr(core, "bot", None)
    assert service.api_post_appeal_for_review("123", {}, "details") == (False, "Bot not ready")


def test_killswitch_owner_notifications_are_delegated_to_runtime(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    calls = []
    async def fake_bruteforce(ip):
        calls.append(("bruteforce", ip))
    async def fake_killswitch(locked):
        calls.append(("killswitch", locked))

    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "notify_owner_bruteforce", fake_bruteforce)
    monkeypatch.setattr(service_module, "notify_owner_killswitch", fake_killswitch)
    service = InProcessBotService()
    service.notify_owner_bruteforce("203.0.113.5")
    service.notify_owner_killswitch(True)
    assert calls == [("bruteforce", "203.0.113.5"), ("killswitch", True)]


def test_api_log_dashboard_action_uses_guild_runtime(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    guild = object()
    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    calls = []
    async def fake_log(target_guild, actor_name, action, details):
        calls.append((target_guild, actor_name, action, details))

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_dashboard_action", fake_log)
    service = InProcessBotService()
    assert service.api_log_dashboard_action("123", "Admin", "Updated settings", "x") == (True, None)
    assert calls == [(guild, "Admin", "Updated settings", "x")]


def test_api_log_dashboard_action_fails_closed_when_runtime_missing(monkeypatch):
    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().api_log_dashboard_action("123", "Admin", "Action") == (False, "Bot not ready")


def test_dashboard_settings_snapshot_serializes_guild_data(monkeypatch):
    class Channel:
        def __init__(self, channel_id, name):
            self.id = channel_id
            self.name = name

    class Role(Channel):
        def __init__(self, role_id, name, default=False):
            super().__init__(role_id, name)
            self.default = default
            self.position = role_id
            self.managed = False

        def __ge__(self, other):
            return self.position >= other.position

        def is_default(self):
            return self.default

    class Guild:
        id = 123
        name = "Test server"
        owner_id = 456
        me = type("BotMember", (), {"top_role": Role(100, "Bot top")})()
        text_channels = [Channel(10, "general")]
        voice_channels = [Channel(11, "voice")]
        roles = [Role(1, "@everyone", True), Role(2, "Moderator")]

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().dashboard_settings_snapshot("123") == {
        "id": "123",
        "name": "Test server",
        "owner_id": "456",
        "text_channels": [{"id": "10", "name": "general"}],
        "voice_channels": [{"id": "11", "name": "voice"}],
        "roles": [{"id": "2", "name": "Moderator", "safe_for_assignment": True}],
    }


def test_dashboard_overview_snapshot_serializes_main_dashboard_data(monkeypatch):
    from types import SimpleNamespace
    from web.in_process_bot_service import InProcessBotService

    class Role:
        def __init__(self, role_id, name, default=False, administrator=False):
            self.id = role_id
            self.name = name
            self.permissions = SimpleNamespace(
                administrator=administrator, manage_guild=False, ban_members=False,
                kick_members=False, manage_roles=False,
            )
            self.default = default
            self.position = role_id
            self.managed = False

        def __ge__(self, other):
            return self.position >= other.position

        def is_default(self):
            return self.default

    class Channel:
        def __init__(self, channel_id, name):
            self.id = channel_id
            self.name = name

    class Guild:
        id = 123
        name = "Test server"
        owner_id = 456
        text_channels = [Channel(10, "logs")]
        roles = [
            Role(1, "@everyone", default=True),
            Role(2, "Admins", administrator=True),
            Role(3, "Members"),
        ]
        me = SimpleNamespace(top_role=Role(99, "Nexus"))

        def get_channel(self, channel_id):
            return None

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().dashboard_overview_snapshot("123") == {
        "id": "123",
        "name": "Test server",
        "owner_id": "456",
        "text_channels": [{"id": "10", "name": "logs"}],
        "roles": [{
            "id": "2", "name": "Admins",
            "permissions": {
                "administrator": True, "manage_guild": False, "ban_members": False,
                "kick_members": False, "manage_roles": False,
            },
            "safe_for_autorole": False,
        }, {
            "id": "3", "name": "Members",
            "permissions": {
                "administrator": False, "manage_guild": False, "ban_members": False,
                "kick_members": False, "manage_roles": False,
            },
            "safe_for_autorole": True,
        }],
        "role_names": {"1": "@everyone", "2": "Admins", "3": "Members"},
        "open_tickets": [],
    }


def test_dashboard_overview_snapshot_fails_closed_when_runtime_unavailable(monkeypatch):
    from web.in_process_bot_service import InProcessBotService

    monkeypatch.setattr(core, "bot", None)
    assert InProcessBotService().dashboard_overview_snapshot("123") is None


def test_api_handle_github_release_dispatches_and_deduplicates(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    from pymongo.errors import DuplicateKeyError

    deliveries = []

    class DeliveryCollection:
        def find_one(self, query):
            return next((item for item in deliveries if item["_id"] == query["_id"]), None)

        def insert_one(self, document):
            if any(item["_id"] == document["_id"] for item in deliveries):
                raise DuplicateKeyError("duplicate delivery")
            deliveries.append(dict(document))

        def delete_one(self, query):
            deliveries[:] = [
                item for item in deliveries
                if not (item["_id"] == query["_id"] and item["status"] == query["status"])
            ]

        def update_one(self, query, update):
            for item in deliveries:
                if item["_id"] == query["_id"] and item["status"] == query["status"]:
                    item.update(update["$set"])
                    return type("UpdateResult", (), {"matched_count": 1})()
            return type("UpdateResult", (), {"matched_count": 0})()

    class FakeDB:
        def __getitem__(self, name):
            assert name == "github_webhook_deliveries"
            return DeliveryCollection()

    calls = []

    class FakeCog:
        async def handle_webhook_release(self, release):
            calls.append(release["tag_name"])
            return True

    class ReadyBot:
        def is_ready(self):
            return True

        def get_cog(self, name):
            assert name == "GitHubUpdates"
            return FakeCog()

    monkeypatch.setattr(core, "db", FakeDB())
    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coroutine: asyncio.run(coroutine))
    service = InProcessBotService()
    release = {"tag_name": "v2.1.0"}

    assert service.api_handle_github_release("delivery-1", release) == "sent"
    assert service.api_handle_github_release("delivery-1", release) == "duplicate"
    assert calls == ["v2.1.0"]
    assert len(deliveries) == 1
    assert deliveries[0]["_id"] == "delivery-1"
    assert deliveries[0]["status"] == "sent"
    assert deliveries[0]["claimed_at"].tzinfo is not None


def test_api_handle_github_release_reports_zero_match_when_marking_sent(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    deliveries = []

    class DeliveryCollection:
        def insert_one(self, document):
            deliveries.append(dict(document))

        def update_one(self, query, update):
            # Simulate a claim that unexpectedly no longer matches.
            return type("UpdateResult", (), {"matched_count": 0})()

    class FakeDB:
        def __getitem__(self, name):
            assert name == "github_webhook_deliveries"
            return DeliveryCollection()

    calls = []

    class FakeCog:
        async def handle_webhook_release(self, release):
            calls.append(release["tag_name"])
            return True

    class ReadyBot:
        def is_ready(self):
            return True

        def get_cog(self, name):
            assert name == "GitHubUpdates"
            return FakeCog()

    monkeypatch.setattr(core, "db", FakeDB())
    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coroutine: asyncio.run(coroutine))

    result = InProcessBotService().api_handle_github_release(
        "delivery-zero-match", {"tag_name": "v2.3.0"}
    )

    assert result == "record_failed"
    assert calls == ["v2.3.0"]
    assert deliveries[0]["status"] == "processing"


def test_api_handle_github_release_never_steals_processing_claim(monkeypatch):
    from datetime import datetime, timezone
    import web.in_process_bot_service as service_module

    deliveries = [{"_id": "delivery-busy", "status": "processing", "claimed_at": datetime.now(timezone.utc)}]
    calls = []

    class DeliveryCollection:
        def find_one(self, query):
            return next((item for item in deliveries if item["_id"] == query["_id"]), None)

        def insert_one(self, document):
            from pymongo.errors import DuplicateKeyError
            if any(item["_id"] == document["_id"] for item in deliveries):
                raise DuplicateKeyError("duplicate delivery")
            deliveries.append(dict(document))

    class FakeDB:
        def __getitem__(self, name):
            assert name == "github_webhook_deliveries"
            return DeliveryCollection()

    class FakeCog:
        async def handle_webhook_release(self, release):
            calls.append(release)
            return True

    class ReadyBot:
        def is_ready(self):
            return True

        def get_cog(self, name):
            return FakeCog()

    monkeypatch.setattr(core, "db", FakeDB())
    monkeypatch.setattr(core, "bot", ReadyBot())
    service = InProcessBotService()

    assert service.api_handle_github_release("delivery-busy", {"tag_name": "v2.2.0"}) == "delivery_failed"
    assert calls == []
    assert deliveries[0]["status"] == "processing"


def test_api_handle_github_release_keeps_claim_after_ambiguous_handler_failure(monkeypatch):
    import asyncio
    import web.in_process_bot_service as service_module

    deliveries = []
    sends = []

    class DeliveryCollection:
        def insert_one(self, document):
            deliveries.append(dict(document))

    class FakeDB:
        def __getitem__(self, name):
            assert name == "github_webhook_deliveries"
            return DeliveryCollection()

    class FakeCog:
        async def handle_webhook_release(self, release):
            sends.append(release["tag_name"])
            # Simulate the message being sent before a later state write fails.
            raise RuntimeError("post-send persistence failed")

    class ReadyBot:
        def is_ready(self):
            return True

        def get_cog(self, name):
            assert name == "GitHubUpdates"
            return FakeCog()

    monkeypatch.setattr(core, "db", FakeDB())
    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coroutine: asyncio.run(coroutine))

    result = InProcessBotService().api_handle_github_release(
        "delivery-ambiguous", {"tag_name": "v2.4.0"}
    )

    assert result == "delivery_failed"
    assert sends == ["v2.4.0"]
    assert len(deliveries) == 1
    assert deliveries[0]["_id"] == "delivery-ambiguous"
    assert deliveries[0]["status"] == "processing"
    assert deliveries[0]["claimed_at"].tzinfo is not None

def test_api_handle_github_release_reports_runtime_and_handler_failures(monkeypatch):
    import web.in_process_bot_service as service_module

    service = InProcessBotService()
    monkeypatch.setattr(core, "db", None)
    monkeypatch.setattr(core, "bot", None)
    assert service.api_handle_github_release("delivery-1", {}) == "unavailable"

    class ReadyBot:
        def is_ready(self):
            return True

        def get_cog(self, name):
            return None

    class EmptyDB:
        def __getitem__(self, name):
            assert name == "github_webhook_deliveries"
            return type(
                "EmptyCollection",
                (),
                {
                    "insert_one": lambda self, document: None,
                    "delete_one": lambda self, query: None,
                    "update_one": lambda self, query, update: None,
                },
            )()

    monkeypatch.setattr(core, "db", EmptyDB())
    monkeypatch.setattr(core, "bot", ReadyBot())
    assert service.api_handle_github_release("delivery-1", {}) == "handler_unavailable"


def test_dashboard_roles_snapshot_includes_everyone_and_serializes_roles(monkeypatch):
    class Role:
        def __init__(self, role_id, name):
            self.id = role_id
            self.name = name

    class Guild:
        roles = [Role(1, "@everyone"), Role(2, "Moderator")]

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return Guild() if guild_id == 123 else None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert InProcessBotService().dashboard_roles_snapshot("123") == [
        {"id": "1", "name": "@everyone"},
        {"id": "2", "name": "Moderator"},
    ]


def test_dashboard_roles_snapshot_fails_closed_when_guild_unavailable(monkeypatch):
    service = InProcessBotService()
    monkeypatch.setattr(core, "bot", None)
    assert service.dashboard_roles_snapshot("123") is None


def test_dashboard_settings_snapshot_fails_closed_when_guild_unavailable(monkeypatch):
    service = InProcessBotService()
    monkeypatch.setattr(core, "bot", None)
    assert service.dashboard_settings_snapshot("123") is None

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return None

    monkeypatch.setattr(core, "bot", ReadyBot())
    assert service.dashboard_settings_snapshot("123") is None



def test_get_bot_service_uses_lazy_cached_adapter_factory(monkeypatch):
    import sys
    from types import SimpleNamespace
    import web.bot_service as service_module


    class FakeService:
        instances = 0


        def __init__(self):
            type(self).instances += 1


    monkeypatch.setattr(service_module, "_service_instance", None)
    monkeypatch.setitem(sys.modules, "web.in_process_bot_service", SimpleNamespace(InProcessBotService=FakeService))


    first = service_module.get_bot_service()
    second = service_module.get_bot_service()


    assert isinstance(first, FakeService)
    assert first is second
    assert FakeService.instances == 1



def test_in_process_adapter_implements_every_bot_service_contract_method():
    from web.bot_service import BotService
    from web.in_process_bot_service import InProcessBotService

    interface_methods = {
        name for name, member in BotService.__dict__.items()
        if callable(member) and not name.startswith("__")
    }
    adapter_methods = {
        name for name, member in InProcessBotService.__dict__.items()
        if callable(member) and not name.startswith("__")
    }

    assert interface_methods <= adapter_methods


def test_dashboard_presence_tracks_fresh_viewers_and_expires_them(monkeypatch):
    service = InProcessBotService()
    monkeypatch.setattr("web.in_process_bot_service.time.time", lambda: 100)

    service.dashboard_presence_ping("123", "42", "Alice")
    assert service.dashboard_presence_viewers("123") == ["Alice"]
    assert service.dashboard_presence_viewers("456") == []

    monkeypatch.setattr("web.in_process_bot_service.time.time", lambda: 126)
    assert service.dashboard_presence_viewers("123") == []


def test_api_rest_config_snapshot_uses_explicit_safe_allowlist(monkeypatch):
    import web.in_process_bot_service as service_module

    source = {
        "guild_id": "123",
        "logs_channel": "logs",
        "ticket_category_id": "456",
        "log_webhook_url": "https://hooks.example/secret",
        "api_key": "per-guild-secret",
        "_id": "mongo-id",
        "future_unreviewed_secret": "must-not-cross-boundary",
    }
    monkeypatch.setattr(service_module, "get_config", lambda guild_id: dict(source))
    snapshot = InProcessBotService().api_rest_config_snapshot("123")

    assert snapshot == {
        "guild_id": "123",
        "logs_channel": "logs",
        "ticket_category_id": "456",
    }
    assert not ({"log_webhook_url", "api_key", "_id", "future_unreviewed_secret"} & set(snapshot))


def test_dashboard_config_snapshot_is_allowlisted_and_validates_nested_values(monkeypatch):
    import web.in_process_bot_service as service_module

    source = {
        "guild_id": "123",
        "welcome_channel_id": "456",
        "warn_mute_threshold": 3,
        "banned_words": ["spam"],
        "command_roles": {"ban": [789]},
        "command_templates": {"safe": ["ban", "kick"]},
        "log_webhook_url": "https://hooks.example/secret",
        "api_key": "per-guild-secret",
        "_id": "mongo-id",
        "future_unreviewed_secret": "must-not-cross-boundary",
    }
    monkeypatch.setattr(service_module, "get_config", lambda guild_id: dict(source))
    snapshot = InProcessBotService().dashboard_config_snapshot("123")

    assert snapshot == {
        "guild_id": "123",
        "welcome_channel_id": "456",
        "warn_mute_threshold": 3,
        "banned_words": ["spam"],
        "command_roles": {"ban": [789]},
        "command_templates": {"safe": ["ban", "kick"]},
    }
    assert not ({"log_webhook_url", "api_key", "_id", "future_unreviewed_secret"} & set(snapshot))


def test_dashboard_config_snapshot_drops_invalid_nested_values(monkeypatch):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_config", lambda guild_id: {
        "guild_id": "123",
        "banned_words": ["valid", 123],
        "command_roles": {"ban": ["x" * 101]},
        "command_templates": {"template": "not-a-list"},
        "warn_mute_threshold": {"unexpected": "object"},
    })
    snapshot = InProcessBotService().dashboard_config_snapshot("123")
    assert snapshot == {"guild_id": "123"}


def test_appeal_dm_failure_does_not_log_raw_exception(monkeypatch, capsys):
    import web.in_process_bot_service as service_module

    sensitive_details = "https://discord.example/private?token=do-not-log"

    def fail_run_coroutine(_coro):
        raise RuntimeError(sensitive_details)

    monkeypatch.setattr(service_module, "run_coroutine", fail_run_coroutine)

    result = InProcessBotService().api_notify_appeal_result(
        "123", "456", "case-1", True, "private result"
    )

    output = capsys.readouterr().out
    assert result == (True, None)
    assert "[APPEAL] Failed to DM user (RuntimeError)" in output
    assert sensitive_details not in output



def test_dashboard_unlock_fails_closed_when_persistence_fails(monkeypatch):
    import web.in_process_bot_service as service_module

    class LockBot:
        def is_ready(self):
            return True

        locked_guilds = {123}

    monkeypatch.setattr(service_module, "remove_locked_guild_id", lambda _guild_id: (_ for _ in ()).throw(RuntimeError("database unavailable")))
    bot = LockBot()
    monkeypatch.setattr(core, "bot", bot)
    assert InProcessBotService().set_guild_locked("123", False) is False
    assert bot.locked_guilds == {123}


def test_dashboard_lock_remains_active_in_memory_when_persistence_fails(monkeypatch):
    import web.in_process_bot_service as service_module

    class LockBot:
        def is_ready(self):
            return True

        locked_guilds = set()

    monkeypatch.setattr(service_module, "add_locked_guild_id", lambda _guild_id: (_ for _ in ()).throw(RuntimeError("database unavailable")))
    bot = LockBot()
    monkeypatch.setattr(core, "bot", bot)
    assert InProcessBotService().set_guild_locked("123", True) is False
    assert bot.locked_guilds == {123}


def test_public_submit_appeal_uses_authoritative_record_and_notifies_only_winning_transition(monkeypatch):
    import asyncio
    import datetime
    import web.in_process_bot_service as service_module

    record = {
        "guild_id": "123", "case_id": 42, "user_id": "456",
        "user_name": "Appealing user", "ban_reason": "original reason",
        "sanction_type": "ban", "status": "pending", "token": "private-token",
    }
    notifications = []
    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: record)
    def atomic_submit(token, appeal_text, submitted_at):
        if record["status"] != "pending":
            return False
        record.update(status="submitted", appeal_text=appeal_text, submitted_at=submitted_at)
        return True
    monkeypatch.setattr(service_module, "submit_ban_appeal", atomic_submit)

    class ReadyBot:
        def is_ready(self):
            return True
        def get_guild(self, guild_id):
            assert guild_id == 123
            return object()

    async def notify(guild, appeal, appeal_text):
        notifications.append((guild, appeal["case_id"], appeal_text))

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "post_appeal_for_review", notify)
    monkeypatch.setattr(service_module, "run_coroutine", lambda coroutine: asyncio.run(coroutine))

    submitted_at = datetime.datetime.now(datetime.timezone.utc)
    service = InProcessBotService()
    first = service.public_submit_appeal("private-token", "  Please review  ", submitted_at)
    second = service.public_submit_appeal("private-token", "Please review again", submitted_at)

    assert first == {"submitted": True, "case_id": 42}
    assert second == {"submitted": False, "case_id": 42}
    assert len(notifications) == 1
    assert notifications[0][1:] == (42, "Please review")
    assert set(first) == {"submitted", "case_id"}


def test_public_submit_appeal_returns_none_for_unknown_token(monkeypatch):
    import datetime
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(service_module, "get_ban_appeal", lambda token: None)
    result = InProcessBotService().public_submit_appeal(
        "unknown-token", "Please review", datetime.datetime.now(datetime.timezone.utc)
    )
    assert result is None


@pytest.mark.parametrize("token,text", [
    ("", "Please review"), ("contains space", "Please review"),
    ("valid-token", ""), ("valid-token", "x" * 1001),
])
def test_public_submit_appeal_rejects_invalid_input_before_store(monkeypatch, token, text):
    import datetime
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_ban_appeal", lambda value: calls.append(value))
    with pytest.raises(ValueError):
        InProcessBotService().public_submit_appeal(
            token, text, datetime.datetime.now(datetime.timezone.utc)
        )
    assert calls == []



@pytest.mark.parametrize(
    "method_name,logger_name,args,expected_action",
    [
        ("api_unmute_member", "log_unmute", ("123", "10"), ("timeout", None)),
        ("api_mute_member", "log_mute", ("123", "10", 30, "test reason"), ("timeout", "reason")),
        ("api_ban_member", "log_ban", ("123", "10", "test reason"), ("ban", "test reason")),
        ("api_kick_member", "log_kick", ("123", "10", "test reason"), ("kick", "test reason")),
    ],
)
def test_api_moderation_action_succeeds_when_discord_log_fails(
    monkeypatch, capsys, method_name, logger_name, args, expected_action
):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 2

        def __init__(self):
            self.calls = []

        async def timeout(self, duration, reason=None):
            self.calls.append(("timeout", duration, reason))

        async def ban(self, reason=None):
            self.calls.append(("ban", reason))

        async def kick(self, reason=None):
            self.calls.append(("kick", reason))

    member = Member()
    sanctions = []

    class Guild:
        me = type("BotMember", (), {"top_role": 5})()

        def get_member(self, user_id):
            return member if user_id == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    async def fail_discord_log(*_args):
        raise RuntimeError("private Discord logging diagnostics")

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, logger_name, fail_discord_log)
    monkeypatch.setattr(service_module, "log_sanction", lambda *entry: sanctions.append(entry))

    result = getattr(InProcessBotService(), method_name)(*args)

    assert result == (True, None)
    if method_name == "api_unmute_member":
        assert member.calls == [("timeout", None, None)]
    elif method_name == "api_mute_member":
        assert member.calls[0][0] == "timeout"
        assert member.calls[0][1].total_seconds() == 1800
        assert member.calls[0][2] == "test reason"
    else:
        assert member.calls == [expected_action]
    if method_name == "api_unmute_member":
        assert sanctions == []
    else:
        assert len(sanctions) == 1

    output = capsys.readouterr().out
    assert "Failed to send" in output
    assert "private Discord logging diagnostics" not in output



@pytest.mark.parametrize(
    "method_name,logger_name,args,expected_action",
    [
        ("api_mute_member", "log_mute", ("123", "10", 30, "test reason"), ("timeout", 1800, "test reason")),
        ("api_ban_member", "log_ban", ("123", "10", "test reason"), ("ban", "test reason")),
        ("api_kick_member", "log_kick", ("123", "10", "test reason"), ("kick", "test reason")),
    ],
)
def test_api_moderation_action_succeeds_when_sanction_history_fails(
    monkeypatch, capsys, method_name, logger_name, args, expected_action
):
    import asyncio
    import web.in_process_bot_service as service_module

    class Member:
        top_role = 2

        def __init__(self):
            self.calls = []

        async def timeout(self, duration, reason=None):
            self.calls.append(("timeout", duration.total_seconds(), reason))

        async def ban(self, reason=None):
            self.calls.append(("ban", reason))

        async def kick(self, reason=None):
            self.calls.append(("kick", reason))

    member = Member()

    class Guild:
        me = type("BotMember", (), {"top_role": 5})()

        def get_member(self, user_id):
            return member if user_id == 10 else None

    guild = Guild()

    class ReadyBot:
        def is_ready(self):
            return True

        def get_guild(self, guild_id):
            return guild if guild_id == 123 else None

    async def successful_discord_log(*_args):
        return None

    def fail_sanction_history(*_args):
        raise RuntimeError("private sanction database diagnostics")

    monkeypatch.setattr(core, "bot", ReadyBot())
    monkeypatch.setattr(service_module, "run_coroutine", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(service_module, "log_sanction", fail_sanction_history)
    monkeypatch.setattr(service_module, logger_name, successful_discord_log)

    result = getattr(InProcessBotService(), method_name)(*args)

    assert result == (True, None)
    assert member.calls == [expected_action]
    output = capsys.readouterr().out
    assert "Failed to persist" in output
    assert "RuntimeError" in output
    assert "private sanction database diagnostics" not in output


def test_appeal_result_notification_uses_only_resolved_host_case(monkeypatch):
    import web.in_process_bot_service as service_module

    record = {
        "guild_id": "123", "case_id": 42, "user_id": "456", "status": "accepted",
    }
    lookups = []
    notifications = []
    monkeypatch.setattr(
        service_module, "get_ban_appeal_by_case",
        lambda guild_id, case_id: (lookups.append((guild_id, case_id)) or record),
    )
    service = InProcessBotService()
    monkeypatch.setattr(
        service, "api_notify_appeal_result",
        lambda *args: (notifications.append(args) or (True, None)),
    )

    assert service.api_notify_appeal_result_by_case("123", 42, True) is True
    assert lookups == [("123", 42)]
    assert notifications == [("123", "456", "42", True, None)]


@pytest.mark.parametrize("record,accepted", [
    ({"guild_id": "999", "case_id": 42, "user_id": "456", "status": "accepted"}, True),
    ({"guild_id": "123", "case_id": 42, "user_id": "456", "status": "submitted"}, True),
    ({"guild_id": "123", "case_id": 42, "user_id": "456", "status": "accepted"}, False),
    ({"guild_id": "123", "case_id": 42, "user_id": "not-a-user", "status": "accepted"}, True),
])
def test_appeal_result_notification_rejects_wrong_guild_status_or_recipient(
    monkeypatch, record, accepted
):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_ban_appeal_by_case", lambda *_args: record)
    service = InProcessBotService()
    monkeypatch.setattr(
        service, "api_notify_appeal_result",
        lambda *_args: (calls.append("notified") or (True, None)),
    )

    assert service.api_notify_appeal_result_by_case("123", 42, accepted) is False
    assert calls == []


@pytest.mark.parametrize("guild_id,case_id,accepted", [
    ("bad", 42, True), ("123", True, True), ("123", 0, False),
    ("123", 42, 1), ("0", 42, False),
])
def test_appeal_result_notification_rejects_malformed_arguments(
    monkeypatch, guild_id, case_id, accepted
):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(
        service_module, "get_ban_appeal_by_case",
        lambda *_args: pytest.fail("invalid arguments must not reach the store"),
    )
    with pytest.raises(ValueError):
        InProcessBotService().api_notify_appeal_result_by_case(guild_id, case_id, accepted)


def test_appeal_result_notification_uses_only_resolved_host_case(monkeypatch):
    import web.in_process_bot_service as service_module

    record = {
        "guild_id": "123", "case_id": 42, "user_id": "456", "status": "accepted",
    }
    lookups = []
    notifications = []
    monkeypatch.setattr(
        service_module, "get_ban_appeal_by_case",
        lambda guild_id, case_id: (lookups.append((guild_id, case_id)) or record),
    )
    service = InProcessBotService()
    monkeypatch.setattr(
        service, "api_notify_appeal_result",
        lambda *args: (notifications.append(args) or (True, None)),
    )

    assert service.api_notify_appeal_result_by_case("123", 42, True) is True
    assert lookups == [("123", 42)]
    assert notifications == [("123", "456", "42", True, None)]


@pytest.mark.parametrize("record,accepted", [
    ({"guild_id": "999", "case_id": 42, "user_id": "456", "status": "accepted"}, True),
    ({"guild_id": "123", "case_id": 42, "user_id": "456", "status": "submitted"}, True),
    ({"guild_id": "123", "case_id": 42, "user_id": "456", "status": "accepted"}, False),
    ({"guild_id": "123", "case_id": 42, "user_id": "not-a-user", "status": "accepted"}, True),
])
def test_appeal_result_notification_rejects_wrong_guild_status_or_recipient(
    monkeypatch, record, accepted
):
    import web.in_process_bot_service as service_module

    calls = []
    monkeypatch.setattr(service_module, "get_ban_appeal_by_case", lambda *_args: record)
    service = InProcessBotService()
    monkeypatch.setattr(
        service, "api_notify_appeal_result",
        lambda *_args: (calls.append("notified") or (True, None)),
    )

    assert service.api_notify_appeal_result_by_case("123", 42, accepted) is False
    assert calls == []


@pytest.mark.parametrize("guild_id,case_id,accepted", [
    ("bad", 42, True), ("123", True, True), ("123", 0, False),
    ("123", 42, 1), ("0", 42, False),
])
def test_appeal_result_notification_rejects_malformed_arguments(
    monkeypatch, guild_id, case_id, accepted
):
    import web.in_process_bot_service as service_module

    monkeypatch.setattr(
        service_module, "get_ban_appeal_by_case",
        lambda *_args: pytest.fail("invalid arguments must not reach the store"),
    )
    with pytest.raises(ValueError):
        InProcessBotService().api_notify_appeal_result_by_case(guild_id, case_id, accepted)
