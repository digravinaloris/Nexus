"""Regression tests for the Flask request-body size boundary."""

from web.app_factory import create_web_app


def _app(**overrides):
    config = {
        "SECRET_KEY": "request-limit-test-secret",
        "DISCORD_CLIENT_ID": "test-client",
        "DISCORD_CLIENT_SECRET": "test-secret",
        "DISCORD_REDIRECT_URI": "http://localhost/callback",
    }
    config.update(overrides)
    return create_web_app(config=config)


def test_web_app_sets_a_bounded_default_request_body_size():
    app = _app()

    assert app.config["MAX_CONTENT_LENGTH"] == 2 * 1024 * 1024


def test_web_app_rejects_request_bodies_over_the_configured_limit():
    app = _app(MAX_CONTENT_LENGTH=128)
    client = app.test_client()

    response = client.post(
        "/dashboard/lang/fr",
        data=b"x" * 129,
        content_type="application/x-www-form-urlencoded",
    )

    assert response.status_code == 413
