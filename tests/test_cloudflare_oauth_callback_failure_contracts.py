"""Negative-path callback contracts for the injected Cloudflare OAuth transport."""
import time

import web.auth as auth


class Response:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class OAuthClient:
    def __init__(self, token_response, user_response=None):
        self.token_response = token_response
        self.user_response = user_response
        self.calls = []

    def post(self, url, *, data, headers, timeout, allow_redirects):
        assert allow_redirects is False
        self.calls.append(("post", url))
        return self.token_response

    def get(self, url, *, headers, timeout, allow_redirects):
        assert allow_redirects is False
        self.calls.append(("get", url))
        return self.user_response


def seed_callback_session(client):
    with client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = time.time()


def assert_unauthenticated(client):
    with client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "dash_user" not in sess
        assert "csrf_token" not in sess


def test_callback_rejects_non_200_token_exchange(env, monkeypatch):
    client = OAuthClient(Response(400, {"error": "invalid_grant"}))
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 400
    assert response.get_json() == {"error": "Token exchange failed"}
    assert client.calls == [("post", "https://discord.com/api/oauth2/token")]
    assert_unauthenticated(env.client)


def test_callback_rejects_malformed_token_payload(env, monkeypatch):
    client = OAuthClient(Response(200, {"access_token": "bad token", "expires_in": 3600}))
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Invalid token response"}
    assert client.calls == [("post", "https://discord.com/api/oauth2/token")]
    assert_unauthenticated(env.client)


def test_callback_rejects_invalid_token_expiration(env, monkeypatch):
    client = OAuthClient(Response(200, {"access_token": "valid-token", "expires_in": True}))
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Invalid token expiration"}
    assert client.calls == [("post", "https://discord.com/api/oauth2/token")]
    assert_unauthenticated(env.client)


def test_callback_rejects_failed_user_lookup(env, monkeypatch):
    client = OAuthClient(
        Response(200, {"access_token": "valid-token", "expires_in": 3600}),
        Response(503, {"error": "temporarily unavailable"}),
    )
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Discord user lookup failed"}
    assert [call[0] for call in client.calls] == ["post", "get"]
    assert_unauthenticated(env.client)


def test_callback_rejects_invalid_user_identity(env, monkeypatch):
    client = OAuthClient(
        Response(200, {"access_token": "valid-token", "expires_in": 3600}),
        Response(200, {"id": "not-a-snowflake", "username": "oauth-user"}),
    )
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Invalid Discord user response"}
    assert [call[0] for call in client.calls] == ["post", "get"]
    assert_unauthenticated(env.client)
