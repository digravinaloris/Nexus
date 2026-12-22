"""Public verification page presentation and logging contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_verification_form_preserves_turnstile_and_post_contract():
    template = (ROOT / "templates" / "verify.html").read_text(encoding="utf-8")
    assert '<form method="POST"' in template
    assert 'class="cf-turnstile"' in template
    assert 'data-sitekey="{{ site_key }}"' in template
    assert 'data-theme="auto"' in template
    assert "challenges.cloudflare.com/turnstile/v0/api.js" in template
    assert 'name="referrer"' in template
    assert "{{ guild_name }}" in template
    assert "{{ attempts_left }}" in template
    assert "{{ error }}" in template


def test_verification_result_keeps_dynamic_context_and_referrer_policy():
    template = (ROOT / "templates" / "verify_message.html").read_text(encoding="utf-8")
    assert "{{ title }}" in template
    assert "{{ message }}" in template
    assert 'name="referrer"' in template


def test_verification_pages_use_responsive_oled_styles():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".public-verify-page" in layout
    assert ".public-verify-card" in layout
    assert "@media (max-width: 520px)" in layout
    assert "linear-gradient" not in layout


def test_verification_grant_failure_logs_exception_type_only(monkeypatch, capsys):
    from web import verify
    from web.app_factory import create_web_app

    class Service:
        def verify_get_valid_challenge(self, token):
            return {"guild_id": "123", "user_id": "456", "attempts": 0, "max_attempts": 3}

        def verify_mark_used(self, token):
            return True

        def api_grant_verified(self, guild_id, user_id):
            raise RuntimeError("sensitive-provider-response=do-not-log")

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (True, "success"))
    monkeypatch.setattr(verify, "get_bot_service", lambda: Service())

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "valid-turnstile-token"},
    )

    output = capsys.readouterr().out
    assert response.status_code == 500
    assert "[VERIFY] grant_verified failed (RuntimeError)" in output
    assert "sensitive-provider-response" not in output
