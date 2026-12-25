"""Optional Google account association routes.

Discord remains the canonical Nexus identity. Google claims are accepted only
after signature and OIDC validation; email is never used for account matching.
"""
import hashlib
import os
import secrets
import time
from urllib.parse import urlencode

from flask import abort, current_app, redirect, render_template, request, session, url_for

from web.auth import DISCORD_API_BASE, OAuthTransportError, _oauth_config, _oauth_http_client, dash_login_required
from web.bot_service import get_bot_service
from web.google_oauth import GoogleIdentityError, verify_google_id_token
from web.oauth_utils import create_code_challenge, is_valid_oauth_code, is_valid_code_verifier
from web.routing import Routes

routes = Routes()
GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

GOOGLE_ACCOUNT_NO_STORE_PATHS = frozenset({
    "/account",
    "/account/google/link",
    "/account/google/callback",
    "/account/google/unlink",
    "/login/google",
})


def install_account_no_store_policy(app):
    """Keep OAuth/account pages out of shared caches."""
    @app.after_request
    def no_store_account_pages(response):
        if request.path in GOOGLE_ACCOUNT_NO_STORE_PATHS:
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response



def _google_config():
    return tuple(
        current_app.config.get(key) or os.environ.get(key, "")
        for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI")
    )


def _refresh_token_storage_configured():
    return bool(
        current_app.config.get("DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY")
        or os.environ.get("DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY")
    )


def _csrf_valid():
    supplied = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return (
        isinstance(supplied, str) and isinstance(expected, str)
        and 32 <= len(supplied) <= 256
        and secrets.compare_digest(supplied, expected)
    )


def start_google_authorization(discord_user_id, discord_refresh_token):
    """Create an encrypted one-time attempt and redirect to Google OIDC + PKCE."""
    client_id, client_secret, redirect_uri = _google_config()
    if not all((client_id, client_secret, redirect_uri, discord_refresh_token)) or not _refresh_token_storage_configured():
        raise RuntimeError("Google OAuth is not configured")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    get_bot_service().account_create_pending_google_link(
        discord_user_id, state, nonce, verifier, discord_refresh_token, 600
    )
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid",
        "state": state,
        "nonce": nonce,
        "code_challenge": create_code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return redirect(f"{GOOGLE_AUTHORIZE_URL}?{urlencode(params)}")


@routes.route("/account", methods=["GET"])
@dash_login_required
def account_settings():
    user = session.get("dash_user") or {}
    storage_configured = _refresh_token_storage_configured()
    google_link_enabled = bool(all(_google_config()) and storage_configured)
    status = {"linked": False, "linked_at": None}
    if storage_configured:
        try:
            # Read link status whenever encrypted storage is available, even if
            # Google provider credentials are temporarily absent. This keeps an
            # existing association visible and lets the user unlink it.
            status = get_bot_service().account_google_link_status(user["id"])
        except Exception as exc:
            # An absent/invalid encryption key or unavailable durable store must
            # disable the optional integration, not break ordinary account settings.
            current_app.logger.warning(
                "Google account-link status unavailable (%s)", type(exc).__name__
            )
            storage_configured = False
            google_link_enabled = False
    return render_template(
        "account.html",
        user=user,
        google_status=status,
        google_link_enabled=google_link_enabled,
    )


def _start_discord_reauthorization(intent):
    discord_client_id = current_app.config.get("DISCORD_CLIENT_ID", "")
    discord_redirect = current_app.config.get("DISCORD_REDIRECT_URI", "")
    if not all((discord_client_id, discord_redirect)):
        abort(503, description="Discord OAuth is not configured")
    user = session.get("dash_user") or {}
    user_id = user.get("id")
    if not isinstance(user_id, str) or not user_id.isdecimal():
        abort(401)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    session["oauth_state"] = state
    session["oauth_state_created_at"] = time.time()
    session["oauth_code_verifier"] = verifier
    session["oauth_intent"] = intent
    session["link_discord_user_id"] = user_id
    params = {
        "client_id": discord_client_id,
        "redirect_uri": discord_redirect,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state,
        "code_challenge": create_code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "consent",
    }
    return redirect(f"{DISCORD_API_BASE}/oauth2/authorize?{urlencode(params)}")


