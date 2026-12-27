import datetime
import json
import time

import pytest
from threading import Lock

from flask import Flask
from pymongo.errors import DuplicateKeyError

from web.bot_service_signing import sign_internal_request
from web.internal_bot_service import (
    MongoNonceStore,
    create_internal_bot_service_blueprint,
    internal_bot_service_app_options,
)


SECRET = b"internal-bot-service-test-secret-32-bytes"
KEYRING = {"current": SECRET}
PATH = "/internal/v1/dispatch"
DELIVERY_ID_FOR_TEST = "123e4567-e89b-12d3-a456-426614174000"


class MemoryNonceStore:
    def __init__(self, fail=False):
        self.seen = set()
        self.lock = Lock()
        self.fail = fail

    def consume(self, key_id, nonce, expires_at):
        if self.fail:
            raise RuntimeError("store unavailable")
        with self.lock:
            key = (key_id, nonce)
            if key in self.seen:
                return False
            self.seen.add(key)
            return True


class FakeBotService:
    def __init__(self):
        self.calls = []
        self.authorization_calls = []

    def health_snapshot(self):
        self.calls.append("health_snapshot")
        return {"bot": "online", "guild_count": 4}

    def public_status_snapshot(self):
        self.calls.append("public_status_snapshot")
        return {"online": True, "guild_count": 4, "latency_ms": 23, "uptime": "1h"}

    def public_global_lock_state(self):
        self.calls.append("public_global_lock_state")
        return True

    def api_handle_github_release(self, delivery_id, release):
        self.calls.append(("api_handle_github_release", delivery_id, release))
        return "sent"

    def is_guild_owner(self, guild_id, user_id):
        self.authorization_calls.append(("is_guild_owner", guild_id, user_id))
        return guild_id == "123" and user_id == "42"

    def is_guild_admin(self, guild_id, user_id):
        self.authorization_calls.append(("is_guild_admin", guild_id, user_id))
        return guild_id == "123" and user_id in {"42", "43"}

    def api_rest_config_snapshot(self, guild_id):
        self.calls.append(("api_rest_config_snapshot", guild_id))
        return {"guild_id": guild_id, "logs_channel": "logs", "tickets_enabled": False}

    def dashboard_config_snapshot(self, guild_id):
        self.calls.append(("dashboard_config_snapshot", guild_id))
        return {"guild_id": guild_id, "welcome_channel_id": "456", "warn_mute_threshold": 3}

    def dashboard_add_command_role(self, guild_id, command, role_id):
        self.calls.append(("dashboard_add_command_role", guild_id, command, role_id))

    def dashboard_remove_command_role(self, guild_id, command, role_id):
        self.calls.append(("dashboard_remove_command_role", guild_id, command, role_id))

    def dashboard_set_automod_exempt_roles(self, guild_id, role_ids):
        self.calls.append(("dashboard_set_automod_exempt_roles", guild_id, role_ids))

    def dashboard_set_feature_toggles(self, guild_id, updates):
        self.calls.append(("dashboard_set_feature_toggles", guild_id, updates))

    def dashboard_apply_template_snapshot(self, guild_id, snapshot):
        self.calls.append(("dashboard_apply_template_snapshot", guild_id, snapshot))

    def dashboard_set_autorole(self, guild_id, role_id):
        self.calls.append(("dashboard_set_autorole", guild_id, role_id))

    def dashboard_set_language(self, guild_id, language):
        self.calls.append(("dashboard_set_language", guild_id, language))

    def dashboard_set_logs_channel(self, guild_id, channel_id):
        self.calls.append(("dashboard_set_logs_channel", guild_id, channel_id))

    def dashboard_set_language(self, guild_id, language):
        self.calls.append(("dashboard_set_language", guild_id, language))

    def dashboard_set_moderation_lists(self, guild_id, words, domains):
        self.calls.append(("dashboard_set_moderation_lists", guild_id, words, domains))

    def dashboard_update_numeric_settings(self, guild_id, updates):
        self.calls.append(("dashboard_update_numeric_settings", guild_id, updates))

    def dashboard_update_resource_settings(self, guild_id, updates):
        self.calls.append(("dashboard_update_resource_settings", guild_id, updates))

    def dashboard_presence_ping(self, guild_id, user_id, name):
        self.calls.append(("dashboard_presence_ping", guild_id, user_id, name))
        return None

    def dashboard_presence_viewers(self, guild_id):
        self.calls.append(("dashboard_presence_viewers", guild_id))
        return ["Loris", "Alex"]

    def dashboard_calendar_has_duplicate_event(self, guild_id, title, starts_at):
        self.calls.append(("dashboard_calendar_has_duplicate_event", guild_id, title, starts_at))
        return title == "Community event" and guild_id == "123"

    def dashboard_calendar_upcoming_events(self, guild_id, now, limit=50):
        self.calls.append(("dashboard_calendar_upcoming_events", guild_id, now, limit))
        return [{
            "_id": "0123456789abcdef01234567",
            "guild_id": guild_id,
            "title": "Community event",
            "description": "A safe event",
            "role_id": "456",
            "starts_at": datetime.datetime(2026, 12, 1, 18, 0, tzinfo=datetime.timezone.utc),
            "timezone": "Europe/Paris",
            "time_set": True,
            "created_by": "private-user-id",
        }]


    def guild_presence(self, guild_id):
        self.calls.append(("guild_presence", guild_id))
        return {"bot_ready": True, "guild_present": guild_id == "123"}

    def guild_name(self, guild_id):
        self.calls.append(("guild_name", guild_id))
        return "Test Server" if guild_id == "123" else "the server"

    def api_health_snapshot(self, guild_id=None):
        self.calls.append(("api_health_snapshot", guild_id))
        return {"online": True, "locked": False, "guild_count": 1 if guild_id else 4}

    def api_guild_list_snapshot(self, guild_id=None):
        self.calls.append(("api_guild_list_snapshot", guild_id))
        if guild_id:
            return [{
                "id": guild_id,
                "name": "Test Server",
                "member_count": 42,
                "icon_url": None,
            }]
        return [{
            "id": "123",
            "name": "Test Server",
            "member_count": 42,
            "icon_url": None,
        }]

    def api_guild_id_candidates(self):
        self.calls.append("api_guild_id_candidates")
        return ["123", "456"]

    def available_guild_ids(self, candidate_ids):
        self.calls.append(("available_guild_ids", candidate_ids))
        return [guild_id for guild_id in candidate_ids if guild_id == "123"]



def _request_body(payload=None, *, include_principal=True):
    if payload is None:
        payload = {"method": "health_snapshot", "args": [], "kwargs": {}}
    payload = dict(payload)
    if include_principal and "principal" not in payload:
        payload["principal"] = {"type": "discord_user", "user_id": "42"}
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _signed_headers(body, *, timestamp=None, nonce="n" * 24):
    issued_at = int(time.time()) if timestamp is None else timestamp
    headers = sign_internal_request(
        secret=SECRET,
        key_id="current",
        method="POST",
        path=PATH,
        body=body,
        timestamp=issued_at,
        nonce=nonce,
    )
    headers["Content-Type"] = "application/json"
    return headers


def _client(nonce_store=None):
    service = FakeBotService()
    app = Flask(__name__)
    app.register_blueprint(
        create_internal_bot_service_blueprint(
            service=service,
            keyring=KEYRING,
            nonce_store=nonce_store or MemoryNonceStore(),
        )
    )
    return app.test_client(), service


def test_signed_dispatch_returns_health_snapshot():
    client, service = _client()
    body = _request_body()
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "result": {"bot": "online", "guild_count": 4},
    }
    assert service.calls == ["health_snapshot"]


def test_signed_dispatch_allows_public_status_snapshot():
    client, service = _client()
    body = _request_body(
        {"method": "public_status_snapshot", "args": [], "kwargs": {}}
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "result": {
            "online": True,
            "guild_count": 4,
            "latency_ms": 23,
            "uptime": "1h",
        },
    }
    assert service.calls == ["public_status_snapshot"]


