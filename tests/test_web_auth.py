import pytest
from urllib.parse import parse_qs, urlparse

import os

# Provide default OAuth settings for the app factory used by this test module.
os.environ.setdefault("DISCORD_CLIENT_ID", "test-client-id")
os.environ.setdefault("DISCORD_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("DISCORD_REDIRECT_URI", "http://localhost/callback")

import web.auth as auth


def test_login_encodes_oauth_parameters_and_sets_state(env):
    response = env.client.get("/login/discord")
    assert response.status_code == 302

    location = urlparse(response.headers["Location"])
    query = parse_qs(location.query)
    assert location.netloc == "discord.com"
    assert query["client_id"] == [env.nexus.api.config["DISCORD_CLIENT_ID"]]
    assert query["redirect_uri"] == [env.nexus.api.config["DISCORD_REDIRECT_URI"]]
    assert query["scope"] == ["identify guilds"]
    assert len(query["state"][0]) >= 32
    assert query["code_challenge_method"] == ["S256"]

    with env.client.session_transaction() as sess:
        assert sess["oauth_state"] == query["state"][0]
        assert isinstance(sess["oauth_state_created_at"], (int, float))
        verifier = sess["oauth_code_verifier"]
        assert 43 <= len(verifier) <= 128
        import base64
        import hashlib
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        assert query["code_challenge"] == [expected]


def test_login_landing_page_renders_premium_branding_and_discord_cta(env):
    response = env.client.get("/login")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Nexus" in body
    assert "login-logo" in body
    assert "Continue with Discord" in body
    assert "login-features" in body
    assert "/login/discord" in body


def test_authenticated_login_page_shows_profile_servers_and_login_history(env, monkeypatch):
    from datetime import datetime, timezone

    class Service:
        def available_guild_ids(self, guild_ids):
            return guild_ids

        def api_audit_snapshot(self, guild_id, limit=20):
            assert guild_id == "global"
            return [{"actor_id": "123456789012345678", "action": "Dashboard login",
                     "timestamp": datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)}]

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "234567890123456789", "name": "Nexus Test Server", "owner": True}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: Service())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid-access-token"
        sess["token_expires_at"] = auth.time.time() + 3600
        sess["dash_user"] = {"id": "123456789012345678", "username": "loris",
                            "global_name": "Loris", "avatar": "a1b2c3"}

    response = env.client.get("/login")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Loris" in body and "@loris" in body
    assert "Nexus Test Server" in body
    assert "/dashboard/234567890123456789" in body
    assert "RECENT SIGN-INS" in body
    assert "2026-12-07 12:00 UTC" in body


def test_callback_rejects_expired_state_without_calling_discord(env, monkeypatch):
    called = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: called.append(True))
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "expired-state"
        sess["oauth_state_created_at"] = auth.time.time() - auth.OAUTH_STATE_MAX_AGE - 1
    response = env.client.get("/callback?code=authorization-code&state=expired-state")
    assert response.status_code == 403
    assert called == []
    with env.client.session_transaction() as sess:
        assert "oauth_state" not in sess and "oauth_state_created_at" not in sess


def test_callback_rejects_missing_pkce_verifier_without_calling_discord(env, monkeypatch):
    called = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: called.append(True))
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_state_created_at"] = auth.time.time()
    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 403
    assert called == []


def test_callback_rejects_invalid_state_without_calling_discord(env, monkeypatch):
    called = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: called.append(True))
    response = env.client.get("/callback?code=authorization-code&state=wrong")
    assert response.status_code == 403
    assert called == []



def test_callback_rejects_missing_state_without_calling_discord(env, monkeypatch):
    called = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: called.append(True))
    response = env.client.get("/callback?code=authorization-code")
    assert response.status_code == 403
    assert called == []


def test_callback_does_not_create_session_when_identity_lookup_fails(env, monkeypatch):
    class FakeResponse:
        status_code = 200

        def json(self):
            return {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}

    class FailedUserResponse:
        status_code = 503

    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: FakeResponse())
    monkeypatch.setattr(auth.requests, "get", lambda *a, **k: FailedUserResponse())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43

        sess["oauth_state_created_at"] = auth.time.time()
        sess["old_data"] = "must be cleared"

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 502
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "old_data" not in sess


