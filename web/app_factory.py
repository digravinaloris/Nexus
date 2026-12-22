"""Flask application construction, independent from the Discord bot lifecycle."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional

from flask import Flask, get_flashed_messages, jsonify, request
from werkzeug.exceptions import ServiceUnavailable

from localization.i18n import current_lang, current_theme, t
from web import auth as web_auth
from web import account as web_account
from web import dashboard as web_dashboard
from web import github_webhook
from web import public as web_public
from web import verify as web_verify
from web.csrf import register_csrf


class _UnavailableWorkerBotService:
    """Fail closed when a Worker app has no remote BotService configured."""

    def __getattr__(self, _method_name):
        def unavailable(*_args, **_kwargs):
            raise ServiceUnavailable("Worker BotService is not configured")

        return unavailable


def create_web_app(
    *,
    config: Optional[Mapping[str, object]] = None,
    environ: Optional[Mapping[str, str]] = None,
    template_folder: Optional[str] = None,
    bot_service=None,
    internal_bot_service=None,
    internal_bot_service_keyring=None,
    internal_nonce_store=None,
    session_interface=None,
    require_server_side_sessions: bool = False,
) -> Flask:
    """Build the existing Nexus web surface without importing or starting main.py.

    Bot-dependent work remains behind the BotService boundary and is performed
    only when a request actually needs it. Runtime settings may be supplied
    through an explicit environment mapping or Flask config.
    """
    runtime_env = os.environ if environ is None else environ
    root_dir = Path(__file__).resolve().parent.parent
    public_base_url = runtime_env.get("PUBLIC_BASE_URL", "").strip()
    if not public_base_url:
        redirect_uri = runtime_env.get("DISCORD_REDIRECT_URI", "").strip()
        if redirect_uri.endswith("/callback"):
            public_base_url = redirect_uri[: -len("/callback")]
    app = Flask(
        "",
        template_folder=template_folder or str(root_dir / "templates"),
        static_folder=None,
    )
    app.config.update(
        SECRET_KEY=runtime_env.get("FLASK_SECRET_KEY"),
        # Bound request parsing before form/JSON handlers allocate attacker-controlled bodies.
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SESSION_COOKIE_NAME="__Host-nexus_session",
        SESSION_COOKIE_DOMAIN=None,
        SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_REFRESH_EACH_REQUEST=False,
        DISCORD_CLIENT_ID=runtime_env.get("DISCORD_CLIENT_ID", ""),
        DISCORD_CLIENT_SECRET=runtime_env.get("DISCORD_CLIENT_SECRET", ""),
        DISCORD_REDIRECT_URI=runtime_env.get("DISCORD_REDIRECT_URI", ""),
        GOOGLE_CLIENT_ID=runtime_env.get("GOOGLE_CLIENT_ID", ""),
        GOOGLE_CLIENT_SECRET=runtime_env.get("GOOGLE_CLIENT_SECRET", ""),
        GOOGLE_REDIRECT_URI=runtime_env.get("GOOGLE_REDIRECT_URI", ""),
        DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY=runtime_env.get("DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY", ""),
        TOTP_SECRET=runtime_env.get("TOTP_SECRET", ""),
        TURNSTILE_SITE_KEY=runtime_env.get("TURNSTILE_SITE_KEY", "").strip(),
        TURNSTILE_SECRET_KEY=runtime_env.get("TURNSTILE_SECRET_KEY", "").strip(),
        GITHUB_RELEASE_WEBHOOK_SECRET=runtime_env.get("GITHUB_RELEASE_WEBHOOK_SECRET", "").strip(),
        PUBLIC_BASE_URL=public_base_url.rstrip("/"),
        STATIC_ASSET_VERSION="20261213-2",
    )
    if config:
        app.config.update(config)
    if session_interface is not None:
        app.session_interface = session_interface
    require_server_side_sessions = (
        require_server_side_sessions
        or runtime_env.get("NEXUS_REQUIRE_SERVER_SIDE_SESSIONS", "").strip().lower() == "true"
    )
    if require_server_side_sessions:
        required_session_hooks = (
            "consume_oauth_state",
            "rotate_session",
            "revoke_session",
        )
        required_session_capabilities = (
            "nexus_opaque_cookie_sessions",
            "nexus_encrypted_session_payloads",
        )
        if session_interface is None or any(
            getattr(session_interface, capability, False) is not True
            for capability in required_session_capabilities
        ) or getattr(
            session_interface, "nexus_server_side_sessions", False
        ) is not True or any(
            not callable(getattr(session_interface, hook, None))
            for hook in ("open_session", "save_session", *required_session_hooks)
        ):
            raise RuntimeError(
                "A production session interface with opaque cookies, encrypted "
                "server-side payloads, atomic OAuth consumption, rotation, and "
                "revocation is required"
            )
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("A Flask SECRET_KEY must be configured before creating the web app")
    if bot_service is not None:
        app.extensions["nexus_bot_service"] = bot_service

    internal_options = (
        internal_bot_service,
        internal_bot_service_keyring,
        internal_nonce_store,
    )
    if any(option is not None for option in internal_options):
        if not all(option is not None for option in internal_options):
            raise ValueError(
                "Internal BotService registration requires a service, keyring, and nonce store"
            )
        from web.internal_bot_service import create_internal_bot_service_blueprint

        app.register_blueprint(
            create_internal_bot_service_blueprint(
                service=internal_bot_service,
                keyring=internal_bot_service_keyring,
                nonce_store=internal_nonce_store,
            )
        )

    web_auth.routes.register(app)
    web_account.routes.register(app)
    web_account.install_account_no_store_policy(app)
    web_public.routes.register(app)
    web_public.install_static_asset_cache_policy(app)
    web_dashboard.routes.register(app)
    web_verify.routes.register(app)
    github_webhook.routes.register(app)
    register_csrf(app)

    @app.after_request
    def add_security_headers(response):
        """Apply browser security headers and support progressive dashboard saves."""
        if (
            request.method == "POST"
            and request.path.startswith("/dashboard/")
            and request.headers.get("X-Nexus-Async") == "1"
            and response.status_code in {301, 302, 303, 307, 308}
        ):
            messages = get_flashed_messages(with_categories=True)
            has_error = any(str(category).startswith("error") for category, _ in messages)
            response = jsonify({
                "ok": not has_error,
                "messages": [
                    {"category": category, "message": message}
                    for category, message in messages
                ],
                "redirect": response.headers.get("Location"),
            })
            response.status_code = 422 if has_error else 200
            response.headers["Cache-Control"] = "no-store"

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        )
        public_base_url = str(app.config.get("PUBLIC_BASE_URL", "")).strip().lower()
        if request.is_secure or public_base_url.startswith("https://"):
            # Only advertise HTTPS for a deployment whose public origin is HTTPS.
            # Avoid includeSubDomains: Nexus does not own every possible subdomain.
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000",
            )
        if request.path == "/favicon.ico":
            # The logo is a public, stable image; keep it cacheable without
            # applying any cache policy to authenticated or tokenized pages.
            response.headers["Cache-Control"] = "public, max-age=86400"
        elif (
            request.path in {"/login", "/login/discord", "/callback", "/logout"}
            or request.path == "/dashboard"
            or request.path.startswith(("/dashboard/", "/appeal/", "/verify/", "/admin/kill-switch/"))
        ):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.jinja_env.globals["t"] = t
    app.jinja_env.globals["lang"] = current_lang
    app.jinja_env.globals["theme"] = current_theme
    return app



def create_cloudflare_web_app(
    *,
    session_interface,
    bot_service=None,
    **kwargs,
) -> Flask:
    """Build a Worker app with secure sessions and fail-closed bot access.

    A Worker must inject its remote BotService. If absent, bot-dependent
    routes return 503 instead of falling back to an in-process bot adapter.
    This does not provision bindings or make the spike production-ready.
    """
    if "require_server_side_sessions" in kwargs:
        raise TypeError(
            "create_cloudflare_web_app always requires server-side sessions"
        )
    missing_bot_service = bot_service is None
    if missing_bot_service:
        bot_service = _UnavailableWorkerBotService()
    app = create_web_app(
        session_interface=session_interface,
        bot_service=bot_service,
        require_server_side_sessions=True,
        **kwargs,
    )
    if missing_bot_service:
        @app.errorhandler(ServiceUnavailable)
        def unavailable_worker_service(_error):
            return jsonify({
                "status": "unavailable",
                "error": "BotService is not configured",
            }), 503
    required_cookie_config = {
        "SESSION_COOKIE_NAME": "__Host-nexus_session",
        "SESSION_COOKIE_DOMAIN": None,
        "SESSION_COOKIE_PATH": "/",
        "SESSION_COOKIE_SECURE": True,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
    }
    for setting, required_value in required_cookie_config.items():
        if app.config.get(setting) != required_value:
            raise RuntimeError(
                f"Cloudflare session cookies require {setting}={required_value!r}"
            )
    return app
