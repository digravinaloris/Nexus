import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlparse

from web.app_factory import create_web_app

TEST_ENCRYPTION_KEY = base64.urlsafe_b64encode(b'k' * 32).decode('ascii').rstrip('=')


class AccountBotService:
    def __init__(self):
        self.pending = None
        self.completed = None

    def account_google_link_status(self, discord_user_id):
        return {"linked": False, "linked_at": None}

    def account_unlink_google_for_discord_user(self, discord_user_id):
        self.unlinked = discord_user_id
        return True

    def account_create_pending_google_link(self, *args):
        self.pending = args

    def account_create_pending_google_login(self, *args):
        self.pending_login = args

    def account_pending_google_login_nonce_digest(self, state):
        return hashlib.sha256(self.pending_login[1].encode()).hexdigest() if self.pending_login and state == self.pending_login[0] else None

    def account_pending_google_login_code_verifier(self, state):
        return self.pending_login[2] if self.pending_login and state == self.pending_login[0] else None

    def account_consume_pending_google_login(self, state):
        return bool(self.pending_login and state == self.pending_login[0])

    def account_resolve_google_identity(self, issuer, subject):
        if issuer == "https://accounts.google.com" and subject == "verified-google-subject":
            return "123456789012345678"
        return None

    def account_refresh_discord_credentials(self, discord_user_id, client_id, client_secret):
        return {
            "access_token": "restored-discord-access",
            "expires_in": 3600,
            "user": {"id": discord_user_id, "username": "loris"},
        }

    def account_unlink_google_for_discord_user(self, discord_user_id):
        self.unlinked = discord_user_id
        return True

    def api_record_audit(self, *args, **kwargs):
        self.audit_records = getattr(self, "audit_records", [])
        self.audit_records.append(args)
        return None

    def account_pending_google_discord_user_id(self, state):
        return "123456789012345678" if state == "pending-state" else None

    def account_pending_google_nonce_digest(self, state):
        return hashlib.sha256(b"pending-nonce").hexdigest() if state == "pending-state" else None

    def account_pending_google_code_verifier(self, state):
        return "v" * 64 if state == "pending-state" else None

    def account_complete_pending_google_link(self, state, issuer, subject):
        self.completed = (state, issuer, subject)
        return "123456789012345678"


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class FakeGoogleHttp:
    def post(self, url, **kwargs):
        assert url == "https://oauth2.googleapis.com/token"
        assert kwargs.get("allow_redirects") is False
        return FakeResponse(200, {"id_token": "signed-google-id-token"})


class FakeDiscordHttp:
    def post(self, url, **kwargs):
        assert url.endswith("/oauth2/token")
        assert kwargs.get("allow_redirects") is False
        return FakeResponse(200, {
            "access_token": "discord-access",
            "refresh_token": "discord-refresh-token",
            "expires_in": 3600,
        })

    def get(self, url, **kwargs):
        assert url.endswith("/users/@me")
        assert kwargs.get("allow_redirects") is False
        return FakeResponse(200, {"id": "123456789012345678", "username": "loris"})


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
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeDiscordHttp(),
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


def test_account_page_shows_existing_link_when_google_provider_is_temporarily_unconfigured():
    class LinkedService(AccountBotService):
        def account_google_link_status(self, discord_user_id):
            return {"linked": True, "linked_at": None}

    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
        },
        bot_service=LinkedService(),
    )
    client = app.test_client()
    authenticate(client)
    response = client.get("/account")
    assert response.status_code == 200
    assert b"Linked" in response.data
    assert b"Unlink Google" in response.data
    assert b"Associate Google" not in response.data


def test_account_page_sanitizes_google_link_status_failures(caplog):
    class UnavailableService(AccountBotService):
        def account_google_link_status(self, discord_user_id):
            raise RuntimeError("private Google storage diagnostics")

    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=UnavailableService(),
    )
    client = app.test_client()
    authenticate(client)
    response = client.get("/account")

    assert response.status_code == 200
    assert b"Associate Google" not in response.data
    assert "Google account-link status unavailable (RuntimeError)" in caplog.text
    assert "private Google storage diagnostics" not in caplog.text