def test_signed_dispatch_checks_guild_owner_with_server_side_bot_service():
    client, service = _client()
    body = _request_body({
        "method": "is_guild_owner", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": True}
    assert service.authorization_calls == [("is_guild_owner", "123", "42")]


def test_signed_dispatch_returns_false_for_non_owner():
    client, service = _client()
    body = _request_body({
        "method": "is_guild_owner", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": False}
    assert service.authorization_calls == [("is_guild_owner", "123", "43")]


def test_signed_dispatch_rejects_missing_or_malformed_principal():
    client, service = _client()
    for index, principal in enumerate((None, {}, {"type": "discord_user", "user_id": "042"},
                                {"type": "discord_user", "user_id": "0"},
                                {"type": "discord_user", "user_id": 42},
                                {"type": "other", "user_id": "42"},
                                {"type": "discord_user", "user_id": "42", "extra": True})):
        # Keep the request envelope exact; malformed or absent identity is denied.
        body = _request_body({
            "method": "is_guild_owner", "args": ["123"], "kwargs": {},
            **({"principal": principal} if principal is not None else {}),
        }, include_principal=principal is not None)
        response = client.post(
            PATH, data=body, headers=_signed_headers(body, nonce=f"malformed-principal-{index:08d}")
        )
        assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("args", [[], [123], ["bad"], ["123", "forged-user-id"]])
def test_signed_dispatch_rejects_invalid_guild_owner_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "is_guild_owner", "args": args, "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_sets_logs_channel_only_for_signed_admin():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_logs_channel",
        "args": ["123", 456],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("dashboard_set_logs_channel", "123", 456)]


@pytest.mark.parametrize("args", [
    [], ["bad", 456], ["123", "456"], ["123", True], ["123", 0], ["123", 2**64],
])
def test_signed_dispatch_rejects_invalid_logs_channel_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_logs_channel",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_logs_channel_write_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_logs_channel",
        "args": ["123", 456],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_sets_moderation_lists_only_for_signed_admin():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_moderation_lists",
        "args": ["123", ["badword", "spam"], ["example.com"]],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "43")]
    assert service.calls == [
        ("dashboard_set_moderation_lists", "123", ["badword", "spam"], ["example.com"])
    ]


@pytest.mark.parametrize("args", [
    [], ["bad", ["spam"], None], ["123", None, None],
    ["123", "spam", None], ["123", ["spam", "spam"], None],
    ["123", ["x" * 101], None], ["123", None, ["x" * 254]],
])
def test_signed_dispatch_rejects_invalid_moderation_list_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_moderation_lists",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_moderation_list_write_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_moderation_lists",
        "args": ["123", ["spam"], None],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []



def test_signed_dispatch_updates_numeric_settings_only_for_signed_admin():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_numeric_settings",
        "args": ["123", {"automod_spam_count": 25, "warn_escalation_enabled": True}],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "43")]
    assert service.calls == [
        ("dashboard_update_numeric_settings", "123", {"automod_spam_count": 25, "warn_escalation_enabled": True})
    ]


@pytest.mark.parametrize("args", [
    [], ["bad", {"automod_spam_count": 10}], ["123", {}],
    ["123", {"api_key": "secret"}], ["123", {"automod_spam_count": True}],
    ["123", {"automod_spam_count": 1001}], ["123", {"automod_caps_ratio": float("nan")}],
    ["123", {"warn_escalation_enabled": 1}],
])
def test_signed_dispatch_rejects_invalid_numeric_dashboard_settings(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_numeric_settings", "args": args, "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []



def test_signed_dispatch_rejects_numeric_settings_for_non_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_numeric_settings",
        "args": ["123", {"automod_spam_count": 25}], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]
    assert service.calls == []



def test_signed_dispatch_rejects_numeric_settings_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_numeric_settings",
        "args": ["123", {"automod_spam_count": 25}], "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []




def test_signed_dispatch_updates_resource_settings_only_for_signed_admin():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_resource_settings",
        "args": ["123", {"welcome_channel_id": 456, "verified_role_id": 789}],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "43")]
    assert service.calls == [
        ("dashboard_update_resource_settings", "123", {"welcome_channel_id": 456, "verified_role_id": 789})
    ]


@pytest.mark.parametrize("args", [
    [], ["bad", {"welcome_channel_id": 456}], ["123", {}],
    ["123", {"api_key": 123}], ["123", {"welcome_channel_id": True}],
    ["123", {"welcome_channel_id": 2**64}],
])
def test_signed_dispatch_rejects_invalid_resource_settings_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_resource_settings", "args": args, "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []



def test_signed_dispatch_rejects_resource_settings_for_non_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_resource_settings",
        "args": ["123", {"welcome_channel_id": 456}], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]
    assert service.calls == []



def test_signed_dispatch_rejects_resource_settings_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_update_resource_settings",
        "args": ["123", {"welcome_channel_id": 456}], "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []





def test_retired_google_link_status_is_not_an_internal_operation():
    client, service = _client()
    body = _request_body({
        "method": "account_google_link_status",
        "args": ["42"],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []

def test_signed_dispatch_sets_language_only_for_signed_owner():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": ["123", "fr"],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_owner", "123", "42")]
    assert service.calls == [("dashboard_set_language", "123", "fr")]


@pytest.mark.parametrize("args", [
    [], ["bad", "fr"], ["123", "de"], ["123", ""], ["123", True], ["123", None],
])
def test_signed_dispatch_rejects_invalid_language_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_language_write_without_owner_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": ["123", "fr"],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_sets_language_only_for_signed_owner():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": ["123", "fr"],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_owner", "123", "42")]
    assert service.calls == [("dashboard_set_language", "123", "fr")]


def test_signed_dispatch_rejects_language_write_by_non_owner():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": ["123", "fr"],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_owner", "123", "43")]
    assert service.calls == []


@pytest.mark.parametrize("args", [
    [], ["bad", "fr"], ["123", "fr_FR"], ["123", "fr "], ["123", 123],
])
def test_signed_dispatch_rejects_invalid_language_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_language",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == []
    assert service.calls == []


def test_signed_dispatch_sets_or_clears_autorole_only_for_signed_admin():
    calls = []
    authorization_calls = []
    for role_id in (456, None):
        # Each signed request gets a fresh nonce store; reusing a nonce is
        # correctly rejected by the dispatch replay protection.
        client, service = _client()
        body = _request_body({
            "method": "dashboard_set_autorole",
            "args": ["123", role_id],
            "kwargs": {},
            "principal": {"type": "discord_user", "user_id": "42"},
        })
        response = client.post(PATH, data=body, headers=_signed_headers(body))
        assert response.status_code == 200
        assert response.get_json() == {"ok": True, "result": None}
        calls.extend(service.calls)
        authorization_calls.extend(service.authorization_calls)
    assert authorization_calls == [
        ("is_guild_admin", "123", "42"),
        ("is_guild_admin", "123", "42"),
    ]
    assert calls == [
        ("dashboard_set_autorole", "123", 456),
        ("dashboard_set_autorole", "123", None),
    ]