def test_expired_oauth_session_is_cleared_and_redirected(env):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "expired"
        sess["token_expires_at"] = 1

    response = env.client.get("/dashboard/111/settings")
    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess



def test_logout_rejects_get_requests(env):
    response = env.client.get("/logout")
    assert response.status_code == 405


def test_logout_rejects_missing_or_invalid_csrf(env):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid"
        sess["csrf_token"] = "expected-csrf-token-" + "x" * 32

    response = env.client.post("/logout", data={"csrf_token": "wrong-token"})
    assert response.status_code == 403
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "valid"


@pytest.mark.parametrize("token", ["", "short-token", "x" * 31])
def test_logout_rejects_weak_csrf_tokens(env, token):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid"
        sess["csrf_token"] = token

    response = env.client.post("/logout", data={"csrf_token": token})
    assert response.status_code == 403
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "valid"


def test_logout_with_valid_csrf_clears_session(env):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid"
        sess["csrf_token"] = "expected-csrf-token-" + "x" * 32

    response = env.client.post("/logout", data={"csrf_token": "expected-csrf-token-" + "x" * 32})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert not sess


def test_logout_clears_session_and_logs_sanitized_revocation_failure(env, monkeypatch, caplog):
    def fail_revoke(_session):
        raise RuntimeError("private session backend diagnostics")

    monkeypatch.setattr(env.nexus.api.session_interface, "revoke_session", fail_revoke, raising=False)
    csrf_token = "expected-csrf-token-" + "x" * 32
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid"
        sess["csrf_token"] = csrf_token

    response = env.client.post("/logout", data={"csrf_token": csrf_token})

    assert response.status_code == 503
    assert "Unable to revoke session. Please retry." in response.get_json()["error"]
    with env.client.session_transaction() as sess:
        assert not sess
    assert "Dashboard logout session revocation unavailable (RuntimeError)" in caplog.text
    assert "private session backend diagnostics" not in caplog.text


@pytest.mark.parametrize("access_token", [" ", "token\\nInjected: yes", "token\\rvalue", "x" * 4097])
def test_callback_rejects_malformed_access_tokens(env, monkeypatch, access_token):
    class TokenResponse:
        status_code = 200

        def json(self):
            return {"access_token": access_token, "expires_in": 3600}

    calls = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: TokenResponse())
    monkeypatch.setattr(auth.requests, "get", lambda *a, **k: calls.append(True))

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 502
    assert calls == []
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess


def test_callback_rejects_missing_or_invalid_token_expiration(env, monkeypatch):
    class FakeResponse:
        status_code = 200

        def json(self):
            return {"access_token": "access", "refresh_token": "refresh"}

    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: FakeResponse())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43

        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 502
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "token_expires_at" not in sess


@pytest.mark.parametrize("expires_at", [None, "never", True, float("nan"), float("inf"), 0])
def test_dashboard_rejects_missing_or_invalid_session_expiry(env, expires_at):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "must-not-authenticate"
        if expires_at is not None:
            sess["token_expires_at"] = expires_at

    response = env.client.get("/dashboard/111/settings")
    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "token_expires_at" not in sess


def test_dashboard_permissions_are_refetched_instead_of_using_cached_access(env, monkeypatch):
    from flask import session

    class Response:
        status_code = 200

        def json(self):
            return []

    calls = []
    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or Response())

    with env.nexus.api.test_request_context("/dashboard"):
        session["access_token"] = "valid-access-token"
        session["admin_guilds_cache"] = [{"id": "123456789012345678", "permissions": "8"}]
        session["admin_guilds_cache_at"] = 4102444700
        assert auth.get_user_admin_guilds() == []

    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False


def test_dashboard_permissions_fail_closed_when_discord_is_unavailable(env, monkeypatch):
    from flask import session

    class Response:
        status_code = 503

    calls = []
    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: calls.append(True) or Response())

    with env.nexus.api.test_request_context("/dashboard"):
        session["access_token"] = "valid-access-token"
        session["admin_guilds_cache"] = [{"id": "123456789012345678", "permissions": "8"}]
        session["admin_guilds_cache_at"] = 4102444700
        assert auth.get_user_admin_guilds() is None

    assert calls == [True]


