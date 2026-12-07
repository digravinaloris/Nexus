from urllib.parse import parse_qs, urlparse

from web.app_factory import create_web_app


class AccountBotService:
    def account_google_link_status(self, discord_user_id):
        return {"linked": False, "linked_at": None}


def make_app():
    return create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=AccountBotService(),
    )


def authenticate(client):
    with client.session_transaction() as state:
        state["access_token"] = "discord-access-token"
        state["token_expires_at"] = 2_000_000_000
        state["dash_user"] = {"id": "123456789012345678", "username": "loris"}
        state["csrf_token"] = "a" * 43


def test_account_page_requires_discord_authentication():
    response = make_app().test_client().get("/account")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_account_page_shows_optional_google_link_state():
    client = make_app().test_client()
    authenticate(client)
    response = client.get("/account")
    assert response.status_code == 200
    assert b"Associate Google" in response.data
    assert b"never matches accounts by email" in response.data


def test_link_start_requires_csrf():
    client = make_app().test_client()
    authenticate(client)
    response = client.post("/account/google/link")
    assert response.status_code == 400


def test_link_start_forces_discord_reauthorization_and_pkce():
    client = make_app().test_client()
    authenticate(client)
    response = client.post(
        "/account/google/link",
        data={"csrf_token": "a" * 43},
        follow_redirects=False,
    )
    assert response.status_code == 302
    target = urlparse(response.headers["Location"])
    assert target.netloc == "discord.com"
    params = parse_qs(target.query)
    assert params["scope"] == ["identify"]
    assert params["prompt"] == ["consent"]
    assert params["code_challenge_method"] == ["S256"]
    assert len(params["state"][0]) >= 32
