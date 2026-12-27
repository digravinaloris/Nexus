"""Isolated WSGI entrypoint for the staged, real Nexus Flask application.

This is an opt-in local spike. The active native Worker entrypoint is unchanged.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import time
import traceback

from flask import Response, g, jsonify, request, session
from werkzeug.exceptions import HTTPException
from pyodide.ffi import run_sync
from workers import wsgi

from bot_service_client import CloudflareFetchBotService
from oauth_fetch_transport import CloudflareFetchOAuthTransport
from turnstile_fetch_transport import CloudflareFetchTurnstileTransport
from crypto import aes_gcm_encrypt
from d1_session_interface import D1SessionInterface
from worker_capabilities import require_worker_operation
from worker_routes import install_worker_route_gate
from local_only import is_loopback_test_host, require_loopback_test_host
from web.app_factory import create_cloudflare_web_app
from web.auth import get_user_admin_guilds


_RUNTIME_SETTINGS = (
    "FLASK_SECRET_KEY",
    "DISCORD_CLIENT_ID",
    "DISCORD_CLIENT_SECRET",
    "DISCORD_REDIRECT_URI",
    "TOTP_SECRET",
    "TURNSTILE_SITE_KEY",
    "TURNSTILE_SECRET_KEY",
    "GITHUB_RELEASE_WEBHOOK_SECRET",
    "PUBLIC_BASE_URL",
    "NEXUS_REQUIRE_SERVER_SIDE_SESSIONS",
    "SPIKE_LOCAL_TEST_MODE",
)


def _string_setting(env, name: str, default: str = "") -> str:
    value = getattr(env, name, default)
    return default if value is None else str(value)


def _worker_env():
    return request.environ["workers.env"]


def _db():
    return _worker_env().DB


def _session_key(version: int, worker_env=None) -> bytes:
    # Startup validation runs before Flask has a request context, so use the
    # Worker bindings captured by the lazy WSGI builder when provided.
    env = _worker_env() if worker_env is None else worker_env
    raw = _string_setting(env, f"NEXUS_SESSION_ENCRYPTION_KEY_V{version}")
    try:
        key = bytes.fromhex(raw)
    except ValueError as exc:
        raise RuntimeError("Nexus session encryption key is malformed") from exc
    if len(key) != 32:
        raise RuntimeError("Nexus session encryption key must contain 32 bytes")
    return key


class _LocalOAuthTestTransport:
    """Deterministic Discord OAuth responses for the local D1 lifecycle smoke test."""

    class _Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    def _require_loopback(self):
        require_loopback_test_host(request.environ.get("SERVER_NAME"))

    def post(self, url, *, data, headers=None, timeout=10, allow_redirects=False):
        self._require_loopback()
        if allow_redirects is not False:
            raise RuntimeError("OAuth redirects are not allowed in the local test transport")
        if url != "https://discord.com/api/oauth2/token":
            raise RuntimeError("Unexpected local OAuth POST endpoint")
        if (
            not isinstance(data, dict)
            or data.get("grant_type") != "authorization_code"
            or not isinstance(data.get("code_verifier"), str)
            or len(data["code_verifier"]) < 43
        ):
            return self._Response(400, {"error": "invalid_request"})
        return self._Response(
            200,
            {"access_token": "local-spike-access-token", "expires_in": 3600},
        )

    def get(self, url, *, headers=None, timeout=10, allow_redirects=False):
        self._require_loopback()
        if allow_redirects is not False:
            raise RuntimeError("OAuth redirects are not allowed in the local test transport")
        if headers != {"Authorization": "Bearer local-spike-access-token"}:
            return self._Response(401, {"error": "invalid_token"})
        if url == "https://discord.com/api/users/@me":
            return self._Response(
                200,
                {"id": "123456789012345678", "username": "cloudflare-spike-test"},
            )
        if url == "https://discord.com/api/users/@me/guilds":
            return self._Response(200, [
                {"id": "123456789012345678", "name": "Admin Guild", "permissions": "8"},
                {"id": "223456789012345678", "name": "Member Guild", "permissions": "4"},
                {"id": "not-a-snowflake", "name": "Malformed", "permissions": "8"},
            ])
        raise RuntimeError("Unexpected local OAuth GET endpoint")


def _worker_session_principal():
    """Return only the Discord identity authenticated in the server-side session."""
    user = session.get("dash_user")
    if user is None:
        return None
    if not isinstance(user, dict):
        raise RuntimeError("Authenticated Worker session principal is malformed")
    raw_user_id = user.get("id")
    if type(raw_user_id) is int and raw_user_id > 0:
        user_id = str(raw_user_id)
    elif isinstance(raw_user_id, str):
        user_id = raw_user_id
    else:
        raise RuntimeError("Authenticated Worker session principal is malformed")
    if (
        not user_id.isascii()
        or not user_id.isdecimal()
        or user_id.startswith("0")
        or len(user_id) > 20
        or not 0 < int(user_id) <= (2**64 - 1)
    ):
        raise RuntimeError("Authenticated Worker session principal is malformed")
    return {"type": "discord_user", "user_id": user_id}


class _RequestBotService:
    """Resolve the signed Worker Fetch client from the current request bindings."""

    def __getattr__(self, method_name):
        require_worker_operation(method_name)

        def invoke(*args, **kwargs):
            client = getattr(g, "_nexus_cloudflare_bot_service", None)
            if client is None:
                env = _worker_env()
                secret_hex = _string_setting(env, "NEXUS_BOT_SERVICE_HMAC_SECRET")
                try:
                    secret = bytes.fromhex(secret_hex)
                except ValueError as exc:
                    raise RuntimeError("BotService HMAC secret is malformed") from exc
                client = CloudflareFetchBotService(
                    base_url=_string_setting(env, "NEXUS_BOT_SERVICE_URL"),
                    key_id=_string_setting(env, "NEXUS_BOT_SERVICE_KEY_ID"),
                    secret=secret,
                    allow_local_http=(
                        _string_setting(env, "SPIKE_ALLOW_LOCAL_BOT_SERVICE_HTTP") == "true"
                    ),
                    principal_getter=_worker_session_principal,
                )
                g._nexus_cloudflare_bot_service = client
            return getattr(client, method_name)(*args, **kwargs)

        return invoke


class _LazyFlaskWSGI:
    """Build the real Flask app on the first WSGI request, when bindings exist."""

    def __init__(self):
        self._app = None

    def _build(self, worker_env):
        runtime_env = {
            name: _string_setting(worker_env, name)
            for name in _RUNTIME_SETTINGS
        }
        active_key_version = _string_setting(
            worker_env, "NEXUS_SESSION_ACTIVE_KEY_VERSION", "2"
        )
        if not active_key_version.isascii() or not active_key_version.isdecimal():
            raise RuntimeError("Nexus session active key version is invalid")

        session_interface = D1SessionInterface(
            db_getter=_db,
            awaiter=run_sync,
            key_getter=lambda version: _session_key(version, worker_env),
            active_key_version=int(active_key_version),
        )
        # Validate the active key before serving the Flask app. Otherwise a
        # missing secret is discovered only when a session is first persisted.
        session_interface.validate_active_key()
        app = create_cloudflare_web_app(
            session_interface=session_interface,
            environ=runtime_env,
            bot_service=_RequestBotService(),
        )
        # Python Workers do not support background threading. Keep the durable
        # audit write, but skip the optional best-effort Discord webhook copy.
        app.config["NEXUS_DASHBOARD_DISCORD_LOG_ENABLED"] = False
        # Worker OAuth routes use the Fetch API rather than socket-backed requests.
        local_test_mode = _string_setting(worker_env, "SPIKE_LOCAL_TEST_MODE") == "true"
        if local_test_mode:
            @app.errorhandler(Exception)
            def local_test_exception_details(exc):
                # Diagnostic-only response for the loopback-gated local smoke.
                # Never expose exception messages, locals, or tracebacks in a
                # normal Worker runtime.
                if isinstance(exc, HTTPException):
                    return exc
                if not is_loopback_test_host(request.environ.get("SERVER_NAME")):
                    raise exc
                frames = traceback.extract_tb(exc.__traceback__)[-8:]
                return jsonify({
                    "error": type(exc).__name__,
                    "message": str(exc)[:256],
                    "frames": [
                        {
                            "file": frame.filename.rsplit("/", 1)[-1],
                            "line": frame.lineno,
                            "function": frame.name,
                        }
                        for frame in frames
                    ],
                }), 500

        app.config["TURNSTILE_HTTP_CLIENT"] = CloudflareFetchTurnstileTransport()
        app.config["DISCORD_HTTP_CLIENT"] = (
            _LocalOAuthTestTransport()
            if local_test_mode
            else CloudflareFetchOAuthTransport()
        )

        if _string_setting(worker_env, "SPIKE_LOCAL_TEST_MODE") == "true":
            @app.get("/__spike/runtime/import-boundary")
            def runtime_import_boundary_probe():
                forbidden_roots = (
                    "main",
                    "core",
                    "bridge",
                    "discord",
                    "pymongo",
                    "bson",
                    "motor",
                    "requests",
                    "httpx",
                    "aiohttp",
                    "waitress",
                    "gunicorn",
                    "uvicorn",
                    "web.internal_bot_service",
                    "web.in_process_bot_service",
                )
                loaded = sorted(
                    name
                    for name in sys.modules
                    if any(name == root or name.startswith(root + ".")
                           for root in forbidden_roots)
                )
                return jsonify({"forbidden_modules_loaded": loaded})

            @app.get("/__spike/wsgi-oauth/auth-session")
            def oauth_session_probe():
                return jsonify({
                    "authenticated": bool(session.get("access_token")),
                    "user_id": (session.get("dash_user") or {}).get("id"),
                    "csrf_token": session.get("csrf_token"),
                })

            @app.get("/__spike/wsgi-oauth/admin-guilds")
            def oauth_admin_guilds_probe():
                guilds = get_user_admin_guilds()
                if guilds is None:
                    return jsonify({"error": "Unable to verify Discord server permissions"}), 503
                return jsonify({"guild_ids": [guild["id"] for guild in guilds]})

            @app.post("/__spike/wsgi-session/downgrade-key-v1")
            def downgrade_wsgi_session_key_probe():
                """Re-encrypt the current test session with V1 to exercise real migration."""
                if session_interface.active_key_version <= 1 or session.new or not session:
                    return jsonify({"error": "an existing session and newer active key are required"}), 400
                try:
                    now = int(time.time())
                    session_hash = session_interface._digest(session.sid)
                    created_at = session.created_at
                    expires_at = session.expires_at
                    idle_expires_at = session.idle_expires_at
                    key_version = 1
                    nonce = secrets.token_bytes(12)
                    plaintext = json.dumps(
                        dict(session), separators=(",", ":"), ensure_ascii=True,
                        allow_nan=False,
                    ).encode("utf-8")
                    ciphertext = aes_gcm_encrypt(
                        session_interface._key_for_version(key_version),
                        nonce,
                        plaintext,
                        session_interface._aad(
                            session_hash, key_version, created_at, expires_at,
                            idle_expires_at,
                        ),
                    )
                    updated = run_sync(
                        _db()
                        .prepare(
                            """
                            UPDATE spike_flask_sessions
                            SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                                revision = revision + 1
                            WHERE session_hash = ? AND revoked_at IS NULL
                              AND revision = ? AND idle_expires_at = ?
                              AND expires_at > ? AND idle_expires_at > ?
                            RETURNING revision
                            """
                        )
                        .bind(
                            ciphertext.hex(), nonce.hex(), key_version, session_hash,
                            session.revision, idle_expires_at, now, now,
                        )
                        .first()
                    )
                    if updated is None:
                        return jsonify({"error": "session key migration probe conflicted"}), 503
                    session.revision = session_interface._row_integer(
                        updated, "revision", minimum=1
                    )
                    session.modified = False
                except Exception as exc:
                    return jsonify({
                        "error": "session key migration probe failed",
                        "exception_type": type(exc).__name__,
                    }), 503
                return jsonify({"downgraded": True, "key_version": key_version})

            @app.get("/__spike/wsgi-session/key-version")
            def read_wsgi_session_key_version_probe():
                """Expose only the stored key version for the local migration test."""
                sid = request.cookies.get(
                    app.config.get("SESSION_COOKIE_NAME", "__Host-nexus_session")
                )
                if not isinstance(sid, str) or len(sid) != 43:
                    return jsonify({"error": "missing session cookie"}), 400
                row = run_sync(
                    _db()
                    .prepare(
                        """
                        SELECT key_version FROM spike_flask_sessions
                        WHERE session_hash = ? AND revoked_at IS NULL
                        LIMIT 1
                        """
                    )
                    .bind(session_interface._digest(sid))
                    .first()
                )
                if row is None:
                    return jsonify({"error": "session not found"}), 404
                return jsonify({
                    "key_version": session_interface._row_value(row, "key_version")
                })

            @app.post("/__spike/wsgi-session/write")
            def write_wsgi_session_probe():
                session["wsgi_roundtrip_probe"] = "persisted-in-d1"
                return jsonify({"written": True})

            @app.post("/__spike/wsgi-session/oauth-state/write")
            def write_wsgi_oauth_state_probe():
                state = "O" * 43
                session["oauth_state"] = state
                session["oauth_state_created_at"] = time.time()
                session["oauth_code_verifier"] = "v" * 86
                return jsonify({"state": state})

            @app.post("/__spike/wsgi-session/oauth-state/consume")
            def consume_wsgi_oauth_state_probe():
                consumed = session_interface.consume_oauth_state(
                    session, request.args.get("state", "")
                )
                return jsonify({
                    "consumed": consumed,
                    "state_present": "oauth_state" in session,
                    "verifier_present": "oauth_code_verifier" in session,
                })

            @app.get("/__spike/wsgi-session/read")
            def read_wsgi_session_probe():
                value = session.get("wsgi_roundtrip_probe")
                return jsonify({"value": value, "persisted": value == "persisted-in-d1"})

            @app.post("/__spike/wsgi-session/rotate")
            def rotate_wsgi_session_probe():
                session_interface.rotate_session(session)
                return jsonify({"rotated": True})

            @app.post("/__spike/wsgi-session/revoke")
            def revoke_wsgi_session_probe():
                session_interface.revoke_session(session)
                session.clear()
                return jsonify({"revoked": True})

            def expire_wsgi_session_probe(column):
                cookie_name = app.config.get("SESSION_COOKIE_NAME", "__Host-nexus_session")
                sid = request.cookies.get(cookie_name)
                if not isinstance(sid, str) or len(sid) != 43:
                    return jsonify({"expired": False, "error": "missing session cookie"}), 400
                session_hash = session_interface._digest(sid)
                now = int(time.time())
                result = run_sync(
                    _db()
                    .prepare(
                        f"UPDATE spike_flask_sessions SET {column} = ? "
                        "WHERE session_hash = ? AND revoked_at IS NULL"
                    )
                    .bind(now - 1, session_hash)
                    .run()
                )
                return jsonify({"expired": True})

            @app.post("/__spike/wsgi-session/expire-idle")
            def expire_wsgi_idle_session_probe():
                return expire_wsgi_session_probe("idle_expires_at")

            @app.post("/__spike/wsgi-session/expire-absolute")
            def expire_wsgi_absolute_session_probe():
                return expire_wsgi_session_probe("expires_at")

        install_worker_route_gate(
            app,
            local_test_mode=(
                _string_setting(worker_env, "SPIKE_LOCAL_TEST_MODE") == "true"
            ),
            public_status_enabled=(
                _string_setting(worker_env, "NEXUS_PUBLIC_STATUS_ENABLED") == "true"
            ),
            github_release_webhook_enabled=(
                _string_setting(worker_env, "NEXUS_GITHUB_RELEASE_WEBHOOK_ENABLED") == "true"
            ),
        )
        @app.before_request
        def serve_public_assets_from_worker_binding():
            asset_paths = {
                "/favicon.ico": ("Nexus.png", "image/png"),
                "/static/nexus.css": ("static/nexus.css", "text/css"),
            }
            asset = asset_paths.get(request.path)
            if asset is None:
                return None
            asset_path, fallback_content_type = asset
            assets = _worker_env().ASSETS
            asset_response = run_sync(
                assets.fetch(f"https://assets.local/{asset_path}")
            )
            body = run_sync(asset_response.bytes())
            content_type = asset_response.headers.get(
                "Content-Type", fallback_content_type
            )
            return Response(
                body,
                status=asset_response.status,
                headers={"Content-Type": content_type},
            )

        return app

    def __call__(self, environ, start_response):
        if self._app is None:
            worker_env = environ.get("workers.env")
            if worker_env is None:
                raise RuntimeError("Cloudflare Worker bindings are missing from WSGI environ")
            self._app = self._build(worker_env)
        return self._app(environ, start_response)


# Cloudflare's WSGI bridge receives a standard WSGI callable. The app itself is
# initialized lazily so Worker bindings are available before secrets are read.
Default = wsgi.entrypoint(_LazyFlaskWSGI())