@pytest.mark.parametrize(
    "permissions",
    [
        "9" * 5000,
        str(1 << 64),
        1 << 64,
        -(1 << 64),
    ],
)
def test_dashboard_permissions_ignore_out_of_range_bitfields(env, monkeypatch, permissions):
    from flask import session

    class Response:
        status_code = 200

        def json(self):
            return [
                {"id": "123456789012345678", "permissions": permissions},
                {"id": "123456789012345679", "permissions": "8"},
            ]

    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: Response())

    with env.nexus.api.test_request_context("/dashboard"):
        session["access_token"] = "valid-access-token"
        assert auth.get_user_admin_guilds() == [
            {"id": "123456789012345679", "permissions": "8"}
        ]


def test_dashboard_permissions_ignore_malformed_discord_guild_entries(env, monkeypatch):
    from flask import session

    class Response:
        status_code = 200

        def json(self):
            return [
                {"id": "123456789012345678", "permissions": "not-a-number"},
                {"id": "not-a-snowflake", "permissions": "8"},
                {"id": "123456789012345679", "permissions": "8"},
            ]

    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: Response())

    with env.nexus.api.test_request_context("/dashboard"):
        session["access_token"] = "valid-access-token"
        assert auth.get_user_admin_guilds() == [
            {"id": "123456789012345679", "permissions": "8"}
        ]


def test_dashboard_request_returns_temporary_error_when_discord_is_unavailable(env, monkeypatch):
    class Response:
        status_code = 503

    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: Response())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid-access-token"
        sess["token_expires_at"] = 4102444800
        sess["admin_guilds_cache"] = [{"id": "123456789012345678", "permissions": "8"}]
        sess["admin_guilds_cache_at"] = 4102444700

    response = env.client.get("/dashboard/123456789012345678/settings")
    assert response.status_code == 503
    assert response.get_json() == {
        "error": "Unable to verify Discord server permissions. Please try again shortly."
    }


@pytest.mark.parametrize("endpoint", ["token", "identity"])
def test_callback_rejects_malformed_oauth_json_without_session(env, monkeypatch, caplog, endpoint):
    class MalformedResponse:
        status_code = 200

        def json(self):
            raise ValueError("invalid JSON")

    class ValidTokenResponse:
        status_code = 200

        def json(self):
            return {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_in": 3600,
            }

    if endpoint == "token":
        monkeypatch.setattr(auth.requests, "post", lambda *a, **k: MalformedResponse())
        monkeypatch.setattr(auth.requests, "get", lambda *a, **k: pytest.fail("identity lookup must not run"))
    else:
        monkeypatch.setattr(auth.requests, "post", lambda *a, **k: ValidTokenResponse())
        monkeypatch.setattr(auth.requests, "get", lambda *a, **k: MalformedResponse())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43

        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 502
    assert response.get_json() == {
        "error": "Discord authentication is temporarily unavailable"
    }
    assert "Discord OAuth callback exchange unavailable (ValueError)" in caplog.text
    assert "invalid JSON" not in caplog.text
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "refresh_token" not in sess
        assert "token_expires_at" not in sess


@pytest.mark.parametrize("user_id", [None, "", "123", "not-a-snowflake", "1234567890123456", "123456789012345678901", 123456789012345678])
def test_callback_rejects_invalid_discord_user_id(env, monkeypatch, user_id):
    class TokenResponse:
        status_code = 200


        def json(self):
            return {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}

    class UserResponse:
        status_code = 200

        def json(self):
            return {"id": user_id}

    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: TokenResponse())
    monkeypatch.setattr(auth.requests, "get", lambda *a, **k: UserResponse())
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43

        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 502
    assert response.get_json() == {"error": "Invalid Discord user response"}
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "refresh_token" not in sess
        assert "token_expires_at" not in sess


@pytest.mark.parametrize("guild_id", ["12345678901234567", "1234567890123456789", "12345678901234567890"])
def test_guild_id_validation_accepts_supported_snowflake_lengths(guild_id):
    assert auth.GUILD_ID_RE.fullmatch(guild_id)


@pytest.mark.parametrize("guild_id", ["1234567890123456", "123456789012345678901", "invalid", ""])
def test_guild_id_validation_rejects_invalid_snowflake_lengths(guild_id):
    assert not auth.GUILD_ID_RE.fullmatch(guild_id)


