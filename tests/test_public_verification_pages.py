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


def test_verification_uses_token_bound_form_and_completion(monkeypatch):
    from web import verify
    from web.app_factory import create_web_app

    class Service:
        def verify_challenge_form_snapshot(self, token):
            assert token == "challenge-token"
            return {"guild_id": "123", "attempts_left": 2}

        def verify_complete(self, token):
            assert token == "challenge-token"
            return {"granted": True, "error": None}

        def guild_name(self, guild_id):
            assert guild_id == "123"
            return "Test Server"

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (True, "success"))
    monkeypatch.setattr(verify, "get_bot_service", lambda: Service())

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "valid-turnstile-token"},
    )
    assert response.status_code == 200
    assert "You&#39;re verified" in response.get_data(as_text=True)


def test_failed_turnstile_check_counts_attempt_and_refreshes_safe_snapshot(monkeypatch):
    from web import verify
    from web.app_factory import create_web_app

    calls = []

    class Service:
        def verify_challenge_form_snapshot(self, token):
            calls.append(("snapshot", token))
            return {"guild_id": "123", "attempts_left": 1}

        def verify_record_failed_attempt(self, token):
            calls.append(("failed", token))
            return 2

        def guild_name(self, guild_id):
            return "Test Server"

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (False, "invalid"))
    monkeypatch.setattr(verify, "get_bot_service", lambda: Service())

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "invalid-turnstile-token"},
    )
    assert response.status_code == 400
    assert "The check failed" in response.get_data(as_text=True)
    assert calls == [
        ("snapshot", "challenge-token"),
        ("failed", "challenge-token"),
        ("snapshot", "challenge-token"),
    ]


def test_verification_completion_failure_logs_exception_type_only(monkeypatch, capsys):
    from web import verify
    from web.app_factory import create_web_app

    class Service:
        def verify_challenge_form_snapshot(self, token):
            return {"guild_id": "123", "attempts_left": 2}

        def verify_complete(self, token):
            raise RuntimeError("sensitive-provider-response=do-not-log")

        def guild_name(self, guild_id):
            return "Test Server"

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
    assert "request a new verification link" in response.get_data(as_text=True)
    assert "[VERIFY] completion failed (RuntimeError)" in output
    assert "sensitive-provider-response" not in output



def test_verification_role_grant_failure_explains_fresh_link_requirement(monkeypatch):
    from web import verify
    from web.app_factory import create_web_app

    class Service:
        def verify_challenge_form_snapshot(self, token):
            return {"guild_id": "123", "attempts_left": 2}

        def verify_complete(self, token):
            return {"granted": False, "error": "Discord role update failed."}

        def guild_name(self, guild_id):
            return "Test Server"

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (True, "success"))
    monkeypatch.setattr(verify, "get_bot_service", lambda: Service())

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "valid-turnstile-token"},
    )
    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert "Discord role update failed." in body
    assert "request a new verification link" in body
    assert "contact a moderator" in body


def test_verification_snapshot_and_form_failures_return_generic_503(monkeypatch, caplog):
    from web import verify
    from web.app_factory import create_web_app

    class BrokenSnapshotService:
        def verify_challenge_form_snapshot(self, token):
            raise RuntimeError("private verification transport details")

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "get_bot_service", lambda: BrokenSnapshotService())

    client = app.test_client()
    for method in ("get", "post"):
        response = getattr(client, method)("/verify/challenge-token")
        assert response.status_code == 503
        assert "temporarily unavailable" in response.get_data(as_text=True).lower()
        assert "private verification transport details" not in response.get_data(as_text=True)
    assert "Public verification service unavailable (RuntimeError)" in caplog.text
    assert "private verification transport details" not in caplog.text

    class GuildLookupFailure:
        def verify_challenge_form_snapshot(self, token):
            return {"guild_id": "123", "attempts_left": 2}

        def guild_name(self, guild_id):
            raise RuntimeError("private guild lookup details")

    monkeypatch.setattr(verify, "get_bot_service", lambda: GuildLookupFailure())
    response = client.get("/verify/challenge-token")
    assert response.status_code == 503
    assert "private guild lookup details" not in response.get_data(as_text=True)
    assert caplog.text.count("Public verification service unavailable (RuntimeError)") >= 2
    assert "private guild lookup details" not in caplog.text


def test_failed_verification_attempt_storage_failure_returns_generic_503(monkeypatch, caplog):
    from web import verify
    from web.app_factory import create_web_app

    class BrokenService:
        def verify_challenge_form_snapshot(self, token):
            return {"guild_id": "123", "attempts_left": 2}

        def verify_record_failed_attempt(self, token):
            raise RuntimeError("private attempt storage details")

        def guild_name(self, guild_id):
            return "Test Server"

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (False, "invalid"))
    monkeypatch.setattr(verify, "get_bot_service", lambda: BrokenService())

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "invalid-turnstile-token"},
    )
    assert response.status_code == 503
    assert "temporarily unavailable" in response.get_data(as_text=True).lower()
    assert "private attempt storage details" not in response.get_data(as_text=True)
    assert "Public verification service unavailable (RuntimeError)" in caplog.text
    assert "private attempt storage details" not in caplog.text

def test_verification_completion_reuses_the_validated_service_instance(monkeypatch):
    from web import verify
    from web.app_factory import create_web_app

    calls = []

    class Service:
        def verify_challenge_form_snapshot(self, token):
            return {"guild_id": "123", "attempts_left": 2}

        def verify_complete(self, token):
            calls.append(("complete", token))
            return {"granted": True, "error": None}

        def guild_name(self, guild_id):
            return "Test Server"

    service = Service()

    def get_service():
        calls.append(("factory", None))
        if calls.count(("factory", None)) == 1:
            return service
        raise RuntimeError("service factory became unavailable")

    app = create_web_app(config={"SECRET_KEY": "test-secret"}, environ={})
    monkeypatch.setattr(verify, "_turnstile_is_configured", lambda: True)
    monkeypatch.setattr(verify, "_turnstile_settings", lambda: ("site-key", "secret-key", "https://nexus.example"))
    monkeypatch.setattr(verify, "check_turnstile", lambda *args, **kwargs: (True, "success"))
    monkeypatch.setattr(verify, "get_bot_service", get_service)

    response = app.test_client().post(
        "/verify/challenge-token",
        data={"cf-turnstile-response": "valid-turnstile-token"},
    )

    assert response.status_code == 200
    assert "verified" in response.get_data(as_text=True).lower()
    assert calls == [("factory", None), ("complete", "challenge-token")]
