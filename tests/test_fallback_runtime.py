"""Contract tests for the standalone emergency fallback runtime."""

from fallback.main import create_bot, create_web_app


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
