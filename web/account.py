"""Optional Google account association routes.

Discord remains the canonical Nexus identity. Google claims are accepted only
after signature and OIDC validation; email is never used for account matching.
"""
import secrets
from urllib.parse import urlencode

from flask import abort, current_app, redirect, render_template, request, session, url_for

from web.auth import DISCORD_API_BASE, OAuthTransportError, _oauth_http_client, dash_login_required
from web.bot_service import get_bot_service
from web.google_oauth import GoogleIdentityError, verify_google_id_token
from web.oauth_utils import create_code_challenge, is_valid_oauth_code, is_valid_code_verifier
from web.routing import Routes

routes = Routes()
GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def _google_config():
    return (
        current_app.config.get("GOOGLE_CLIENT_ID", ""),
        current_app.config.get("GOOGLE_CLIENT_SECRET", ""),
        current_app.config.get("GOOGLE_REDIRECT_URI", ""),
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
    client_id, _client_secret, redirect_uri = _google_config()
    if not all((client_id, redirect_uri, discord_refresh_token)):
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
    status = get_bot_service().account_google_link_status(user["id"])
    return render_template("account.html", user=user, google_status=status)


@routes.route("/account/google/link", methods=["POST"])
@dash_login_required
def account_google_link_start():
    if not _csrf_valid():
        abort(400, description="Invalid or missing CSRF token")
    google_client_id, _google_secret, google_redirect = _google_config()
    discord_client_id = current_app.config.get("DISCORD_CLIENT_ID", "")
    discord_redirect = current_app.config.get("DISCORD_REDIRECT_URI", "")
    if not all((google_client_id, google_redirect, discord_client_id, discord_redirect)):
        abort(503, description="Google account linking is not configured")
    user = session.get("dash_user") or {}
    user_id = user.get("id")
    if not isinstance(user_id, str) or not user_id.isdecimal():
        abort(401)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    session["oauth_state"] = state
    session["oauth_state_created_at"] = time.time()
    session["oauth_code_verifier"] = verifier
    session["oauth_intent"] = "google_link"
    session["link_discord_user_id"] = user_id
    params = {
        "client_id": discord_client_id,
        "redirect_uri": discord_redirect,
        "response_type": "code",
        "scope": "identify",
        "state": state,
        "code_challenge": create_code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "consent",
    }
    return redirect(f"{DISCORD_API_BASE}/oauth2/authorize?{urlencode(params)}")


@routes.route("/account/google/callback", methods=["GET"])
def account_google_callback():
    states, codes = request.args.getlist("state"), request.args.getlist("code")
    if len(states) != 1 or len(codes) != 1:
        return "Invalid Google OAuth response", 400
    state, code = states[0], codes[0]
    if not is_valid_oauth_code(code):
        return "Invalid Google OAuth code", 400
    user = session.get("dash_user")
    user_id = user.get("id") if isinstance(user, dict) else None
    if not isinstance(user_id, str) or not user_id.isdecimal():
        return redirect(url_for("dash_login"))

    service = get_bot_service()
    try:
        pending_user_id = service.account_pending_google_discord_user_id(state)
        nonce_digest = service.account_pending_google_nonce_digest(state)
        verifier = service.account_pending_google_code_verifier(state)
    except Exception:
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
    except Exception:
        return "Google account linking is temporarily unavailable", 503
    if linked_user_id is None or not secrets.compare_digest(str(linked_user_id), user_id):
        return "Google account-link attempt expired or was already used", 403
    return redirect(url_for("account_settings"))


@routes.route("/account/google/unlink", methods=["POST"])
@dash_login_required
def account_google_unlink():
    if not _csrf_valid():
        abort(400, description="Invalid or missing CSRF token")
    abort(501, description="Google unlink is not available yet")
