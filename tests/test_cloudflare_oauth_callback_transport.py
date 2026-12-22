"""End-to-end callback tests using the injected OAuth HTTP transport."""
import time

import web.auth as auth


class Response:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class OAuthClient:
    def __init__(self):
        self.calls = []

    def post(self, url, *, data, headers, timeout, allow_redirects):
        assert allow_redirects is False
        self.calls.append(("post", url, data, headers, timeout))
        return Response(200, {"access_token": "safe-token_123", "expires_in": 3600})

    def get(self, url, *, headers, timeout, allow_redirects):
        assert allow_redirects is False
        self.calls.append(("get", url, headers, timeout))
        return Response(200, {"id": "123456789012345678", "username": "oauth-user"})


def seed_callback_session(client):
    with client.session_transaction() as sess:
        sess["oauth_state"] = "valid-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = time.time()


def test_callback_uses_injected_transport_for_token_and_identity(env, monkeypatch):
    client = OAuthClient()
    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", client)
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    assert [call[0] for call in client.calls] == ["post", "get"]
    token_call, user_call = client.calls
    assert token_call[1] == "https://discord.com/api/oauth2/token"
    assert token_call[2]["grant_type"] == "authorization_code"
    assert token_call[2]["code_verifier"] == "A" * 43
    assert token_call[3] == {"Content-Type": "application/x-www-form-urlencoded"}
    assert token_call[4] == 10
    assert user_call[1] == "https://discord.com/api/users/@me"
    assert user_call[2] == {"Authorization": "Bearer safe-token_123"}
    assert user_call[3] == 10
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "safe-token_123"
        assert sess["dash_user"]["id"] == "123456789012345678"
        assert len(sess["csrf_token"]) >= 32
        assert "oauth_state" not in sess
        assert "oauth_code_verifier" not in sess


def test_callback_transport_error_fails_closed_and_never_authenticates(env, monkeypatch):
    class BrokenTransport:
        def post(self, *args, **kwargs):
            raise auth.OAuthTransportError("network failure")

        def get(self, *args, **kwargs):
            raise AssertionError("identity lookup must not run after failed token exchange")

    monkeypatch.setitem(env.nexus.api.config, "DISCORD_HTTP_CLIENT", BrokenTransport())
    seed_callback_session(env.client)

    response = env.client.get("/callback?code=authorization-code&state=valid-state")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Discord authentication is temporarily unavailable"}
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "dash_user" not in sess
        assert "csrf_token" not in sess
        assert not sess