@pytest.mark.parametrize("expected_state", [123, ["state"], {"state": "value"}])
def test_callback_rejects_non_string_session_state_without_calling_discord(env, monkeypatch, expected_state):
    called = []
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: called.append(True))
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = expected_state
        sess["oauth_state_created_at"] = auth.time.time()
        sess["oauth_code_verifier"] = "A" * 43

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 403
    assert called == []


@pytest.mark.parametrize("token, expected", [
    ("é" * 40, "é" * 40),
    ("x" * 257, "x" * 257),
    ("valid-csrf-token-" + "x" * 32, "é" * 40),
])
def test_logout_rejects_malformed_csrf_strings_without_500(env, token, expected):
    with env.client.session_transaction() as sess:
        sess["csrf_token"] = expected

    response = env.client.post("/logout", data={"csrf_token": token})
    assert response.status_code == 403


@pytest.mark.parametrize("refresh_token", ["bad token", "bad\\tvalue", "x" * 4097, 123, "valid-refresh-token"])
def test_callback_never_persists_unused_refresh_tokens(env, monkeypatch, refresh_token):
    class TokenResponse:
        status_code = 200

        def json(self):
            return {"access_token": "access", "refresh_token": refresh_token, "expires_in": 3600}

    class UserResponse:
        status_code = 200

        def json(self):
            return {"id": "123456789012345678"}

    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: TokenResponse())
    monkeypatch.setattr(auth.requests, "get", lambda *a, **k: UserResponse())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=valid-state")
    assert response.status_code == 302
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "access"
        assert "refresh_token" not in sess





@pytest.mark.parametrize(
    "presence",
    [
        {"bot_ready": False, "guild_present": False},
        {"bot_ready": True, "guild_present": False},
    ],
)
def test_dashboard_guild_guard_uses_bot_service_and_fails_closed(env, monkeypatch, presence):
    from flask import session

    class FakeBotService:
        def guild_presence(self, guild_id):
            assert guild_id == "123456789012345678"
            return presence

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "123456789012345678", "permissions": "8"}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: FakeBotService())

    @auth.dash_guild_admin_required
    def protected(guild_id):
        return "allowed"

    with env.nexus.api.test_request_context("/dashboard/123456789012345678"):
        session["access_token"] = "valid-access-token"
        response, status = protected("123456789012345678")
        assert status == 403
        assert response.get_json() == {"error": "Bot not present on this server"}


def test_dashboard_guild_guard_denies_guild_without_admin_permission(env, monkeypatch):
    from flask import session

    calls = []
    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "223456789012345678", "permissions": "4"}
    ])
    monkeypatch.setattr(
        auth, "get_bot_service",
        lambda: pytest.fail("BotService must not be queried for a non-admin guild"),
    )

    @auth.dash_guild_admin_required
    def protected(guild_id):
        calls.append(guild_id)
        return "allowed"

    with env.nexus.api.test_request_context("/dashboard/123456789012345678"):
        session["access_token"] = "valid-access-token"
        response, status = protected("123456789012345678")

    assert status == 403
    assert response.get_json() == {"error": "Forbidden"}
    assert calls == []


def test_dashboard_guild_guard_rejects_malformed_id_before_permission_lookup(env, monkeypatch):
    monkeypatch.setattr(
        auth, "get_user_admin_guilds",
        lambda: pytest.fail("Discord permissions must not be queried for malformed IDs"),
    )
    monkeypatch.setattr(
        auth, "get_bot_service",
        lambda: pytest.fail("BotService must not be queried for malformed IDs"),
    )

    @auth.dash_guild_admin_required
    def protected(guild_id):
        return "allowed"

    with env.nexus.api.test_request_context("/dashboard/not-a-snowflake"):
        response, status = protected("not-a-snowflake")

    assert status == 400
    assert response.get_json() == {"error": "Invalid guild id"}


def test_dashboard_guild_guard_allows_present_guild_through_bot_service(env, monkeypatch):
    from flask import session

    class FakeBotService:
        def guild_presence(self, guild_id):
            return {"bot_ready": True, "guild_present": True}

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "123456789012345678", "permissions": "8"}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: FakeBotService())

    @auth.dash_guild_admin_required
    def protected(guild_id):
        return "allowed"

    with env.nexus.api.test_request_context("/dashboard/123456789012345678"):
        session["access_token"] = "valid-access-token"
        assert protected("123456789012345678") == "allowed"






