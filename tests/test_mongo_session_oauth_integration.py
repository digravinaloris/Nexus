"""End-to-end OAuth lifecycle tests using the MongoDB-backed Flask sessions."""

import base64
import json
from urllib.parse import parse_qs, urlparse

import mongomock

from nexus_runtime.session_runtime import create_mongo_session_interface
from web.app_factory import create_web_app


COOKIE = "__Host-nexus_session"
SESSION_KEY = b"s" * 32


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeDiscordTransport:
    def __init__(self):
        self.token_requests = []
        self.identity_requests = []

    def post(self, url, **kwargs):
        assert url.endswith("/oauth2/token")
        self.token_requests.append(kwargs)
        return FakeResponse(
            200,
            {
                "access_token": "nexus-integration-access-token",
                "expires_in": 3600,
                "token_type": "Bearer",
            },
        )

    def get(self, url, **kwargs):
        assert url.endswith("/users/@me")
        self.identity_requests.append(kwargs)
        return FakeResponse(
            200,
            {
                "id": "123456789012345678",
                "username": "session-integration-user",
                "global_name": "Session Integration",
            },
        )


def build_app():
    database = mongomock.MongoClient().discordbot
    transport = FakeDiscordTransport()
    interface = create_mongo_session_interface(
        db_getter=lambda: database,
        environ={
            "NEXUS_SESSION_BACKEND": "mongodb",
            "NEXUS_SESSION_KEYRING_JSON": json.dumps(
                {"1": base64.b64encode(SESSION_KEY).decode("ascii")}
            ),
            "NEXUS_SESSION_ACTIVE_KEY_VERSION": "1",
            "NEXUS_SESSION_IDLE_TIMEOUT_SECONDS": "300",
            "NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS": "3600",
        },
    )
    app = create_web_app(
        environ={},
        config={
            "SECRET_KEY": "mongo-session-oauth-integration-test",
            "DISCORD_CLIENT_ID": "integration-client-id",
            "DISCORD_CLIENT_SECRET": "integration-client-secret",
            "DISCORD_REDIRECT_URI": "https://localhost/callback",
            "DISCORD_HTTP_CLIENT": transport,
        },
        session_interface=interface,
        require_server_side_sessions=True,
    )
    return app, database, interface, transport


def cookie_value(client):
    cookie = client.get_cookie(COOKIE, domain="localhost")
    return cookie.value if cookie else None


def test_discord_oauth_login_rotates_opaque_session_and_logout_revokes_it():
    app, database, interface, transport = build_app()
    client = app.test_client()

    login_response = client.get("/login/discord", base_url="https://localhost")
    assert login_response.status_code == 302
    assert "discord.com/api/oauth2/authorize" in login_response.headers["Location"]

    authorization_query = parse_qs(urlparse(login_response.headers["Location"]).query)
    state = authorization_query["state"][0]
    assert authorization_query["code_challenge_method"] == ["S256"]
    assert authorization_query["code_challenge"]

    pre_auth_cookie = cookie_value(client)
    assert pre_auth_cookie is not None
    assert len(pre_auth_cookie) == 43
    pre_auth_hash = interface._hash_sid(pre_auth_cookie)

    callback_response = client.get(
        "/callback",
        query_string={"code": "valid-authorization-code", "state": state},
        base_url="https://localhost",
    )
    assert callback_response.status_code == 302
    assert callback_response.headers["Location"].endswith("/login")
    assert len(transport.token_requests) == 1
    assert len(transport.identity_requests) == 1
    assert transport.token_requests[0]["data"]["code_verifier"]

    authenticated_cookie = cookie_value(client)
    assert authenticated_cookie is not None
    assert authenticated_cookie != pre_auth_cookie
    assert "nexus-integration-access-token" not in authenticated_cookie

    old_record = database.web_sessions.find_one({"session_hash": pre_auth_hash})
    assert old_record is not None
    assert old_record["revoked_at"] is not None

    authenticated_hash = interface._hash_sid(authenticated_cookie)
    active_record = database.web_sessions.find_one({
        "session_hash": authenticated_hash,
        "revoked_at": None,
    })
    assert active_record is not None
    payload = interface._decrypt(active_record)
    assert payload["access_token"] == "nexus-integration-access-token"
    assert payload["dash_user"]["id"] == "123456789012345678"
    assert "csrf_token" in payload
    assert "oauth_state" not in payload
    assert "oauth_code_verifier" not in payload

    logout_response = client.post(
        "/logout",
        data={"csrf_token": payload["csrf_token"]},
        base_url="https://localhost",
    )
    assert logout_response.status_code == 302
    assert logout_response.headers["Location"].endswith("/login")
    assert cookie_value(client) is None

    logged_out_record = database.web_sessions.find_one({
        "session_hash": authenticated_hash,
    })
    assert logged_out_record["revoked_at"] is not None


def test_callback_replay_does_not_exchange_a_second_authorization_code():
    app, database, interface, transport = build_app()
    client = app.test_client()

    login_response = client.get("/login/discord", base_url="https://localhost")
    state = parse_qs(urlparse(login_response.headers["Location"]).query)["state"][0]
    cookie = cookie_value(client)
    session_hash = interface._hash_sid(cookie)

    first = client.get(
        "/callback",
        query_string={"code": "valid-authorization-code", "state": state},
        base_url="https://localhost",
    )
    assert first.status_code == 302
    assert len(transport.token_requests) == 1

    replay = client.get(
        "/callback",
        query_string={"code": "another-authorization-code", "state": state},
        base_url="https://localhost",
    )
    assert replay.status_code == 403
    assert replay.get_json() == {"error": "Invalid state"}
    assert len(transport.token_requests) == 1

    original_record = database.web_sessions.find_one({"session_hash": session_hash})
    assert original_record["revoked_at"] is not None
