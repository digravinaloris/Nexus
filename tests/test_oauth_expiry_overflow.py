"""Regression tests for overflow-safe OAuth token expiration handling."""

import time

import pytest

import web.auth as auth
from web.oauth_utils import is_finite_number


@pytest.mark.parametrize("value", [10**1000, -(10**1000)])
def test_finite_number_accepts_arbitrarily_large_finite_integers(value):
    assert is_finite_number(value)


@pytest.mark.parametrize("value", [True, "123", float("nan"), float("inf"), float("-inf")])
def test_finite_number_rejects_non_numeric_or_non_finite_values(value):
    assert not is_finite_number(value)


@pytest.mark.parametrize("expires_at", [10**1000, -(10**1000)])
def test_dashboard_rejects_extreme_session_expiry_without_overflow(env, expires_at):
    with env.client.session_transaction() as sess:
        sess["access_token"] = "must-not-authenticate"
        sess["token_expires_at"] = expires_at

    response = env.client.get("/dashboard/111/settings")

    assert response.status_code in (301, 302)
    assert response.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "token_expires_at" not in sess


def test_callback_caps_extremely_large_finite_token_lifetime(env, monkeypatch):
    class TokenResponse:
        status_code = 200

        def json(self):
            return {"access_token": "access", "expires_in": 10**1000}

    class UserResponse:
        status_code = 200

        def json(self):
            return {"id": "123456789012345678"}

    monkeypatch.setattr(auth.requests, "post", lambda *args, **kwargs: TokenResponse())
    monkeypatch.setattr(auth.requests, "get", lambda *args, **kwargs: UserResponse())

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "large-expiry-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = time.time()

    started_at = time.time()
    response = env.client.get(
        "/callback?code=authorization-code&state=large-expiry-state"
    )

    assert response.status_code == 302
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "access"
        assert started_at < sess["token_expires_at"] <= started_at + 86401


@pytest.mark.parametrize("expires_in", [float("nan"), float("inf"), float("-inf")])
def test_callback_rejects_non_finite_token_lifetime(env, monkeypatch, expires_in):
    class TokenResponse:
        status_code = 200

        def json(self):
            return {"access_token": "access", "expires_in": expires_in}

    calls = []
    monkeypatch.setattr(auth.requests, "post", lambda *args, **kwargs: TokenResponse())
    monkeypatch.setattr(
        auth.requests,
        "get",
        lambda *args, **kwargs: calls.append(True),
    )

    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "nonfinite-expiry-state"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = time.time()

    response = env.client.get(
        "/callback?code=authorization-code&state=nonfinite-expiry-state"
    )

    assert response.status_code == 502
    assert calls == []
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess
        assert "token_expires_at" not in sess