def test_account_page_remains_available_when_google_is_not_configured():
    class UnconfiguredService(AccountBotService):
        def account_google_link_status(self, discord_user_id):
            raise AssertionError("Google storage must not initialize when disabled")

    app = create_web_app(
        config={"SECRET_KEY": "test-secret", "SESSION_COOKIE_SECURE": False},
        bot_service=UnconfiguredService(),
    )
    client = app.test_client()
    authenticate(client)
    response = client.get("/account")
    assert response.status_code == 200
    assert b"Associate Google" not in response.data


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
    assert params["scope"] == ["identify guilds"]
    assert params["prompt"] == ["consent"]
    assert params["code_challenge_method"] == ["S256"]
    assert len(params["state"][0]) >= 32



def test_discord_reauthorization_stores_refresh_token_only_in_pending_store():
    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeDiscordHttp(),
        },
        bot_service=service,
    )
    client = app.test_client()
    verifier = secrets.token_urlsafe(64)
    with client.session_transaction() as state:
        state["oauth_state"] = "discord-link-state"
        state["oauth_state_created_at"] = time.time()
        state["oauth_code_verifier"] = verifier
        state["oauth_intent"] = "google_link"
        state["link_discord_user_id"] = "123456789012345678"
    response = client.get("/callback?state=discord-link-state&code=discord-code")
    assert response.status_code == 302
    assert urlparse(response.headers["Location"]).netloc == "accounts.google.com"
    assert service.pending is not None
    assert service.pending[0] == "123456789012345678"
    assert service.pending[4] == "discord-refresh-token"
    with client.session_transaction() as state:
        assert "discord-refresh-token" not in repr(dict(state))


def test_google_callback_verifies_claims_before_consuming_pending_link(monkeypatch):
    from web import account

    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )
    client = app.test_client()
    authenticate(client)
    response = client.get("/account/google/callback?state=pending-state&code=google-code")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/account")
    assert service.completed == (
        "pending-state", "https://accounts.google.com", "verified-google-subject"
    )
    assert service.audit_records[-1][3] == "Google account linked"



def test_unlink_requires_csrf_and_fresh_discord_authorization():
    client = make_app().test_client()
    authenticate(client)
    assert client.post("/account/google/unlink").status_code == 400
    response = client.post(
        "/account/google/unlink", data={"csrf_token": "a" * 43}
    )
    assert response.status_code == 302
    params = parse_qs(urlparse(response.headers["Location"]).query)
    assert params["prompt"] == ["consent"]
    assert params["scope"] == ["identify guilds"]



def test_google_login_start_creates_server_side_pkce_challenge():
    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=service,
    )
    from web import account
    with app.app_context():
        assert all(account._google_config())
        assert account._refresh_token_storage_configured()
    response = app.test_client().get("/login/google")
    assert response.status_code == 302
    target = urlparse(response.headers["Location"])
    assert target.netloc == "accounts.google.com"
    params = parse_qs(target.query)
    assert params["scope"] == ["openid"]
    assert params["code_challenge_method"] == ["S256"]
    assert service.pending_login[0] == params["state"][0]
    assert service.pending_login[1] == params["nonce"][0]
    assert len(service.pending_login[2]) >= 43


def test_google_login_callback_restores_existing_discord_identity(monkeypatch):
    from web import account

    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )
    client = app.test_client()
    start = client.get("/login/google")
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    response = client.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with client.session_transaction() as state:
        assert state["dash_user"]["id"] == "123456789012345678"
        assert state["access_token"] == "restored-discord-access"



def test_google_login_survives_and_sanitizes_audit_failure(monkeypatch, capsys):
    from web import account

    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )
    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit database diagnostics")

    monkeypatch.setattr(service, "api_record_audit", fail_audit)
    client = app.test_client()
    start = client.get("/login/google")
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    response = client.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with client.session_transaction() as state:
        assert state["dash_user"]["id"] == "123456789012345678"
        assert state["access_token"] == "restored-discord-access"
    output = capsys.readouterr().out
    assert "Google dashboard login audit failed" in output
    assert "RuntimeError" in output
    assert "private audit database diagnostics" not in output


def test_google_oauth_config_uses_environment_when_app_config_is_empty(monkeypatch):
    from web import account

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "google-client-env")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "google-secret-env")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "https://nexus.example/account/google/callback",
    )
    app = create_web_app(
        config={"SECRET_KEY": "test-secret", "SESSION_COOKIE_SECURE": False},
        bot_service=AccountBotService(),
    )
    with app.app_context():
        assert account._google_config() == (
            "google-client-env",
            "google-secret-env",
            "https://nexus.example/account/google/callback",
        )