def test_dashboard_guild_guard_returns_generic_503_when_bot_service_is_unavailable(env, monkeypatch, caplog):
    from flask import session

    class BrokenBotService:
        def guild_presence(self, guild_id):
            raise RuntimeError("private bot transport details")

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "123456789012345678", "permissions": "8"}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: BrokenBotService())

    @auth.dash_guild_admin_required
    def protected(guild_id):
        pytest.fail("Protected view must not run when BotService is unavailable")

    with env.nexus.api.test_request_context("/dashboard/123456789012345678"):
        session["access_token"] = "valid-access-token"
        response, status = protected("123456789012345678")

    assert status == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert "Dashboard guild presence check unavailable (RuntimeError)" in caplog.text
    assert "private bot transport details" not in caplog.text


def test_callback_uses_app_injected_discord_http_client(env, monkeypatch):
    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class InjectedHttpClient:
        def __init__(self):
            self.calls = []

        def post(self, url, **kwargs):
            self.calls.append(("POST", url, kwargs))
            return Response(200, {"access_token": "injected-access", "expires_in": 3600})

        def get(self, url, **kwargs):
            self.calls.append(("GET", url, kwargs))
            return Response(200, {"id": "123456789012345678", "username": "worker-user"})

    client = InjectedHttpClient()
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "injected-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get("/callback?code=authorization-code&state=injected-state")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert [call[0] for call in client.calls] == ["POST", "GET"]
    assert client.calls[0][2]["timeout"] == 10
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "injected-access"
        assert sess["dash_user"]["username"] == "worker-user"


def test_expired_session_is_cleared_even_if_backend_revoke_fails(env, monkeypatch, caplog):
    def fail_revoke(_session):
        raise RuntimeError("session store unavailable")

    monkeypatch.setattr(env.nexus.api.session_interface, "revoke_session", fail_revoke, raising=False)
    with env.client.session_transaction() as sess:
        sess["access_token"] = "expired-access"
        sess["token_expires_at"] = 1

    response = env.client.get("/dashboard/111/settings")
    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert not sess
    assert "Expired dashboard session revocation unavailable (RuntimeError)" in caplog.text
    assert "session store unavailable" not in caplog.text


def test_discord_401_clears_session_even_if_backend_revoke_fails(env, monkeypatch, caplog):
    class UnauthorizedResponse:
        status_code = 401

    def fail_revoke(_session):
        raise RuntimeError("session store unavailable")

    monkeypatch.setattr(env.nexus.api.session_interface, "revoke_session", fail_revoke, raising=False)
    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: UnauthorizedResponse())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "invalid-access"
        sess["token_expires_at"] = 4102444800
        sess["csrf_token"] = "expected-csrf-token-" + "x" * 32

    response = env.client.get("/dashboard/123456789012345678/settings")
    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert not sess
    assert "Discord unauthorized session revocation unavailable (RuntimeError)" in caplog.text
    assert "session store unavailable" not in caplog.text


def test_callback_fails_closed_when_session_rotation_fails(env, monkeypatch, caplog):
    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class OAuthClient:
        def post(self, url, **kwargs):
            return Response(200, {"access_token": "must-not-be-saved", "refresh_token": "valid-refresh-token", "expires_in": 3600})

        def get(self, url, **kwargs):
            return Response(200, {"id": "123456789012345678"})

    def fail_rotation(_session):
        raise RuntimeError("session store unavailable")

    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", OAuthClient())
    monkeypatch.setattr(env.nexus.api.session_interface, "rotate_session", fail_rotation, raising=False)
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "rotation-failure-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()
        sess["oauth_intent"] = "google_link"
        sess["link_discord_user_id"] = "123456789012345678"
        sess["pre_auth_data"] = "must-be-cleared"

    response = env.client.get(
        "/callback?code=authorization-code&state=rotation-failure-state"
    )

    assert response.status_code == 503
    assert response.get_json() == {"error": "OAuth session storage unavailable"}
    with env.client.session_transaction() as sess:
        assert not sess
        assert "access_token" not in sess
        assert "csrf_token" not in sess
    assert "Google account-link session rotation unavailable (RuntimeError)" in caplog.text
    assert "session store unavailable" not in caplog.text


