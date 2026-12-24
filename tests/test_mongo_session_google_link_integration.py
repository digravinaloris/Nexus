"""MongoDB-backed session integration coverage for optional Google account linking."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import mongomock
import pytest

import web.account as account_module
from nexus_runtime.session_runtime import create_mongo_session_interface
from web.app_factory import create_web_app


COOKIE = "__Host-nexus_session"
SESSION_KEY = b"g" * 32
TEST_USER_IDENTIFIER = "1234567890" + "12345678"


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeOAuthTransport:
    def __init__(self):
        self.discord_token_requests = []
        self.google_token_requests = []
        self.identity_requests = []

    def post(self, url, **kwargs):
        parsed_url = urlparse(url)
        if (
            parsed_url.scheme == "https"
            and parsed_url.hostname == "discord.com"
            and parsed_url.path.endswith("/oauth2/token")
        ):
            self.discord_token_requests.append(kwargs)
            return FakeResponse(
                200,
                {
                    "access_token": "discord-linked-session-access-token",
                    "refresh_token": "discord-refresh-token-for-link",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        if url == "https://oauth2.googleapis.com/token":
            self.google_token_requests.append(kwargs)
            return FakeResponse(200, {"id_token": "fake-google-id-token"})
        raise AssertionError(f"Unexpected OAuth POST target: {url}")

    def get(self, url, **kwargs):
        parsed_url = urlparse(url)
        assert (
            parsed_url.scheme == "https"
            and parsed_url.hostname == "discord.com"
            and parsed_url.path.endswith("/users/@me")
        )
        self.identity_requests.append(kwargs)
        return FakeResponse(
            200,
            {
                "id": TEST_USER_IDENTIFIER,
                "username": "google-link-integration-user",
                "global_name": "Google Link Integration",
            },
        )


class FakeBotService:
    def __init__(self):
        self.pending_links = {}
        self.completed_link = None

    def account_create_pending_google_link(
        self,
        discord_user_id,
        state,
        nonce,
        verifier,
        refresh_token,
        ttl_seconds,
    ):
        self.pending_links[state] = {
            "discord_user_id": discord_user_id,
            "nonce_digest": hashlib.sha256(nonce.encode("ascii")).hexdigest(),
            "verifier": verifier,
            "refresh_token": refresh_token,
            "ttl_seconds": ttl_seconds,
        }

    def account_pending_google_discord_user_id(self, state):
        pending = self.pending_links.get(state)
        return pending["discord_user_id"] if pending else None

    def account_pending_google_nonce_digest(self, state):
        pending = self.pending_links.get(state)
        return pending["nonce_digest"] if pending else None

    def account_pending_google_code_verifier(self, state):
        pending = self.pending_links.get(state)
        return pending["verifier"] if pending else None

    def account_complete_pending_google_link(self, state, issuer, subject):
        pending = self.pending_links.get(state)
        if pending is None:
            return None
        self.completed_link = {
            "discord_user_id": pending["discord_user_id"],
            "issuer": issuer,
            "subject": subject,
            "refresh_token": pending["refresh_token"],
        }
        del self.pending_links[state]
        return self.completed_link["discord_user_id"]


def build_app():
    database = mongomock.MongoClient().discordbot
    transport = FakeOAuthTransport()
    service = FakeBotService()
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
            "SECRET_KEY": "mongo-session-google-link-integration-test",
            "DISCORD_CLIENT_ID": "discord-integration-client-id",
            "DISCORD_CLIENT_SECRET": "discord-integration-client-secret",
            "DISCORD_REDIRECT_URI": "https://localhost/callback",
            "DISCORD_HTTP_CLIENT": transport,
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": "configured-test-key",
            "GOOGLE_CLIENT_ID": "google-integration-client-id",
            "GOOGLE_CLIENT_SECRET": "google-integration-client-secret",
            "GOOGLE_REDIRECT_URI": "https://localhost/account/google/callback",
        },
        session_interface=interface,
        require_server_side_sessions=True,
    )

    @app.get("/test/authenticate")
    def test_authenticate():
        from flask import jsonify, session

        session["access_token"] = "existing-discord-access-token"
        session["token_expires_at"] = time.time() + 3600
        session["dash_user"] = {
            "id": TEST_USER_IDENTIFIER,
            "username": "existing-discord-user",
        }
        session["csrf_token"] = "C" * 43
        return jsonify({"authenticated": True})

    return app, database, interface, transport, service


def cookie_value(client):
    cookie = client.get_cookie(COOKIE, domain="localhost")
    return cookie.value if cookie else None


def test_google_link_reauthorization_uses_mongo_session_and_keeps_refresh_token_server_side(monkeypatch):
    app, database, interface, transport, service = build_app()
    monkeypatch.setattr(account_module, "get_bot_service", lambda: service)
    monkeypatch.setattr(
        account_module,
        "verify_google_id_token",
        lambda encoded, *, audience, expected_nonce_digest: {
            "issuer": "https://accounts.google.com",
            "subject": "google-subject-987654",
        },
    )
    client = app.test_client()

    authenticated = client.get("/test/authenticate", base_url="https://localhost")
    assert authenticated.status_code == 200
    initial_cookie = cookie_value(client)
    assert initial_cookie is not None
    initial_hash = interface._hash_sid(initial_cookie)

    link_start = client.post(
        "/account/google/link",
        data={"csrf_token": "C" * 43},
        base_url="https://localhost",
    )
    assert link_start.status_code == 302
    assert "discord.com/api/oauth2/authorize" in link_start.headers["Location"]
    discord_state = parse_qs(urlparse(link_start.headers["Location"]).query)["state"][0]

    discord_callback = client.get(
        "/callback",
        query_string={
            "code": "valid-discord-link-authorization-code",
            "state": discord_state,
        },
        base_url="https://localhost",
    )
    assert discord_callback.status_code == 302
    assert "accounts.google.com/o/oauth2/v2/auth" in discord_callback.headers["Location"]
    assert len(transport.discord_token_requests) == 1
    assert len(transport.identity_requests) == 1

    google_query = parse_qs(urlparse(discord_callback.headers["Location"]).query)
    google_state = google_query["state"][0]
    assert google_query["scope"] == ["openid"]
    assert google_query["code_challenge_method"] == ["S256"]
    assert google_query["code_challenge"]

    pending = service.pending_links[google_state]
    assert pending["discord_user_id"] == TEST_USER_IDENTIFIER
    assert pending["refresh_token"] == "discord-refresh-token-for-link"
    assert pending["ttl_seconds"] == 600

    authenticated_cookie = cookie_value(client)
    assert authenticated_cookie is not None
    assert authenticated_cookie != initial_cookie
    authenticated_hash = interface._hash_sid(authenticated_cookie)

    initial_record = database.web_sessions.find_one({"session_hash": initial_hash})
    assert initial_record["revoked_at"] is not None
    active_record = database.web_sessions.find_one({
        "session_hash": authenticated_hash,
        "revoked_at": None,
    })
    assert active_record is not None
    payload = interface._decrypt(active_record)
    assert payload["dash_user"]["id"] == TEST_USER_IDENTIFIER
    assert payload["access_token"] == "discord-linked-session-access-token"
    assert "refresh_token" not in payload

    google_callback = client.get(
        "/account/google/callback",
        query_string={
            "code": "valid-google-link-authorization-code",
            "state": google_state,
        },
        base_url="https://localhost",
    )
    assert google_callback.status_code == 302
    assert google_callback.headers["Location"].endswith("/account")
    assert len(transport.google_token_requests) == 1
    assert service.completed_link == {
        "discord_user_id": TEST_USER_IDENTIFIER,
        "issuer": "https://accounts.google.com",
        "subject": "google-subject-987654",
        "refresh_token": "discord-refresh-token-for-link",
    }
    assert service.pending_links == {}



def test_fake_transport_rejects_lookalike_discord_hosts():
    transport = FakeOAuthTransport()

    with pytest.raises(AssertionError, match="Unexpected OAuth POST target"):
        transport.post("https://discord.com.attacker.invalid/api/oauth2/token")
