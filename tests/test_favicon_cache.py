"""Regression tests for the public favicon cache contract."""


def test_favicon_uses_a_bounded_public_cache(env):
    response = env.client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.headers["Cache-Control"] == "public, max-age=86400"
    response.close()