def test_callback_fails_closed_when_server_side_oauth_state_consumption_fails(env, monkeypatch, caplog):
    from flask.sessions import SecureCookieSessionInterface

    class UnavailableSessionInterface(SecureCookieSessionInterface):
        def consume_oauth_state(self, session, expected_state):
            raise RuntimeError("session storage unavailable")

    calls = []
    monkeypatch.setattr(
        auth.requests,
        "post",
        lambda *args, **kwargs: calls.append("token exchange"),
    )
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_state_created_at"] = auth.time.time()
        sess["oauth_code_verifier"] = "A" * 43

    original_interface = env.nexus.api.session_interface
    env.nexus.api.session_interface = UnavailableSessionInterface()
    try:
        response = env.client.get(
            "/callback?code=authorization-code&state=valid-state"
        )
    finally:
        # The test app is shared by this suite; never leak the injected backend.
        env.nexus.api.session_interface = original_interface

    assert response.status_code == 503
    assert response.get_json() == {
        "error": "OAuth session storage unavailable"
    }
    assert "OAuth session state consumption unavailable (RuntimeError)" in caplog.text
    assert "session storage unavailable" not in caplog.text
    assert calls == []
    with env.client.session_transaction() as sess:
        assert "oauth_state" not in sess
        assert "oauth_code_verifier" not in sess
        assert "access_token" not in sess



def test_dashboard_permissions_fail_closed_when_injected_discord_transport_raises(env, monkeypatch, caplog):
    from flask import session

    def fail_request(*args, **kwargs):
        raise RuntimeError("private transport diagnostics")

    monkeypatch.setitem(
        env.nexus.api.config,
        "DISCORD_HTTP_CLIENT",
        type("BrokenDiscordClient", (), {"get": staticmethod(fail_request)})(),
    )
    with env.nexus.api.test_request_context("/dashboard"):
        session["access_token"] = "valid-access-token"
        assert auth.get_user_admin_guilds() is None
    assert "Discord permission lookup transport unavailable (RuntimeError)" in caplog.text
    assert "private transport diagnostics" not in caplog.text


def test_discord_login_survives_and_sanitizes_audit_failure(env, monkeypatch, capsys):
    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class OAuthClient:
        def post(self, url, **kwargs):
            return Response(200, {
                "access_token": "discord-access",
                "expires_in": 3600,
            })

        def get(self, url, **kwargs):
            return Response(200, {
                "id": "123456789012345678",
                "username": "nexus-user",
            })

    class AuditUnavailableService:
        def api_record_audit(self, *_args, **_kwargs):
            raise RuntimeError("private audit database diagnostics")

    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", OAuthClient())
    monkeypatch.setattr(auth, "get_bot_service", lambda: AuditUnavailableService())
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "audit-failure-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()

    response = env.client.get(
        "/callback?code=authorization-code&state=audit-failure-state"
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "discord-access"
        assert sess["dash_user"]["id"] == "123456789012345678"
        assert sess["csrf_token"]
    output = capsys.readouterr().out
    assert "Discord dashboard login audit failed" in output
    assert "RuntimeError" in output
    assert "private audit database diagnostics" not in output



def test_authenticated_login_page_survives_and_sanitizes_login_history_failure(env, monkeypatch, caplog):
    class Service:
        def available_guild_ids(self, guild_ids):
            return guild_ids

        def api_audit_snapshot(self, guild_id, limit=20):
            raise RuntimeError("private audit database connection details")

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "234567890123456789", "name": "Nexus Test Server", "owner": True}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: Service())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid-access-token"
        sess["token_expires_at"] = auth.time.time() + 3600
        sess["dash_user"] = {"id": "123456789012345678", "username": "loris",
                            "global_name": "Loris", "avatar": "a1b2c3"}

    response = env.client.get("/login")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Loris" in body and "Nexus Test Server" in body
    assert "No recent sign-in history is available yet." in body
    assert "Dashboard login history unavailable (RuntimeError)" in caplog.text
    assert "private audit database connection details" not in caplog.text