def test_google_login_button_uses_environment_configuration(monkeypatch):
    for key, value in {
        "GOOGLE_CLIENT_ID": "google-client",
        "GOOGLE_CLIENT_SECRET": "google-secret",
        "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
    }.items():
        monkeypatch.setenv(key, value)
    app = create_web_app(
        config={"SECRET_KEY": "test-secret", "SESSION_COOKIE_SECURE": False},
        bot_service=AccountBotService(),
    )
    response = app.test_client().get("/login")
    assert response.status_code == 200
    assert b"Continue with Google" in response.data


def test_google_login_button_is_shown_only_when_google_is_configured():
    app = create_web_app(
        config={"SECRET_KEY": "test-secret", "SESSION_COOKIE_SECURE": False},
        bot_service=AccountBotService(),
    )
    response = app.test_client().get("/login")
    assert b"Continue with Google" not in response.data
    configured = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=AccountBotService(),
    )
    response = configured.test_client().get("/login")
    assert b"Continue with Google" in response.data


def test_unlink_callback_logs_backend_failure_without_exposing_details(monkeypatch, caplog):
    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "DISCORD_HTTP_CLIENT": FakeDiscordHttp(),
        },
        bot_service=service,
    )

    def fail_unlink(discord_user_id):
        raise RuntimeError("private account database diagnostics")

    monkeypatch.setattr(service, "account_unlink_google_for_discord_user", fail_unlink)
    client = app.test_client()
    with client.session_transaction() as state:
        state["oauth_state"] = "discord-unlink-failure-state"
        state["oauth_state_created_at"] = time.time()
        state["oauth_code_verifier"] = secrets.token_urlsafe(64)
        state["oauth_intent"] = "google_unlink"
        state["link_discord_user_id"] = "123456789012345678"

    response = client.get(
        "/callback?state=discord-unlink-failure-state&code=discord-code"
    )

    assert response.status_code == 503
    assert response.get_json() == {"error": "Unable to unlink Google account safely"}
    with client.session_transaction() as state:
        assert not state
    assert "Google account unlink unavailable (RuntimeError)" in caplog.text
    assert "private account database diagnostics" not in caplog.text


def test_unlink_callback_removes_link_only_after_same_discord_identity_is_confirmed():
    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "DISCORD_HTTP_CLIENT": FakeDiscordHttp(),
        },
        bot_service=service,
    )
    client = app.test_client()
    verifier = secrets.token_urlsafe(64)
    with client.session_transaction() as state:
        state["oauth_state"] = "discord-unlink-state"
        state["oauth_state_created_at"] = time.time()
        state["oauth_code_verifier"] = verifier
        state["oauth_intent"] = "google_unlink"
        state["link_discord_user_id"] = "123456789012345678"
    response = client.get("/callback?state=discord-unlink-state&code=discord-code")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/account")
    assert service.unlinked == "123456789012345678"
    assert service.audit_records[-1][3] == "Google account unlinked"



def test_google_login_callback_rejects_state_from_another_browser_session(monkeypatch):
    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    client_a = app.test_client()
    start = client_a.get("/login/google")
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    client_b = app.test_client()
    response = client_b.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )
    assert response.status_code == 403
    assert service.completed is None



def test_account_settings_has_mobile_safe_layout_and_accessible_controls():
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "templates" / "account.html").read_text(encoding="utf-8")
    assert '.account-page { width:min(760px,calc(100% - 32px))' in page
    assert '.account-card button { min-height:48px' in page
    assert '@media(max-width:480px)' in page
    assert '.account-card form button { width:100%; }' in page
    assert 'outline-offset:3px;' in page


def test_google_callback_returns_503_when_bot_service_is_unavailable(monkeypatch, caplog):
    from web import account

    app = make_app()
    monkeypatch.setattr(
        account, "get_bot_service",
        lambda: (_ for _ in ()).throw(RuntimeError("private service details")),
    )
    response = app.test_client().get(
        "/account/google/callback?state=pending-state&code=google-code"
    )
    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert b"private service details" not in response.data
    assert "Google OAuth callback service unavailable (RuntimeError)" in caplog.text
    assert "private service details" not in caplog.text



def test_google_link_callback_sanitizes_pending_state_failures(monkeypatch, caplog):
    from web import account

    class UnavailableLinkStateService(AccountBotService):
        def account_pending_google_nonce_digest(self, state):
            raise RuntimeError("private pending-state database details")

    service = UnavailableLinkStateService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    client = app.test_client()
    authenticate(client)
    response = client.get(
        "/account/google/callback?state=pending-state&code=google-code"
    )
    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert "Google account-link state unavailable (RuntimeError)" in caplog.text
    assert "private pending-state database details" not in caplog.text