@pytest.mark.parametrize("args", [
    [], ["bad", None], ["123", "456"], ["123", True], ["123", 0], ["123", 2**64],
])
def test_signed_dispatch_rejects_invalid_autorole_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_autorole",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_autorole_write_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_autorole",
        "args": ["123", 456],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_applies_template_snapshot_only_for_signed_admin():
    client, service = _client()
    snapshot = {
        "feature_toggles": {"antinuke_enabled": True},
        "automod": {"automod_spam_count": 5},
        "warn_escalation_enabled": False,
        "command_roles_by_name": {"ban": ["Moderators"]},
    }
    body = _request_body({
        "method": "dashboard_apply_template_snapshot",
        "args": ["123", snapshot], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("dashboard_apply_template_snapshot", "123", snapshot)]


@pytest.mark.parametrize("snapshot", [
    {},
    {"feature_toggles": {}, "automod": {}, "warn_escalation_enabled": False, "command_roles_by_name": {}, "extra": True},
    {"feature_toggles": {"unknown_config_key": True}, "automod": {}, "warn_escalation_enabled": False, "command_roles_by_name": {}},
    {"feature_toggles": {"antinuke_enabled": 1}, "automod": {}, "warn_escalation_enabled": False, "command_roles_by_name": {}},
    {"feature_toggles": {}, "automod": {"automod_spam_count": True}, "warn_escalation_enabled": False, "command_roles_by_name": {}},
    {"feature_toggles": {}, "automod": {}, "warn_escalation_enabled": "false", "command_roles_by_name": {}},
])
def test_signed_dispatch_rejects_invalid_template_snapshots(snapshot):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_apply_template_snapshot",
        "args": ["123", snapshot], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_template_import_without_admin_principal():
    client, service = _client()
    snapshot = {"feature_toggles": {}, "automod": {}, "warn_escalation_enabled": False, "command_roles_by_name": {}}
    body = _request_body({
        "method": "dashboard_apply_template_snapshot",
        "args": ["123", snapshot], "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_sets_feature_toggles_only_for_signed_admin():
    client, service = _client()
    updates = {"antinuke_enabled": True, "remindme_enabled": False}
    body = _request_body({
        "method": "dashboard_set_feature_toggles",
        "args": ["123", updates],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("dashboard_set_feature_toggles", "123", updates)]


@pytest.mark.parametrize("args", [
    [], ["bad", {"antinuke_enabled": True}], ["123", {}], ["123", []],
    ["123", {"api_key": True}], ["123", {"antinuke_enabled": 1}],
    ["123", {"antinuke_enabled": True, "unknown": False}],
])
def test_signed_dispatch_rejects_invalid_feature_toggle_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_feature_toggles",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_feature_toggle_write_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_feature_toggles",
        "args": ["123", {"antinuke_enabled": True}],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_sets_automod_exempt_roles_only_for_signed_admin():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_automod_exempt_roles",
        "args": ["123", [123, 456]],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("dashboard_set_automod_exempt_roles", "123", [123, 456])]


@pytest.mark.parametrize("args", [
    [], ["bad", []], ["123", "456"], ["123", [True]], ["123", [0]],
    ["123", [456, 456]], ["123", [2**64]], ["123", [456] * 501],
])
def test_signed_dispatch_rejects_invalid_automod_exempt_role_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_automod_exempt_roles",
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_automod_exempt_roles_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_set_automod_exempt_roles",
        "args": ["123", [456]],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_records_dashboard_presence_heartbeat():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_presence_ping",
        "args": ["123", "42", "Loris"],
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.calls == [("dashboard_presence_ping", "123", "42", "Loris")]


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["123", "456"],
        ["bad-guild", "456", "Loris"],
        ["123", "bad-user", "Loris"],
        ["123", "456", ""],
        ["123", "456", "x" * 101],
        ["123", "456", " " * 101],
        ["123", "456", "Loris", "extra"],
    ],
)
def test_signed_dispatch_rejects_invalid_dashboard_presence_heartbeat_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_presence_ping",
        "args": args,
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_rejects_non_null_dashboard_presence_heartbeat_result():
    client, service = _client()
    service.dashboard_presence_ping = lambda guild_id, user_id, name: True
    body = _request_body({
        "method": "dashboard_presence_ping",
        "args": ["123", "42", "Loris"],
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_adds_command_role_only_for_signed_owner():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_add_command_role",
        "args": ["123", "ban", 456],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_owner", "123", "42")]
    assert service.calls == [("dashboard_add_command_role", "123", "ban", 456)]


def test_signed_dispatch_removes_command_role_only_for_signed_owner():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_remove_command_role",
        "args": ["123", "ban", 456],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_owner", "123", "42")]
    assert service.calls == [("dashboard_remove_command_role", "123", "ban", 456)]


@pytest.mark.parametrize("method_name", [
    "dashboard_add_command_role",
    "dashboard_remove_command_role",
])
def test_command_role_changes_reject_non_owners(method_name):
    client, service = _client()
    body = _request_body({
        "method": method_name,
        "args": ["123", "ban", 456],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_owner", "123", "43")]
    assert service.calls == []


@pytest.mark.parametrize("method_name", [
    "dashboard_add_command_role",
    "dashboard_remove_command_role",
])
@pytest.mark.parametrize("args", [
    [],
    ["bad", "ban", 456],
    ["123", "", 456],
    ["123", "ban.field", 456],
    ["123", "$set", 456],
    ["123", "x" * 65, 456],
    ["123", "ban", True],
    ["123", "ban", 0],
    ["123", "ban", 2**64],
    ["123", "ban", 456, "extra"],
])
def test_command_role_changes_reject_invalid_arguments(method_name, args):
    client, service = _client()
    body = _request_body({"method": method_name, "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_records_dashboard_audit_using_signed_principal():
    client, service = _client()
    service.api_record_audit = lambda *args: service.calls.append(("api_record_audit", *args))
    body = _request_body({
        "method": "dashboard_record_audit",
        "args": ["123", "Changed settings", "welcome=true"],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("api_record_audit", "123", "42", "Discord user 42", "Changed settings", "welcome=true")]


def test_signed_dispatch_rejects_dashboard_audit_without_principal():
    client, service = _client()
    service.api_record_audit = lambda *_args: pytest.fail("audit must not dispatch")
    body = _request_body({
        "method": "dashboard_record_audit",
        "args": ["123", "Changed settings", ""],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("args", [
    [], ["bad", "Action", ""], ["123", "", ""], ["123", "x" * 201, ""],
    ["123", "Action", "x" * 501], ["123", "Action", "", "extra"],
])
def test_signed_dispatch_rejects_invalid_dashboard_audit_arguments(args):
    client, service = _client()
    service.api_record_audit = lambda *_args: pytest.fail("invalid audit must not dispatch")
    body = _request_body({"method": "dashboard_record_audit", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_records_bounded_global_audit_event():
    client, service = _client()
    service.api_record_audit = lambda *args: service.calls.append(("api_record_audit", *args))
    body = _request_body({
        "method": "api_record_audit",
        "args": ["global", "42", "Loris", "Dashboard login", "Discord OAuth"],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": None}
    assert service.calls == [("api_record_audit", "global", "42", "Loris", "Dashboard login", "Discord OAuth")]


@pytest.mark.parametrize("args", [
    [], ["bad-guild", "42", "Loris", "Login", ""],
    ["123", "bad-user", "Loris", "Login", ""],
    ["123", None, "", "Login", ""],
    ["123", None, "Loris", "", ""],
    ["123", None, "Loris", "Login", "x" * 501],
    ["123", None, "Loris", "Login", "", "extra"],
])
def test_signed_dispatch_rejects_invalid_audit_record_arguments(args):
    client, service = _client()
    body = _request_body({"method": "api_record_audit", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_rejects_guild_scoped_generic_audit_write():
    client, service = _client()
    body = _request_body({
        "method": "api_record_audit",
        "args": ["123", "42", "Member", "Forged guild event", ""],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("actor_id,include_principal", [
    ("43", True),
    ("42", False),
])
def test_signed_dispatch_rejects_global_audit_actor_not_bound_to_principal(actor_id, include_principal):
    client, service = _client()
    body = _request_body({
        "method": "api_record_audit",
        "args": ["global", actor_id, "Member", "Dashboard login", "Discord OAuth"],
        "kwargs": {},
    }, include_principal=include_principal)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_allows_anonymous_global_system_audit():
    client, service = _client()
    service.api_record_audit = lambda *args: service.calls.append(("api_record_audit", *args))
    body = _request_body({
        "method": "api_record_audit",
        "args": ["global", None, "Unknown (IP 192.0.2.1)", "Opened kill-switch page", ""],
        "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert service.calls == [("api_record_audit", "global", None, "Unknown (IP 192.0.2.1)", "Opened kill-switch page", "")]


def test_signed_dispatch_rejects_non_null_audit_record_result():
    client, service = _client()
    service.api_record_audit = lambda *_args: True
    body = _request_body({"method": "api_record_audit", "args": ["global", None, "Loris", "Login", ""], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_returns_dashboard_presence_viewers():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_presence_viewers",
        "args": ["123"],
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": ["Loris", "Alex"]}
    assert service.calls == [("dashboard_presence_viewers", "123")]


@pytest.mark.parametrize("args", [[], ["123", "extra"], ["bad-guild"], [123]])
def test_signed_dispatch_rejects_invalid_dashboard_presence_viewer_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_presence_viewers",
        "args": args,
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", ["Loris", [""], ["x" * 101], ["Loris"] * 51])
def test_signed_dispatch_rejects_invalid_dashboard_presence_viewer_result(result):
    client, service = _client()
    service.dashboard_presence_viewers = lambda guild_id: result
    body = _request_body({
        "method": "dashboard_presence_viewers",
        "args": ["123"],
        "kwargs": {},
    })

    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_returns_global_lock_state():
    client, service = _client()
    body = _request_body({"method": "public_global_lock_state", "args": [], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": True}
    assert service.calls == ["public_global_lock_state"]


def test_signed_dispatch_rejects_non_boolean_global_lock_state():
    client, service = _client()
    service.public_global_lock_state = lambda: "false"
    body = _request_body({"method": "public_global_lock_state", "args": [], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_checks_guild_administrator_permission():
    client, service = _client()
    body = _request_body({
        "method": "is_guild_admin", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200 and response.get_json() == {"ok": True, "result": True}
    assert service.authorization_calls == [("is_guild_admin", "123", "43")]


def test_signed_dispatch_denies_non_administrator_member():
    client, service = _client()
    body = _request_body({
        "method": "is_guild_admin", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200 and response.get_json() == {"ok": True, "result": False}
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]


@pytest.mark.parametrize("args", [[], [123], ["guild"], ["123", "forged-user-id"]])
def test_signed_dispatch_rejects_invalid_guild_admin_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "is_guild_admin", "args": args, "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize(
    ("method", "user_id"),
    [
        ("is_guild_owner", "42"),
        ("is_guild_admin", "43"),
    ],
)
def test_signed_dispatch_fails_closed_when_authorization_result_is_not_boolean(method, user_id):
    client, service = _client()
    setattr(service, method, lambda guild_id, user_id: "true")
    body = _request_body({
        "method": method, "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": user_id},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="m" * 24))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_dashboard_guild_reads_require_bot_side_admin_permission():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_config_snapshot", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert response.get_json() == {"error": "forbidden"}
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]
    assert service.calls == []


def test_dashboard_guild_reads_require_a_signed_principal():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_config_snapshot", "args": ["123"], "kwargs": {},
    }, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == []
    assert service.calls == []


def test_owner_only_audit_export_rejects_admin_without_ownership():
    client, service = _client()
    service.dashboard_audit_export_records = lambda guild_id: []
    body = _request_body({
        "method": "dashboard_audit_export_records", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_owner", "123", "43")]
    assert service.calls == []


def test_guild_lock_state_requires_the_bot_confirmed_owner():
    client, service = _client()
    body = _request_body({
        "method": "api_health_snapshot", "args": ["123"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "43"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_owner", "123", "43")]
    assert service.calls == []


def test_dashboard_presence_cannot_claim_another_user_identity():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_presence_ping", "args": ["123", "43", "Loris"], "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "42"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == []


def test_replayed_nonce_is_rejected_before_second_dispatch():
    store = MemoryNonceStore()
    client, service = _client(store)
    body = _request_body()
    headers = _signed_headers(body)

    first = client.post(PATH, data=body, headers=headers)
    second = client.post(PATH, data=body, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 409
    assert service.calls == ["health_snapshot"]


def test_rejected_authorization_request_cannot_be_replayed_after_permissions_change():
    store = MemoryNonceStore()
    client, service = _client(store)
    body = _request_body({
        "method": "dashboard_config_snapshot",
        "args": ["123"],
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    headers = _signed_headers(body, nonce="auth-replay-nonce-123456")

    denied = client.post(PATH, data=body, headers=headers)
    assert denied.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]

    # Even if the same principal becomes an administrator, the exact signed
    # request remains spent and cannot be replayed within the timestamp window.
    service.is_guild_admin = lambda guild_id, user_id: True
    replayed = client.post(PATH, data=body, headers=headers)

    assert replayed.status_code == 409
    assert replayed.get_json() == {"error": "request already used"}
    assert service.calls == []
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]


def test_invalid_signature_and_expired_timestamp_are_rejected():
    client, service = _client()
    body = _request_body()
    bad_signature = _signed_headers(body)
    bad_signature["X-Nexus-Signature"] = "0" * 64
    assert client.post(PATH, data=body, headers=bad_signature).status_code == 401

    expired = _signed_headers(body, timestamp=int(time.time()) - 61, nonce="e" * 24)
    assert client.post(PATH, data=body, headers=expired).status_code == 401
    assert service.calls == []


def test_only_allowlisted_read_method_is_dispatchable():
    client, service = _client()
    body = _request_body({"method": "ban_member", "args": [], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("method", [["health_snapshot"], {"name": "health_snapshot"}, None])
def test_non_string_operation_names_are_rejected(method):
    client, service = _client()
    body = _request_body({"method": method, "args": [], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_invalid_payload_query_and_content_type_are_rejected():
    client, service = _client()
    body = b"not-json"
    assert client.post(PATH, data=body, headers=_signed_headers(body)).status_code == 400

    valid_body = _request_body()
    headers = _signed_headers(valid_body)
    headers["Content-Type"] = "text/plain"
    assert client.post(PATH, data=valid_body, headers=headers).status_code == 415
    assert client.post(PATH + "?debug=1", data=valid_body, headers=_signed_headers(valid_body)).status_code == 400
    assert service.calls == []


def test_oversized_body_and_nonce_store_outage_fail_closed():
    client, service = _client()
    oversized = b"x" * (1_048_577)
    assert client.post(
        PATH,
        data=oversized,
        headers={"Content-Type": "application/json"},
    ).status_code == 413
    assert service.calls == []

    failing_client, failing_service = _client(MemoryNonceStore(fail=True))
    body = _request_body()
    response = failing_client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert failing_service.calls == []



def test_signed_dispatch_returns_guild_presence_snapshot():
    client, service = _client()
    body = _request_body({"method": "guild_presence", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "result": {"bot_ready": True, "guild_present": True},
    }
    assert service.calls == [("guild_presence", "123")]


def test_signed_dispatch_returns_guild_name():
    client, service = _client()
    body = _request_body({"method": "guild_name", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": "Test Server"}
    assert service.calls == [("guild_name", "123")]


def test_signed_dispatch_returns_api_key_lookup_candidates():
    client, service = _client()
    body = _request_body({"method": "api_guild_id_candidates", "args": [], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": ["123", "456"]}
    assert service.calls == ["api_guild_id_candidates"]


def test_signed_dispatch_filters_available_guild_ids():
    client, service = _client()
    body = _request_body({
        "method": "available_guild_ids",
        "args": [["123", "456"]],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": ["123"]}
    assert service.calls == [("available_guild_ids", ["123", "456"])]


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("guild_presence", []),
        ("guild_presence", ["invalid"]),
        ("guild_name", ["123", "456"]),
        ("api_guild_id_candidates", ["123"]),
        ("available_guild_ids", []),
        ("available_guild_ids", [["123", "invalid"]]),
        ("available_guild_ids", [["123"] * 501]),
        ("api_health_snapshot", ["invalid"]),
        ("api_guild_list_snapshot", ["invalid"]),
    ],
)
def test_signed_dispatch_rejects_invalid_read_operation_arguments(method, args):
    client, service = _client()
    body = _request_body({"method": method, "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_returns_optional_api_snapshots():
    client, service = _client()
    health_body = _request_body({"method": "api_health_snapshot", "args": ["123"], "kwargs": {}})
    health = client.post(PATH, data=health_body, headers=_signed_headers(health_body))
    assert health.status_code == 200
    assert health.get_json() == {"ok": True, "result": {"online": True, "locked": False, "guild_count": 1}}

    guilds_body = _request_body({"method": "api_guild_list_snapshot", "args": ["123"], "kwargs": {}})
    guilds = client.post(PATH, data=guilds_body, headers=_signed_headers(guilds_body, nonce="g" * 24))
    assert guilds.status_code == 200
    assert guilds.get_json() == {
        "ok": True,
        "result": [{
            "id": "123",
            "name": "Test Server",
            "member_count": 42,
            "icon_url": None,
        }],
    }


def test_signed_dispatch_fails_closed_on_malformed_read_operation_results():
    client, service = _client()
    service.guild_presence = lambda _guild_id: {"bot_ready": "yes", "guild_present": True}
    body = _request_body({"method": "guild_presence", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


class FakeMongoCollection:
    def __init__(self):
        self.indexes = []
        self.documents = set()

    def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))

    def insert_one(self, document):
        key = (document["key_id"], document["nonce"])
        if key in self.documents:
            raise DuplicateKeyError("duplicate nonce")
        self.documents.add(key)


def test_mongo_nonce_store_creates_unique_and_ttl_indexes_and_rejects_replay():
    collection = FakeMongoCollection()
    store = MongoNonceStore(lambda: collection)

    assert store.consume("current", "n" * 24, int(time.time()) + 60) is True
    assert store.consume("current", "n" * 24, int(time.time()) + 60) is False

    assert len(collection.indexes) == 2
    assert collection.indexes[0][1]["unique"] is True
    assert collection.indexes[1][1]["expireAfterSeconds"] == 0
    assert collection.indexes[1][0] == "expires_at"


def test_mongo_nonce_store_fails_closed_when_collection_is_unavailable():
    store = MongoNonceStore(lambda: None)
    try:
        store.consume("current", "n" * 24, int(time.time()) + 60)
    except RuntimeError as exc:
        assert "unavailable" in str(exc)
    else:
        raise AssertionError("Unavailable Mongo collection must fail closed")


def test_internal_service_options_are_disabled_by_default():
    service_calls = []
    options = internal_bot_service_app_options(
        environ={},
        service_factory=lambda: service_calls.append("created"),
        nonce_collection_provider=lambda: None,
    )
    assert options == {}
    assert service_calls == []


def test_internal_service_options_require_valid_keyring_and_wire_dependencies():
    service = FakeBotService()
    collection = FakeMongoCollection()
    options = internal_bot_service_app_options(
        environ={
            "NEXUS_BOT_SERVICE_INTERNAL_ENABLED": "true",
            "NEXUS_BOT_SERVICE_HMAC_KEYS": json.dumps({"current": SECRET.hex()}),
        },
        service_factory=lambda: service,
        nonce_collection_provider=lambda: collection,
    )

    assert options["bot_service"] is service
    assert options["internal_bot_service"] is service
    assert options["internal_bot_service_keyring"] == {"current": SECRET}
    assert isinstance(options["internal_nonce_store"], MongoNonceStore)


def test_internal_service_enabled_with_missing_keyring_fails_closed():
    service_calls = []
    with pytest.raises(ValueError, match="keyring"):
        internal_bot_service_app_options(
            environ={"NEXUS_BOT_SERVICE_INTERNAL_ENABLED": "true"},
            service_factory=lambda: service_calls.append("created"),
            nonce_collection_provider=lambda: None,
        )
    assert service_calls == []


def test_signed_dispatch_allows_dashboard_overview_snapshot_with_valid_dto():
    dto = {
        "id": "123", "name": "Test Server", "owner_id": "42",
        "text_channels": [{"id": "111", "name": "general"}],
        "roles": [{"id": "222", "name": "Admin",
            "permissions": {"administrator": True, "manage_guild": False, "ban_members": False,
                "kick_members": False, "manage_roles": False}}],
        "role_names": {"222": "Admin"}, "open_tickets": [],
    }
    client, service = _client()
    service.dashboard_overview_snapshot = lambda guild_id, category=None: dto
    body = _request_body({"method": "dashboard_overview_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": dto}


def test_signed_dispatch_rejects_malformed_dashboard_overview_dto():
    client, service = _client()
    service.dashboard_overview_snapshot = lambda _guild_id: {"id": "123", "name": "Bad"}
    body = _request_body({"method": "dashboard_overview_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}



def test_signed_dispatch_allows_dashboard_settings_snapshot_with_valid_dto():
    dto = {
        "id": "123", "name": "Test Server", "owner_id": "42",
        "text_channels": [{"id": "111", "name": "general"}],
        "voice_channels": [{"id": "112", "name": "General"}],
        "roles": [{"id": "222", "name": "Admin", "safe_for_assignment": True}],
    }
    client, service = _client()
    service.dashboard_settings_snapshot = lambda guild_id: dto
    body = _request_body({"method": "dashboard_settings_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": dto}


def test_signed_dispatch_rejects_malformed_dashboard_settings_snapshot():
    client, service = _client()
    service.dashboard_settings_snapshot = lambda _guild_id: {
        "id": "123", "name": "Bad", "owner_id": "42",
        "text_channels": [], "voice_channels": [{"id": "not-valid", "name": "General"}],
        "roles": [],
    }
    body = _request_body({"method": "dashboard_settings_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}



@pytest.mark.parametrize("days", [0, 31, -1, "2", 2.0, True, False])
def test_signed_dispatch_rejects_invalid_dashboard_sanction_stats_arguments(days):
    client, service = _client()
    body = _request_body({"method": "dashboard_sanction_stats_snapshot", "args": ["123", days], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_serializes_dashboard_sanction_stats_as_validated_dto():
    client, service = _client()
    service.dashboard_sanction_stats_snapshot = lambda guild_id, days: [("01/11", 0), ("02/11", 3)]
    body = _request_body({"method": "dashboard_sanction_stats_snapshot", "args": ["123", 2], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": [
        {"label": "01/11", "count": 0}, {"label": "02/11", "count": 3}
    ]}
    assert service.calls == []


def test_signed_dispatch_rejects_malformed_dashboard_sanction_stats_series():
    client, service = _client()
    service.dashboard_sanction_stats_snapshot = lambda guild_id, days: [("31/02", 1), ("02/11", 3)]
    body = _request_body({"method": "dashboard_sanction_stats_snapshot", "args": ["123", 2], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_allows_dashboard_sanction_types_snapshot_and_rejects_bad_values():
    client, service = _client()
    service.dashboard_sanction_types_snapshot = lambda guild_id: ["ban", "kick", "soft_ban"]
    body = _request_body({"method": "dashboard_sanction_types_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": ["ban", "kick", "soft_ban"]}

    service.dashboard_sanction_types_snapshot = lambda guild_id: ["ban", "not valid"]
    body = _request_body({"method": "dashboard_sanction_types_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="s" * 24))
    assert response.status_code == 503


def test_signed_dispatch_allows_dashboard_roles_snapshot_and_rejects_bad_dto():
    dto = [
        {"id": "123", "name": "@everyone"},
        {"id": "234", "name": "Moderator"},
    ]
    client, service = _client()
    service.dashboard_roles_snapshot = lambda guild_id: dto
    body = _request_body({"method": "dashboard_roles_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": dto}

    service.dashboard_roles_snapshot = lambda guild_id: [{"id": "bad", "name": "Moderator"}]
    body = _request_body({"method": "dashboard_roles_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="r" * 24))
    assert response.status_code == 503



def test_signed_dispatch_allows_guild_scoped_case_appeal_actions_for_admins():
    for method, args in [
        ("api_claim_appeal_by_case", ["123", 12]),
        ("api_release_appeal_claim_by_case", ["123", 12]),
        ("api_resolve_appeal_by_case", ["123", 12, "accepted"]),
    ]:
        client, service = _client()
        setattr(service, method, lambda *values: True)
        body = _request_body({"method": method, "args": args, "kwargs": {}})
        response = client.post(PATH, data=body, headers=_signed_headers(body, nonce=(method + "nonce").ljust(24, "x")))
        assert response.status_code == 200 and response.get_json() == {"ok": True, "result": True}
        assert service.authorization_calls == [("is_guild_admin", "123", "42")]


def test_signed_dispatch_accepts_case_appeal_using_signed_admin_and_host_record():
    client, service = _client()
    def accept_appeal(guild_id, case_id):
        service.calls.append(("api_accept_appeal_by_case", guild_id, case_id))
        return {"success": True, "message": "user unbanned"}

    service.api_accept_appeal_by_case = accept_appeal
    body = _request_body({
        "method": "api_accept_appeal_by_case", "args": ["123", 12], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="acceptappealadminnonce000000"))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {"success": True, "message": "user unbanned"}}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("api_accept_appeal_by_case", "123", 12)]


def test_signed_dispatch_notifies_resolved_case_using_signed_admin_and_host_record():
    client, service = _client()
    service.api_notify_appeal_result_by_case = lambda guild_id, case_id, accepted: (
        service.calls.append(("api_notify_appeal_result_by_case", guild_id, case_id, accepted)) or True
    )
    body = _request_body({
        "method": "api_notify_appeal_result_by_case",
        "args": ["123", 12, True],
        "kwargs": {},
    })
    response = client.post(
        PATH, data=body,
        headers=_signed_headers(body, nonce="appealnotifyadminnonce000000"),
    )
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": True}
    assert service.authorization_calls == [("is_guild_admin", "123", "42")]
    assert service.calls == [("api_notify_appeal_result_by_case", "123", 12, True)]


@pytest.mark.parametrize("args", [
    ["123", 12, 1], ["123", True, True], ["bad", 12, False],
    ["123", 0, False], ["123", 12],
])
def test_signed_dispatch_rejects_invalid_case_appeal_notification_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "api_notify_appeal_result_by_case", "args": args, "kwargs": {}
    })
    response = client.post(
        PATH, data=body,
        headers=_signed_headers(body, nonce=("appealnotifyinvalid" + str(len(args))).ljust(24, "x")),
    )
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


def test_signed_dispatch_rejects_case_appeal_notification_without_admin_principal():
    client, service = _client()
    body = _request_body({
        "method": "api_notify_appeal_result_by_case",
        "args": ["123", 12, True], "kwargs": {},
    }, include_principal=False)
    response = client.post(
        PATH, data=body,
        headers=_signed_headers(body, nonce="appealnotifynoidentity0000"),
    )
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_non_boolean_case_appeal_notification_result():
    client, service = _client()
    service.api_notify_appeal_result_by_case = lambda *_args: 1
    body = _request_body({
        "method": "api_notify_appeal_result_by_case",
        "args": ["123", 12, True], "kwargs": {},
    })
    response = client.post(
        PATH, data=body,
        headers=_signed_headers(body, nonce="appealnotifybadresult000000"),
    )
    assert response.status_code == 503


@pytest.mark.parametrize("method,args", [
    ("api_claim_appeal_by_case", ["123", 12]),
    ("api_release_appeal_claim_by_case", ["123", 12]),
    ("api_resolve_appeal_by_case", ["123", 12, "accepted"]),
    ("api_accept_appeal_by_case", ["123", 12]),
    ("api_notify_appeal_result_by_case", ["123", 12, True]),
])
def test_signed_dispatch_rejects_case_appeal_actions_without_admin_principal(method, args):
    client, service = _client()
    body = _request_body(
        {"method": method, "args": args, "kwargs": {}},
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce=(method + "noidentity").ljust(24, "x")))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == []


@pytest.mark.parametrize("method,args", [
    ("api_claim_appeal_by_case", ["123", 12]),
    ("api_release_appeal_claim_by_case", ["123", 12]),
    ("api_resolve_appeal_by_case", ["123", 12, "accepted"]),
    ("api_accept_appeal_by_case", ["123", 12]),
    ("api_notify_appeal_result_by_case", ["123", 12, True]),
])
def test_signed_dispatch_rejects_case_appeal_actions_for_non_admins(method, args):
    client, service = _client()
    setattr(service, method, lambda *values: True)
    body = _request_body({
        "method": method,
        "args": args,
        "kwargs": {},
        "principal": {"type": "discord_user", "user_id": "44"},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce=(method + "nonadmin").ljust(24, "x")))
    assert response.status_code == 403
    assert service.calls == []
    assert service.authorization_calls == [("is_guild_admin", "123", "44")]


@pytest.mark.parametrize(("method", "args"), [
    ("api_claim_appeal_by_case", ["123", True]),
    ("api_release_appeal_claim_by_case", ["bad", 1]),
    ("api_resolve_appeal_by_case", ["123", 1, "processing"]),
    ("api_resolve_appeal_by_case", ["123", 1]),
    ("api_accept_appeal_by_case", ["123", True]),
    ("api_accept_appeal_by_case", ["bad", 1]),
    ("api_notify_appeal_result_by_case", ["123", 1, 1]),
    ("api_notify_appeal_result_by_case", ["123", 1]),
])
def test_signed_dispatch_rejects_invalid_case_appeal_action_arguments(method, args):
    client, service = _client()
    body = _request_body({"method": method, "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce=(method + "invalid").ljust(24, "x")))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_non_boolean_case_appeal_action_result():
    client, service = _client()
    service.api_claim_appeal_by_case = lambda guild_id, case_id: 1
    body = _request_body({"method": "api_claim_appeal_by_case", "args": ["123", 1], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="caseactionresultnoncexxx"))
    assert response.status_code == 503


def test_signed_dispatch_rejects_malformed_case_appeal_acceptance_result():
    client, service = _client()
    service.api_accept_appeal_by_case = lambda *_args: {"success": 1, "message": "bad"}
    body = _request_body({
        "method": "api_accept_appeal_by_case", "args": ["123", 12], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="acceptappealresultbad000000"))
    assert response.status_code == 503


def test_signed_dispatch_verifies_api_keys_without_returning_them():
    client, service = _client()
    service.api_authenticate_key = lambda provided, guild_id=None: guild_id if provided == "secret-key" and guild_id == "123" else None
    body = _request_body({"method": "api_authenticate_key", "args": ["secret-key", "123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200 and response.get_json() == {"ok": True, "result": "123"}


def test_signed_dispatch_rejects_malformed_api_key_auth_arguments():
    client, service = _client()
    body = _request_body({"method": "api_authenticate_key", "args": ["clé"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403 and service.calls == []


def test_signed_dispatch_fails_closed_for_wrong_scope_api_key_result():
    client, service = _client()
    service.api_authenticate_key = lambda provided, guild_id=None: "456"
    body = _request_body({"method": "api_authenticate_key", "args": ["secret-key", "123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_projects_warning_snapshots_to_safe_dtos():
    client, service = _client()
    service.api_member_warnings = lambda guild_id, user_id: 3
    body = _request_body({"method": "api_member_warnings", "args": ["123", "456"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200 and response.get_json() == {"ok": True, "result": 3}

    service.api_warnlist_snapshot = lambda guild_id: [{
        "_id": "mongo-secret", "guild_id": guild_id, "user_id": "456", "count": 2,
    }]
    body = _request_body({"method": "api_warnlist_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="warnlistvalidnonce123456"))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": [{"user_id": "456", "count": 2}]}


def test_signed_dispatch_rejects_invalid_warning_snapshot_arguments():
    client, service = _client()
    body = _request_body({"method": "api_member_warnings", "args": ["123", "bad"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403 and service.calls == []


def test_signed_dispatch_fails_closed_for_malformed_warning_snapshots():
    client, service = _client()
    service.api_warnlist_snapshot = lambda guild_id: [{
        "guild_id": "456", "user_id": "123", "count": 2,
    }]
    body = _request_body({"method": "api_warnlist_snapshot", "args": ["123"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_projects_audit_entries_to_safe_dto():
    from datetime import datetime

    client, service = _client()
    service.api_audit_snapshot = lambda guild_id, limit: [{
        "_id": "mongo-secret", "guild_id": guild_id, "actor_id": "private-actor-id",
        "actor_name": "Moderator", "action": "Banned member", "details": "spam",
        "timestamp": datetime(2026, 11, 28, 9, 30),
    }]
    body = _request_body({"method": "api_audit_snapshot", "args": ["123", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    result = response.get_json()["result"]
    assert result == [{"actor_name": "Moderator", "action": "Banned member", "details": "spam",
        "timestamp": "2026-11-28T09:30:00Z"}]
    assert "actor_id" not in result[0] and "_id" not in result[0] and "guild_id" not in result[0]


def test_signed_dispatch_rejects_invalid_audit_snapshot_arguments():
    client, service = _client()
    body = _request_body({"method": "api_audit_snapshot", "args": ["123", True], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_malformed_audit_snapshot():
    from datetime import datetime

    client, service = _client()
    service.api_audit_snapshot = lambda guild_id, limit: [{
        "guild_id": guild_id, "actor_name": "Moderator", "action": "Banned member",
        "details": "x" * 1001, "timestamp": datetime(2026, 11, 28, 9, 30),
    }]
    body = _request_body({"method": "api_audit_snapshot", "args": ["123", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_projects_submitted_appeals_without_tokens_or_mongo_fields():
    from datetime import datetime

    client, service = _client()
    service.dashboard_submitted_appeals_snapshot = lambda guild_id, limit: [{
        "_id": "mongo-secret", "token": "public-appeal-token", "guild_id": guild_id,
        "case_id": 12, "sanction_type": "ban", "user_name": "ExampleUser",
        "user_id": "123456789012345678", "ban_reason": "original reason",
        "appeal_text": "Please review", "submitted_at": datetime(2026, 11, 28, 9, 30),
        "status": "submitted", "processing_at": None,
    }]
    body = _request_body({"method": "dashboard_submitted_appeals_snapshot", "args": ["123", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    result = response.get_json()["result"]
    assert result == [{
        "case_id": 12, "sanction_type": "ban", "user_name": "ExampleUser",
        "user_id": "123456789012345678", "ban_reason": "original reason",
        "appeal_text": "Please review", "submitted_at": "2026-11-28T09:30:00Z",
    }]
    assert "token" not in result[0] and "_id" not in result[0] and "guild_id" not in result[0]


@pytest.mark.parametrize("args", [["bad", 10], ["123", True], ["123", 101], ["123"], ["123", 10, "extra"]])
def test_signed_dispatch_rejects_invalid_submitted_appeals_arguments(args):
    client, service = _client()
    body = _request_body({"method": "dashboard_submitted_appeals_snapshot", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_malformed_submitted_appeals():
    from datetime import datetime

    client, service = _client()
    service.dashboard_submitted_appeals_snapshot = lambda guild_id, limit: [{
        "guild_id": guild_id, "case_id": True, "sanction_type": "ban",
        "user_name": "ExampleUser", "user_id": "123456789012345678",
        "ban_reason": "reason", "appeal_text": "appeal",
        "submitted_at": datetime(2026, 11, 28, 9, 30), "status": "submitted",
    }]
    body = _request_body({"method": "dashboard_submitted_appeals_snapshot", "args": ["123", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_projects_sanction_case_documents_to_safe_dto():
    from datetime import datetime

    client, service = _client()
    service.api_sanction_cases_snapshot = lambda guild_id, filter_type, limit: [{
        "_id": "mongo-secret",
        "guild_id": guild_id,
        "case_id": 9,
        "type": "ban",
        "timestamp": datetime(2026, 11, 28, 9, 30),
        "user_id": "123456789012345678",
        "reason": "bounded reason",
        "moderator_id": "987654321098765432",
        "edited_by_name": "Private Moderator",
    }]
    body = _request_body({"method": "api_sanction_cases_snapshot", "args": ["123", "ban", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": [{
        "case_id": 9,
        "type": "ban",
        "timestamp": "2026-11-28T09:30:00Z",
        "user_id": "123456789012345678",
        "reason": "bounded reason",
    }]}


@pytest.mark.parametrize("args", [
    ["bad", "", 10], ["123", "Bad Type", 10], ["123", "", True],
    ["123", "", 201], ["123", ""], ["123", "", 10, "extra"],
])
def test_signed_dispatch_rejects_invalid_sanction_case_arguments(args):
    client, service = _client()
    body = _request_body({"method": "api_sanction_cases_snapshot", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_malformed_sanction_case_documents():
    from datetime import datetime

    client, service = _client()
    service.api_sanction_cases_snapshot = lambda guild_id, filter_type, limit: [{
        "guild_id": guild_id, "case_id": True, "type": "ban",
        "timestamp": datetime(2026, 11, 28, 9, 30), "user_id": "123456789012345678",
        "reason": "reason",
    }]
    body = _request_body({"method": "api_sanction_cases_snapshot", "args": ["123", "", 10], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_returns_allowlisted_rest_config_snapshot():
    client, service = _client()
    body = _request_body({
        "method": "api_rest_config_snapshot", "args": ["123"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "result": {"guild_id": "123", "logs_channel": "logs", "tickets_enabled": False},
    }
    assert service.calls == [("api_rest_config_snapshot", "123")]


@pytest.mark.parametrize("args", [[], [123], ["bad"], ["123", "extra"]])
def test_signed_dispatch_rejects_invalid_rest_config_snapshot_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "api_rest_config_snapshot", "args": args, "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_returns_allowlisted_dashboard_config_snapshot():
    client, service = _client()
    body = _request_body({
        "method": "dashboard_config_snapshot", "args": ["123"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "result": {"guild_id": "123", "welcome_channel_id": "456", "warn_mute_threshold": 3},
    }
    assert service.calls == [("dashboard_config_snapshot", "123")]


@pytest.mark.parametrize("args", [[], [123], ["bad"], ["123", "extra"]])
def test_signed_dispatch_rejects_invalid_dashboard_config_snapshot_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_config_snapshot", "args": args, "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_projects_dashboard_audit_export_to_bounded_dtos():
    client, service = _client()
    service.dashboard_audit_export_records = lambda guild_id: [{
        "guild_id": guild_id,
        "actor_name": "Moderator",
        "action": "Changed settings",
        "details": "Updated welcome channel",
        "timestamp": datetime.datetime(2026, 11, 28, 9, 30),
        "_id": "private-mongo-id",
        "actor_id": "private-user-id",
    }]
    body = _request_body({
        "method": "dashboard_audit_export_records", "args": ["123"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json()["result"] == [{
        "actor_name": "Moderator",
        "action": "Changed settings",
        "details": "Updated welcome channel",
        "timestamp": "2026-11-28T09:30:00Z",
    }]


@pytest.mark.parametrize("args", [[], ["bad"], ["0"], ["1" * 21]])
def test_signed_dispatch_rejects_invalid_dashboard_audit_export_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_audit_export_records", "args": args, "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("record", [
    {"guild_id": "999", "actor_name": "Moderator", "action": "Changed", "details": "", "timestamp": datetime.datetime(2026, 11, 28)},
    {"guild_id": "123", "actor_name": "", "action": "Changed", "details": "", "timestamp": datetime.datetime(2026, 11, 28)},
    {"guild_id": "123", "actor_name": "Moderator", "action": "Changed", "details": "x" * 1001, "timestamp": datetime.datetime(2026, 11, 28)},
    {"guild_id": "123", "actor_name": "Moderator", "action": "Changed", "details": "", "timestamp": "not-a-date"},
])
def test_signed_dispatch_rejects_invalid_dashboard_audit_export_records(record):
    client, service = _client()
    service.dashboard_audit_export_records = lambda guild_id: [record]
    body = _request_body({
        "method": "dashboard_audit_export_records", "args": ["123"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_projects_public_templates_to_metadata_only_dtos():
    client, service = _client()
    service.dashboard_public_templates_snapshot = lambda: [{
        "code": "AbC_123-x",
        "name": "Welcome Pack",
        "created_guild_name": "Example Server",
        "created_at": datetime.datetime(2026, 11, 28, 9, 30),
        "feature_toggle_count": 4,
        "command_role_count": 2,
        "snapshot": {"private_config": "never transport"},
        "created_by": "private-user-id",
        "_id": "mongo-secret",
    }]
    body = _request_body({
        "method": "dashboard_public_templates_snapshot", "args": [], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    result = response.get_json()["result"]
    assert result == [{
        "code": "AbC_123-x",
        "name": "Welcome Pack",
        "created_guild_name": "Example Server",
        "created_at": "2026-11-28T09:30:00Z",
        "feature_toggle_count": 4,
        "command_role_count": 2,
    }]
    assert "snapshot" not in result[0]
    assert "created_by" not in result[0]
    assert "_id" not in result[0]


@pytest.mark.parametrize("args", [["unexpected"], [123], [None]])
def test_signed_dispatch_rejects_public_template_snapshot_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_public_templates_snapshot", "args": args, "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("field,value", [
    ("code", "unsafe/code"),
    ("feature_toggle_count", True),
    ("command_role_count", -1),
    ("created_guild_name", ""),
])
def test_signed_dispatch_fails_closed_for_malformed_public_template_dtos(field, value):
    client, service = _client()
    item = {
        "code": "safe-code",
        "name": "Welcome Pack",
        "created_guild_name": "Example Server",
        "created_at": datetime.datetime(2026, 11, 28, 9, 30),
        "feature_toggle_count": 4,
        "command_role_count": 2,
    }
    item[field] = value
    service.dashboard_public_templates_snapshot = lambda: [item]
    body = _request_body({
        "method": "dashboard_public_templates_snapshot", "args": [], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_projects_one_public_template_to_safe_dto():
    client, service = _client()
    template = {
        "code": "AbC_123-x",
        "name": "Welcome Pack",
        "created_guild_name": "Example Server",
        "created_at": datetime.datetime(2026, 11, 28, 9, 30),
        "public": True,
        "created_by": "private-user-id",
        "_id": "mongo-secret",
        "snapshot": {
            "feature_toggles": {"tickets_enabled": True},
            "automod": {"automod_spam_count": 10, "banned_words": ["spam"]},
            "warn_escalation_enabled": False,
            "command_roles_by_name": {"ban": ["Moderators"]},
        },
    }
    service.dashboard_template_snapshot = lambda code: template
    body = _request_body({
        "method": "dashboard_template_snapshot", "args": ["AbC_123-x"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json()["result"] == {
        "code": "AbC_123-x",
        "name": "Welcome Pack",
        "created_guild_name": "Example Server",
        "created_at": "2026-11-28T09:30:00Z",
        "snapshot": template["snapshot"],
    }


@pytest.mark.parametrize("args", [[], [123], ["unsafe/code"], ["x" * 33], ["safe", "extra"]])
def test_signed_dispatch_rejects_invalid_public_template_detail_arguments(args):
    client, service = _client()
    body = _request_body({
        "method": "dashboard_template_snapshot", "args": args, "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


def test_signed_dispatch_fails_closed_for_private_or_malformed_template_detail():
    client, service = _client()
    service.dashboard_template_snapshot = lambda code: {
        "code": "safe", "name": "Template", "created_guild_name": "Server",
        "created_at": datetime.datetime(2026, 11, 28, 9, 30), "public": False,
        "snapshot": {
            "feature_toggles": {}, "automod": {}, "warn_escalation_enabled": False,
            "command_roles_by_name": {},
        },
    }
    body = _request_body({
        "method": "dashboard_template_snapshot", "args": ["safe"], "kwargs": {}
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_returns_minimal_token_free_appeal_snapshot():
    client, service = _client()
    service.api_appeal_snapshot = lambda token: {
        "guild_id": "123", "case_id": 12, "sanction_type": "ban",
        "user_id": "456", "status": "submitted",
        "token": "must-not-leak", "_id": "mongo-secret",
        "appeal_text": "private text",
    }
    body = _request_body({"method": "api_appeal_snapshot", "args": ["private-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {
        "guild_id": "123", "case_id": 12, "sanction_type": "ban",
        "user_id": "456", "status": "submitted",
    }}
    assert "private-token" not in response.get_data(as_text=True)


@pytest.mark.parametrize("args", [
    [], [""], ["contains space"], ["x" * 257], ["bad\nvalue"], [123], ["token", "extra"],
])
def test_signed_dispatch_rejects_invalid_appeal_snapshot_arguments(args):
    client, service = _client()
    body = _request_body({"method": "api_appeal_snapshot", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", [
    {"guild_id": "123", "case_id": True, "sanction_type": "ban", "user_id": "456", "status": "submitted"},
    {"guild_id": "123", "case_id": 12, "sanction_type": "ban", "user_id": "456", "status": "unknown"},
    {"guild_id": "not-decimal", "case_id": 12, "sanction_type": "ban", "user_id": "456", "status": "submitted"},
])
def test_signed_dispatch_fails_closed_for_invalid_appeal_snapshot(result):
    client, service = _client()
    service.api_appeal_snapshot = lambda token: result
    body = _request_body({"method": "api_appeal_snapshot", "args": ["private-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_projects_private_appeal_fields_out_of_public_dto():
    client, service = _client()
    service.api_appeal_snapshot = lambda token: {
        "guild_id": "123", "case_id": 12, "sanction_type": "ban",
        "user_id": "456", "status": "submitted", "token": "must-not-leak",
        "appeal_text": "private text",
    }
    body = _request_body({"method": "api_appeal_snapshot", "args": ["private-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {
        "guild_id": "123", "case_id": 12, "sanction_type": "ban",
        "user_id": "456", "status": "submitted",
    }}
    response_text = response.get_data(as_text=True)
    assert "must-not-leak" not in response_text
    assert "private text" not in response_text



def test_signed_dispatch_completes_verification_using_only_the_token():
    client, service = _client()
    service.verify_complete = lambda token: (
        service.calls.append(("verify_complete", token)) or {"granted": True, "error": None}
    )
    body = _request_body(
        {"method": "verify_complete", "args": ["unguessable-token"], "kwargs": {}},
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {"granted": True, "error": None}}
    assert service.calls == [("verify_complete", "unguessable-token")]


@pytest.mark.parametrize("args", [[], [""], ["contains space"], ["bad\nvalue"], ["x" * 257], [123], ["token", "extra"]])
def test_signed_dispatch_rejects_invalid_verification_completion_arguments(args):
    client, service = _client()
    service.verify_complete = lambda *_args: pytest.fail("invalid operation must not dispatch")
    body = _request_body({"method": "verify_complete", "args": args, "kwargs": {}}, include_principal=False)
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", [
    {"granted": 1, "error": None},
    {"granted": True, "error": "unexpected"},
    {"granted": False, "error": None},
    {"granted": False, "error": "x" * 501},
    {"granted": True, "error": None, "user_id": "spoofed"},
])
def test_signed_dispatch_rejects_malformed_verification_completion_result(result):
    client, service = _client()
    service.verify_complete = lambda _token: result
    body = _request_body(
        {"method": "verify_complete", "args": ["unguessable-token"], "kwargs": {}},
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_counts_failed_verification_attempt_without_principal():
    client, service = _client()
    service.verify_record_failed_attempt = lambda token: (
        service.calls.append(("verify_record_failed_attempt", token)) or 2
    )
    body = _request_body(
        {"method": "verify_record_failed_attempt", "args": ["unguessable-token"], "kwargs": {}},
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": 2}
    assert service.calls == [("verify_record_failed_attempt", "unguessable-token")]


@pytest.mark.parametrize("result", [0, 11, True, "2", None])
def test_signed_dispatch_rejects_invalid_failed_verification_attempt_count(result):
    client, service = _client()
    service.verify_record_failed_attempt = lambda _token: result
    body = _request_body(
        {"method": "verify_record_failed_attempt", "args": ["unguessable-token"], "kwargs": {}},
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503


def test_signed_dispatch_returns_allowlisted_verification_form_snapshot():
    client, service = _client()
    service.verify_challenge_form_snapshot = lambda token: {
        "guild_id": "123456789012345678", "attempts_left": 2,
        "user_id": "private-user", "token": "secret-token", "_id": "mongo-private",
    }
    body = _request_body({"method": "verify_challenge_form_snapshot", "args": ["valid-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {
        "guild_id": "123456789012345678", "attempts_left": 2,
    }}
    assert all(value not in response.get_data(as_text=True) for value in ("private-user", "secret-token", "mongo-private"))


@pytest.mark.parametrize("args", [[], [""], ["contains space"], ["bad\nvalue"], ["x" * 257], [123], ["token", "extra"]])
def test_signed_dispatch_rejects_invalid_verification_form_tokens(args):
    client, service = _client()
    body = _request_body({"method": "verify_challenge_form_snapshot", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", [
    {"guild_id": "bad", "attempts_left": 2},
    {"guild_id": "123", "attempts_left": True},
    {"guild_id": "123", "attempts_left": -1},
    {"guild_id": "123", "attempts_left": 11},
])
def test_signed_dispatch_fails_closed_for_invalid_verification_form_snapshot(result):
    client, service = _client()
    service.verify_challenge_form_snapshot = lambda token: result
    body = _request_body({"method": "verify_challenge_form_snapshot", "args": ["valid-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_signed_dispatch_returns_allowlisted_public_appeal_form_snapshot():
    client, service = _client()
    service.public_appeal_form_snapshot = lambda token: {
        "guild_id": "123456789012345678", "case_id": 9, "status": "pending", "ban_reason": "reason",
        "user_id": "private-user", "token": "secret-token", "appeal_text": "private appeal",
        "_id": "mongo-private",
    }
    body = _request_body({"method": "public_appeal_form_snapshot", "args": ["valid-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {
        "guild_id": "123456789012345678", "case_id": 9, "status": "pending", "ban_reason": "reason",
    }}
    assert all(value not in response.get_data(as_text=True) for value in ("private-user", "secret-token", "private appeal", "mongo-private"))


@pytest.mark.parametrize("args", [[], [""], ["contains space"], ["bad\nvalue"], ["x" * 257], [123], ["token", "extra"]])
def test_signed_dispatch_rejects_invalid_public_appeal_form_tokens(args):
    client, service = _client()
    body = _request_body({"method": "public_appeal_form_snapshot", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", [
    {"guild_id": "bad", "case_id": 9, "status": "pending", "ban_reason": "reason"},
    {"guild_id": "123", "case_id": True, "status": "pending", "ban_reason": "reason"},
    {"guild_id": "123", "case_id": 9, "status": "bogus", "ban_reason": "reason"},
    {"guild_id": "123", "case_id": 9, "status": "pending", "ban_reason": 42},
])
def test_signed_dispatch_fails_closed_for_invalid_public_appeal_form_snapshot(result):
    client, service = _client()
    service.public_appeal_form_snapshot = lambda token: result
    body = _request_body({"method": "public_appeal_form_snapshot", "args": ["valid-token"], "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


@pytest.mark.parametrize(
    "body",
    [
        b'{"method":"health_snapshot","method":"public_status_snapshot","args":[],"kwargs":{}}',
        b'{"method":"health_snapshot","args":[],"kwargs":{"x":1,"x":2}}',
    ],
)
def test_signed_dispatch_rejects_duplicate_json_object_keys(body):
    client, service = _client()
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid internal request"}
    assert service.calls == []


def test_signed_dispatch_accepts_bounded_public_appeal_submission():
    client, service = _client()
    calls = []
    service.public_submit_appeal = lambda token, appeal_text, submitted_at: (
        calls.append((token, appeal_text, submitted_at))
        or {"submitted": True, "case_id": 42}
    )
    stamp = "2026-12-23T12:00:00+00:00"
    body = _request_body({
        "method": "public_submit_appeal",
        "args": ["safe-token", "Please review", stamp],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": {"submitted": True, "case_id": 42}}
    assert calls == [(
        "safe-token", "Please review",
        datetime.datetime(2026, 12, 23, 12, 0, tzinfo=datetime.timezone.utc),
    )]


@pytest.mark.parametrize("args", [
    [], ["token", "text"], ["", "text", "2026-12-23T12:00:00+00:00"],
    ["token with space", "text", "2026-12-23T12:00:00+00:00"],
    ["token", "", "2026-12-23T12:00:00+00:00"],
    ["token", "x" * 1001, "2026-12-23T12:00:00+00:00"],
    ["token", "text", "not-a-date"],
    ["token", "text", "2026-12-23T12:00:00"],
])
def test_signed_dispatch_rejects_invalid_public_appeal_submission_args(args):
    client, service = _client()
    service.public_submit_appeal = lambda *_args: pytest.fail("invalid operation must not dispatch")
    body = _request_body({"method": "public_submit_appeal", "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize("result", [
    {"submitted": True, "case_id": True},
    {"submitted": 1, "case_id": 42},
    {"submitted": True, "case_id": 0},
    {"submitted": True, "case_id": 42, "token": "leak"},
])
def test_signed_dispatch_fails_closed_for_invalid_public_appeal_submission_result(result):
    client, service = _client()
    service.public_submit_appeal = lambda *_args: result
    body = _request_body({
        "method": "public_submit_appeal",
        "args": ["safe-token", "Please review", "2026-12-23T12:00:00+00:00"],
        "kwargs": {},
    })
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 503
    assert response.get_json() == {"error": "internal service unavailable"}


def test_github_release_dispatch_requires_machine_identity_and_validates_dto():
    client, service = _client()
    release = {
        "id": 9876,
        "tag_name": "v2.1.0",
        "name": "Nexus 2.1.0",
        "body": "Release notes",
        "html_url": "https://github.com/digravinaloris/Nexus/releases/tag/v2.1.0",
    }
    body = _request_body(
        {
            "method": "api_handle_github_release",
            "args": [DELIVERY_ID_FOR_TEST, release],
            "kwargs": {},
        },
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "result": "sent"}
    assert service.calls == [("api_handle_github_release", DELIVERY_ID_FOR_TEST, release)]
    assert service.authorization_calls == []


def test_github_release_dispatch_rejects_user_principal_and_unbounded_dto():
    client, service = _client()
    release = {
        "id": 9876,
        "tag_name": "v2.1.0",
        "name": "Nexus 2.1.0",
        "body": "Release notes",
        "html_url": "https://github.com/digravinaloris/Nexus/releases/tag/v2.1.0",
    }
    payload = {
        "method": "api_handle_github_release",
        "args": ["delivery-1", release],
        "kwargs": {},
    }
    body = _request_body(payload, include_principal=True)
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="p" * 24))
    assert response.status_code == 403

    invalid_release = dict(release, body="x" * 8193)
    body = _request_body(
        {
            "method": "api_handle_github_release",
            "args": ["delivery-2", invalid_release],
            "kwargs": {},
        },
        include_principal=False,
    )
    response = client.post(PATH, data=body, headers=_signed_headers(body, nonce="q" * 24))
    assert response.status_code == 403
    assert service.calls == []


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("api_log_dashboard_action", ["123", "Owner", "Updated settings", "details"]),
        ("notify_owner_bruteforce", ["127.0.0.1"]),
        ("notify_owner_killswitch", [True]),
        ("public_get_killswitch_token", ["opaque-token"]),
        ("public_increment_killswitch_attempts", ["opaque-token"]),
        ("public_mark_killswitch_token_used", ["opaque-token"]),
        ("public_set_global_lock", [True]),
        ("set_guild_locked", ["123", True]),
    ],
)
def test_signed_dispatch_keeps_privileged_and_side_effect_operations_deferred(method, args):
    client, service = _client()
    body = _request_body({"method": method, "args": args, "kwargs": {}})
    response = client.post(PATH, data=body, headers=_signed_headers(body))

    assert response.status_code == 403
    assert response.get_json() == {"error": "unsupported internal operation"}
    assert service.calls == []
    assert service.authorization_calls == []


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("api_log_dashboard_action", ["123", "Owner", "Updated settings", "details"]),
        ("notify_owner_bruteforce", ["127.0.0.1"]),
        ("notify_owner_killswitch", [True]),
        ("public_get_killswitch_token", ["opaque-token"]),
        ("public_increment_killswitch_attempts", ["opaque-token"]),
        ("public_mark_killswitch_token_used", ["opaque-token"]),
        ("public_set_global_lock", [True]),
        ("set_guild_locked", ["123", True]),
    ],
)
def test_deferred_operation_denial_consumes_signed_nonce(method, args):
    store = MemoryNonceStore()
    client, service = _client(store)
    body = _request_body({"method": method, "args": args, "kwargs": {}})
    headers = _signed_headers(body, nonce=(method + "-deferred-nonce").ljust(24, "x")[:64])

    denied = client.post(PATH, data=body, headers=headers)
    replayed = client.post(PATH, data=body, headers=headers)

    assert denied.status_code == 403
    assert denied.get_json() == {"error": "unsupported internal operation"}
    assert replayed.status_code == 409
    assert replayed.get_json() == {"error": "request already used"}
    assert store._used == {("current", headers["X-Nexus-Nonce"])}
    assert service.calls == []
    assert service.authorization_calls == []