def test_discord_callback_rotation_failure_is_logged_safely(env, monkeypatch, caplog):
    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class OAuthClient:
        def post(self, url, **kwargs):
            return Response(200, {"access_token": "must-not-be-saved", "expires_in": 3600})

        def get(self, url, **kwargs):
            return Response(200, {"id": "123456789012345678"})

    def fail_rotation(_session):
        raise RuntimeError("private session backend diagnostics")

    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", OAuthClient())
    monkeypatch.setattr(
        env.nexus.api.session_interface, "rotate_session", fail_rotation, raising=False
    )
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "discord-rotation-failure-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()
        sess["pre_auth_data"] = "must-be-cleared"

    response = env.client.get(
        "/callback?code=authorization-code&state=discord-rotation-failure-state"
    )

    assert response.status_code == 503
    assert response.get_json() == {"error": "OAuth session storage unavailable"}
    with env.client.session_transaction() as sess:
        assert not sess
        assert "access_token" not in sess
        assert "csrf_token" not in sess
    assert "Discord OAuth session rotation unavailable (RuntimeError)" in caplog.text
    assert "private session backend diagnostics" not in caplog.text


def test_google_account_link_start_failure_is_logged_safely(env, monkeypatch, caplog):
    import web.account as account

    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class OAuthClient:
        def post(self, url, **kwargs):
            return Response(200, {
                "access_token": "discord-access",
                "refresh_token": "valid-refresh-token",
                "expires_in": 3600,
            })

        def get(self, url, **kwargs):
            return Response(200, {
                "id": "123456789012345678",
                "username": "nexus-user",
            })

    class BrokenAccountService:
        def account_create_pending_google_link(self, *_args, **_kwargs):
            raise RuntimeError("private Google link database diagnostics")

    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", OAuthClient())
    monkeypatch.setitem(env.nexus.api.config, "GOOGLE_CLIENT_ID", "google-client")
    monkeypatch.setitem(env.nexus.api.config, "GOOGLE_CLIENT_SECRET", "google-secret")
    monkeypatch.setitem(
        env.nexus.api.config, "GOOGLE_REDIRECT_URI", "https://nexus.example/google/callback"
    )
    monkeypatch.setitem(
        env.nexus.api.config, "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY", "test-encryption-key"
    )
    monkeypatch.setattr(account, "get_bot_service", lambda: BrokenAccountService())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "google-start-failure-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = auth.time.time()
        sess["oauth_intent"] = "google_link"
        sess["link_discord_user_id"] = "123456789012345678"
        sess["pre_auth_data"] = "must-be-cleared"

    response = env.client.get(
        "/callback?code=authorization-code&state=google-start-failure-state"
    )

    assert response.status_code == 503
    assert response.get_json() == {"error": "Unable to start Google account linking"}
    with env.client.session_transaction() as sess:
        assert not sess
        assert "access_token" not in sess
        assert "csrf_token" not in sess
    assert "Google account-link authorization start unavailable (RuntimeError)" in caplog.text
    assert "private Google link database diagnostics" not in caplog.text


def test_authenticated_login_page_reports_server_selection_failure_safely(env, monkeypatch, caplog):
    class BrokenService:
        def available_guild_ids(self, guild_ids):
            raise RuntimeError("private bot service diagnostics")

    monkeypatch.setattr(auth, "get_user_admin_guilds", lambda: [
        {"id": "234567890123456789", "name": "Nexus Test Server", "owner": True}
    ])
    monkeypatch.setattr(auth, "get_bot_service", lambda: BrokenService())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "valid-access-token"
        sess["token_expires_at"] = auth.time.time() + 3600
        sess["dash_user"] = {"id": "123456789012345678", "username": "loris"}

    response = env.client.get("/login")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Nexus service is temporarily unavailable. Please retry." in body
    assert "Dashboard server selection service unavailable (RuntimeError)" in caplog.text
    assert "private bot service diagnostics" not in caplog.text


def test_google_authentication_routes_and_login_option_are_removed(env):
    login = env.client.get("/login")
    assert login.status_code == 200
    assert b"Continue with Google" not in login.data
    assert env.client.get("/login/google").status_code == 404
    assert env.client.get("/account").status_code == 404
    assert env.client.post("/account/google/link").status_code == 404
    assert env.client.get("/account/google/callback").status_code == 404
    assert env.client.post("/account/google/unlink").status_code == 404