@routes.route("/account/google/link", methods=["POST"])
@dash_login_required
def account_google_link_start():
    if not _csrf_valid():
        abort(400, description="Invalid or missing CSRF token")
    google_client_id, google_secret, google_redirect = _google_config()
    if not all((google_client_id, google_secret, google_redirect)) or not _refresh_token_storage_configured():
        abort(503, description="Google account linking is not configured")
    return _start_discord_reauthorization("google_link")


@routes.route("/account/google/unlink", methods=["POST"])
@dash_login_required
def account_google_unlink():
    if not _csrf_valid():
        abort(400, description="Invalid or missing CSRF token")
    return _start_discord_reauthorization("google_unlink")


@routes.route("/login/google", methods=["GET"])
def login_google_start():
    client_id, client_secret, redirect_uri = _google_config()
    if not all((client_id, client_secret, redirect_uri)) or not _refresh_token_storage_configured():
        abort(503, description="Google sign-in is not configured")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    try:
        get_bot_service().account_create_pending_google_login(state, nonce, verifier, 600)
    except Exception as exc:
        current_app.logger.warning(
            "Google sign-in state creation unavailable (%s)", type(exc).__name__
        )
        abort(503, description="Google sign-in is temporarily unavailable")
    session.clear()
    # Bind this pre-authentication flow to the initiating browser session to
    # prevent login-CSRF (an attacker must not log a victim into the attacker's account).
    session["google_login_state_digest"] = hashlib.sha256(state.encode("ascii")).hexdigest()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid",
        "state": state,
        "nonce": nonce,
        "code_challenge": create_code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return redirect(f"{GOOGLE_AUTHORIZE_URL}?{urlencode(params)}")


def _complete_google_login(state, code, service):
    expected_state_digest = session.get("google_login_state_digest")
    actual_state_digest = hashlib.sha256(state.encode("ascii")).hexdigest()
    if (
        not isinstance(expected_state_digest, str)
        or not secrets.compare_digest(expected_state_digest, actual_state_digest)
    ):
        return "Google sign-in state is not bound to this browser session", 403
    try:
        nonce_digest = service.account_pending_google_login_nonce_digest(state)
        verifier = service.account_pending_google_login_code_verifier(state)
    except Exception as exc:
        current_app.logger.warning(
            "Google sign-in state unavailable (%s)", type(exc).__name__
        )
        return "Google sign-in is temporarily unavailable", 503
    if not isinstance(nonce_digest, str) or not is_valid_code_verifier(verifier):
        return "Invalid or expired Google sign-in attempt", 403
    client_id, client_secret, redirect_uri = _google_config()
    if not all((client_id, client_secret, redirect_uri)):
        return "Google sign-in is not configured", 503
    try:
        response = _oauth_http_client().post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10,
            allow_redirects=False,
        )
        if response.status_code != 200:
            return "Google token exchange failed", 400
        token_data = response.json()
        encoded_id_token = token_data.get("id_token") if isinstance(token_data, dict) else None
        identity = verify_google_id_token(
            encoded_id_token, audience=client_id, expected_nonce_digest=nonce_digest
        )
        if not service.account_consume_pending_google_login(state):
            return "Google sign-in attempt expired or was already used", 403
        session.pop("google_login_state_digest", None)
        discord_user_id = service.account_resolve_google_identity(
            identity["issuer"], identity["subject"]
        )
        if not isinstance(discord_user_id, str) or not discord_user_id.isdecimal():
            return "This Google account is not linked. Sign in with Discord and link it in account settings.", 403
        discord_client_id, discord_client_secret, _discord_redirect = _oauth_config()
        credentials = service.account_refresh_discord_credentials(
            discord_user_id, discord_client_id, discord_client_secret
        )
        if not isinstance(credentials, dict):
            return "Unable to restore the linked Discord session. Please sign in with Discord.", 401
        access_token = credentials.get("access_token")
        expires_in = credentials.get("expires_in")
        user_data = credentials.get("user")
        if (
            not isinstance(access_token, str)
            or not access_token
            or not isinstance(user_data, dict)
            or str(user_data.get("id", "")) != discord_user_id
            or isinstance(expires_in, bool)
            or not isinstance(expires_in, (int, float))
            or not 0 < expires_in <= 86400
        ):
            return "Unable to restore the linked Discord session. Please sign in with Discord.", 401
    except (OAuthTransportError, GoogleIdentityError, ValueError):
        return "Google identity verification failed", 400
    except Exception as exc:
        current_app.logger.warning(
            "Google sign-in identity resolution unavailable (%s)", type(exc).__name__
        )
        return "Google sign-in is temporarily unavailable", 503

    from web.auth import _session_backend_action
    session.clear()
    try:
        _session_backend_action("rotate_session")
    except Exception as exc:
        current_app.logger.warning(
            "Google sign-in session rotation unavailable (%s)", type(exc).__name__
        )
        session.clear()
        return "Session storage is temporarily unavailable", 503
    session["access_token"] = access_token
    session["token_expires_at"] = time.time() + min(float(expires_in), 86400)
    session["dash_user"] = user_data
    session["csrf_token"] = secrets.token_urlsafe(32)
    try:
        user_name = user_data.get("global_name") or user_data.get("username") or "Discord user"
        service.api_record_audit(
            "global", discord_user_id, user_name, "Dashboard login", "Google OIDC"
        )
    except Exception as exc:
        # The Google login is already established; audit storage is secondary.
        print(f"[AUTH] Google dashboard login audit failed ({type(exc).__name__})", flush=True)
    return redirect(url_for("dash_login"))