def test_login_page_remains_available_when_bot_server_selection_service_is_unavailable(monkeypatch):
    from web import auth

    app = make_app()
    monkeypatch.setattr(
        auth, "get_user_admin_guilds",
        lambda: [{"id": "123456789012345678", "name": "Test server"}],
    )
    monkeypatch.setattr(
        auth, "get_bot_service",
        lambda: (_ for _ in ()).throw(RuntimeError("private service details")),
    )
    client = app.test_client()
    authenticate(client)
    response = client.get("/login")
    assert response.status_code == 200
    assert b"temporarily unavailable" in response.data
    assert b"private service details" not in response.data

def test_google_login_start_sanitizes_pending_state_creation_failure(monkeypatch, caplog):
    from web import account

    class UnavailableLoginStateService(AccountBotService):
        def account_create_pending_google_login(self, *args):
            raise RuntimeError("private pending-login database details")

    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=UnavailableLoginStateService(),
    )
    response = app.test_client().get("/login/google")
    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert "Google sign-in state creation unavailable (RuntimeError)" in caplog.text
    assert "private pending-login database details" not in caplog.text


def test_google_login_callback_sanitizes_pending_state_read_failures(monkeypatch, caplog):
    from web import account

    class UnavailableLoginStateService(AccountBotService):
        def account_pending_google_login_nonce_digest(self, state):
            raise RuntimeError("private pending-login database details")

    service = UnavailableLoginStateService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
        },
        bot_service=service,
    )
    client = app.test_client()
    start = client.get("/login/google")
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    response = client.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )
    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert "Google sign-in state unavailable (RuntimeError)" in caplog.text
    assert "private pending-login database details" not in caplog.text

def test_google_login_callback_sanitizes_identity_resolution_failures(monkeypatch, caplog):
    from web import account

    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )

    def fail_identity_resolution(*_args, **_kwargs):
        raise RuntimeError("private Google identity database diagnostics")

    monkeypatch.setattr(
        service, "account_resolve_google_identity", fail_identity_resolution
    )
    client = app.test_client()
    start = client.get("/login/google")
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    response = client.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )
    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert "Google sign-in identity resolution unavailable (RuntimeError)" in caplog.text
    assert "private Google identity database diagnostics" not in caplog.text


def test_google_link_callback_sanitizes_completion_failures(monkeypatch, caplog):
    from web import account

    class UnavailableCompletionService(AccountBotService):
        def account_complete_pending_google_link(self, state, issuer, subject):
            raise RuntimeError("private Google link completion database details")

    service = UnavailableCompletionService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )
    client = app.test_client()
    authenticate(client)
    response = client.get(
        "/account/google/callback?state=pending-state&code=google-code"
    )

    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    assert "Google account-link completion unavailable (RuntimeError)" in caplog.text
    assert "private Google link completion database details" not in response.data.decode()
    assert "private Google link completion database details" not in caplog.text


def test_google_login_sanitizes_session_rotation_failure(monkeypatch, caplog):
    from web import account, auth

    service = AccountBotService()
    app = create_web_app(
        config={
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": False,
            "DISCORD_CLIENT_ID": "discord-client",
            "DISCORD_CLIENT_SECRET": "discord-secret",
            "DISCORD_REDIRECT_URI": "https://nexus.example/callback",
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "GOOGLE_REDIRECT_URI": "https://nexus.example/account/google/callback",
            "DISCORD_HTTP_CLIENT": FakeGoogleHttp(),
        },
        bot_service=service,
    )
    monkeypatch.setattr(
        account,
        "verify_google_id_token",
        lambda token, **kwargs: {
            "issuer": "https://accounts.google.com",
            "subject": "verified-google-subject",
        },
    )

    def fail_session_rotation(action):
        raise RuntimeError("private session backend diagnostics")

    monkeypatch.setattr(auth, "_session_backend_action", fail_session_rotation)
    client = app.test_client()
    start = client.get("/login/google")
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    response = client.get(
        "/account/google/callback?state=" + state + "&code=google-code"
    )

    assert response.status_code == 503
    assert b"Session storage is temporarily unavailable" in response.data
    assert "Google sign-in session rotation unavailable (RuntimeError)" in caplog.text
    assert "private session backend diagnostics" not in caplog.text