@routes.route("/account/google/callback", methods=["GET"])
def account_google_callback():
    states, codes = request.args.getlist("state"), request.args.getlist("code")
    if len(states) != 1 or len(codes) != 1:
        return "Invalid Google OAuth response", 400
    state, code = states[0], codes[0]
    if not is_valid_oauth_code(code):
        return "Invalid Google OAuth code", 400
    try:
        service = get_bot_service()
        pending_link_user_id = service.account_pending_google_discord_user_id(state)
    except Exception as exc:
        current_app.logger.warning(
            "Google OAuth callback service unavailable (%s)", type(exc).__name__
        )
        return "Google OAuth is temporarily unavailable", 503
    if pending_link_user_id is None:
        return _complete_google_login(state, code, service)
    user = session.get("dash_user")
    user_id = user.get("id") if isinstance(user, dict) else None
    if not isinstance(user_id, str) or not user_id.isdecimal():
        return redirect(url_for("dash_login"))

    try:
        pending_user_id = service.account_pending_google_discord_user_id(state)
        nonce_digest = service.account_pending_google_nonce_digest(state)
        verifier = service.account_pending_google_code_verifier(state)
    except Exception as exc:
        current_app.logger.warning(
            "Google account-link state unavailable (%s)", type(exc).__name__
        )
        return "Google account linking is temporarily unavailable", 503
    if (
        pending_user_id is None
        or not secrets.compare_digest(str(pending_user_id), user_id)
        or not isinstance(nonce_digest, str)
        or not is_valid_code_verifier(verifier)
    ):
        return "Invalid or expired Google account-link attempt", 403

    client_id, client_secret, redirect_uri = _google_config()
    if not all((client_id, client_secret, redirect_uri)):
        return "Google OAuth is not configured", 503
    try:
        response = _oauth_http_client().post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10,
            allow_redirects=False,
        )
        if response.status_code != 200:
            return "Google token exchange failed", 400
        token_data = response.json()
        encoded_id_token = token_data.get("id_token") if isinstance(token_data, dict) else None
        identity = verify_google_id_token(
            encoded_id_token, audience=client_id, expected_nonce_digest=nonce_digest
        )
        linked_user_id = service.account_complete_pending_google_link(
            state, identity["issuer"], identity["subject"]
        )
    except (OAuthTransportError, GoogleIdentityError, ValueError):
        return "Google identity verification failed", 400
    except Exception as exc:
        current_app.logger.warning(
            "Google account-link completion unavailable (%s)", type(exc).__name__
        )
        return "Google account linking is temporarily unavailable", 503
    if linked_user_id is None or not secrets.compare_digest(str(linked_user_id), user_id):
        return "Google account-link attempt expired or was already used", 403
    try:
        user_name = (user or {}).get("global_name") or (user or {}).get("username") or "Discord user"
        service.api_record_audit(
            "global", user_id, user_name, "Google account linked", "Account settings"
        )
    except Exception as exc:
        current_app.logger.warning(
            "Google account link audit failed (%s)", type(exc).__name__
        )
    return redirect(url_for("account_settings"))
