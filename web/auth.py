"""web.auth -- connexion au dashboard via OAuth2 Discord, et garde-fous des pages admin.

Extrait de main.py (étape 2b-2a). `dash_login_required` et `dash_guild_admin_required` sont
réutilisés par toutes les pages /dashboard/*. Ce module n'importe JAMAIS main.py (le bot
vient de `core.bot`). Les routes sont enregistrées sur l'app par main.py via
`routes.register(api)` en gardant les noms d'endpoints d'origine (cf. web/routing.py).
"""
from functools import wraps
import datetime
import re
import secrets
import time
from urllib.parse import urlencode
import importlib
import os

from flask import current_app, jsonify, redirect, render_template, request, session, url_for

from web.oauth_utils import OAUTH_STATE_MAX_AGE, create_code_challenge, is_finite_number, is_fresh_state_timestamp, is_valid_code_verifier, is_valid_oauth_code
from web.bot_service import get_bot_service
from web.routing import Routes

routes = Routes()


class OAuthTransportError(Exception):
    """A network failure while contacting Discord's OAuth or identity API."""


class _LazyRequestsTransport:
    """Load requests only when the default non-Worker transport is actually used."""

    @staticmethod
    def _request(method, *args, **kwargs):
        try:
            requests_module = importlib.import_module("requests")
        except ImportError as exc:
            raise OAuthTransportError("No Discord HTTP transport is configured") from exc
        try:
            return getattr(requests_module, method)(*args, **kwargs)
        except requests_module.RequestException as exc:
            raise OAuthTransportError("Discord HTTP request failed") from exc

    def get(self, *args, **kwargs):
        return self._request("get", *args, **kwargs)

    def post(self, *args, **kwargs):
        return self._request("post", *args, **kwargs)


# Kept as a patchable compatibility seam for the existing Requests-based tests.
requests = _LazyRequestsTransport()


def _oauth_http_client():
    """Return an app-injected transport or the lazy Requests compatibility client."""
    client = current_app.config.get("DISCORD_HTTP_CLIENT")
    return requests if client is None else client


def _oauth_config():
    """Resolve OAuth credentials exclusively from the current Flask app."""
    return (
        current_app.config.get("DISCORD_CLIENT_ID", ""),
        current_app.config.get("DISCORD_CLIENT_SECRET", ""),
        current_app.config.get("DISCORD_REDIRECT_URI", ""),
    )
DISCORD_API_BASE = "https://discord.com/api"
ADMINISTRATOR_PERM = 0x8
MAX_DISCORD_PERMISSION_BITS = (1 << 64) - 1
GUILD_ID_RE = re.compile(r"^\d{17,20}$")  # valide un vrai snowflake Discord


def _session_backend_action(action):
    """Invoke an optional lifecycle hook on an injected server-side session backend.

    Flask's default signed-cookie interface intentionally has no such hooks.
    A durable backend can implement rotate_session(session) and
    revoke_session(session) to invalidate opaque IDs at the storage layer.
    """
    callback = getattr(current_app.session_interface, action, None)
    if callable(callback):
        callback(session)


def dash_login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        expires_at = session.get("token_expires_at")
        now = time.time()
        if (
            not isinstance(session.get("access_token"), str)
            or not session.get("access_token")
            or not is_finite_number(expires_at)
            or expires_at <= now
            or expires_at > now + 100 * 365 * 24 * 60 * 60
        ):
            try:
                _session_backend_action("revoke_session")
            except Exception as exc:
                # Credentials must not survive a failed backend revocation.
                current_app.logger.warning(
                    "Expired dashboard session revocation unavailable (%s)",
                    type(exc).__name__,
                )
            finally:
                session.clear()
            return redirect(url_for("dash_login"))
        return f(*args, **kwargs)
    return wrapper


def get_user_admin_guilds():
    """Fetch current Discord permissions for every dashboard authorization check.

    A cached guild list can keep a user authorized after they lose Administrator
    access. If Discord cannot confirm the current list, fail closed instead of
    falling back to stale permissions.
    """
    access_token = session.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return None

    try:
        response = _oauth_http_client().get(
            f"{DISCORD_API_BASE}/users/@me/guilds",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
            allow_redirects=False,
        )
    except OAuthTransportError:
        return None
    except Exception as exc:
        current_app.logger.warning(
            "Discord permission lookup transport unavailable (%s)",
            type(exc).__name__,
        )
        return None

    if response.status_code == 401:
        try:
            _session_backend_action("revoke_session")
        except Exception as exc:
            # A backend outage must not keep an invalid token in the session.
            current_app.logger.warning(
                "Discord unauthorized session revocation unavailable (%s)",
                type(exc).__name__,
            )
        finally:
            session.clear()
        return None
    if response.status_code != 200:
        return None

    try:
        guilds = response.json()
    except (TypeError, ValueError):
        return None
    if not isinstance(guilds, list):
        return None

    admin_guilds = []
    for guild in guilds:
        if not isinstance(guild, dict):
            continue
        guild_id = guild.get("id")
        permissions = guild.get("permissions")
        if not isinstance(guild_id, str) or not GUILD_ID_RE.fullmatch(guild_id):
            continue
        if isinstance(permissions, bool):
            continue
        if isinstance(permissions, str):
            # Discord permission bitfields fit in an unsigned 64-bit integer.
            # Bound the decimal input before int() to avoid oversized conversions.
            if not permissions.isdecimal() or len(permissions) > 20:
                continue
            permissions = int(permissions)
        elif not isinstance(permissions, int):
            continue
        if not 0 <= permissions <= MAX_DISCORD_PERMISSION_BITS:
            continue
        if permissions & ADMINISTRATOR_PERM == ADMINISTRATOR_PERM:
            admin_guilds.append(guild)

    return admin_guilds


def dash_guild_admin_required(f):
    """Vérifie que guild_id dans l'URL est un serveur où l'user est admin ET où le bot est présent."""
    @wraps(f)
    def wrapper(guild_id, *args, **kwargs):
        if not GUILD_ID_RE.match(guild_id):
            return jsonify({"error": "Invalid guild id"}), 400
        admin_guilds = get_user_admin_guilds()
        if admin_guilds is None:
            if session.get("access_token"):
                return jsonify({"error": "Unable to verify Discord server permissions. Please try again shortly."}), 503
            return redirect(url_for("dash_login"))
        admin_guild_ids = {g_["id"] for g_ in admin_guilds}
        if guild_id not in admin_guild_ids:
            return jsonify({"error": "Forbidden"}), 403
        try:
            presence = get_bot_service().guild_presence(guild_id)
        except Exception as exc:
            current_app.logger.warning(
                "Dashboard guild presence check unavailable (%s)",
                type(exc).__name__,
            )
            return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
        if not presence["bot_ready"] or not presence["guild_present"]:
            return jsonify({"error": "Bot not present on this server"}), 403
        return f(guild_id, *args, **kwargs)
    return wrapper


@routes.route("/login")
def dash_login():
    """Render the public login/landing page and, for authenticated users, server selection."""
    user = session.get("dash_user")
    expires_at = session.get("token_expires_at")
    access_token = session.get("access_token")
    authenticated = (
        isinstance(user, dict)
        and isinstance(user.get("id"), str)
        and re.fullmatch(r"\d{17,20}", user.get("id", "")) is not None
        and isinstance(access_token, str)
        and bool(access_token)
        and is_finite_number(expires_at)
        and time.time() < expires_at <= time.time() + 100 * 365 * 24 * 60 * 60
    )
    guilds = []
    server_error = None
    login_history = []
    avatar_url = None
    if authenticated:
        user_id = user["id"]
        avatar_hash = user.get("avatar")
        if isinstance(avatar_hash, str) and re.fullmatch(r"[A-Za-z0-9_]{1,128}", avatar_hash):
            avatar_url = f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_hash}.png?size=128"
        else:
            avatar_url = f"https://cdn.discordapp.com/embed/avatars/{int(user_id) % 6}.png"
        admin_guilds = get_user_admin_guilds()
        if admin_guilds is None:
            server_error = "Unable to load your Discord servers. Please retry." if session.get("lang", "en") != "fr" else "Impossible de charger vos serveurs Discord. Réessayez."
        else:
            try:
                bot_guild_ids = set(get_bot_service().available_guild_ids([guild["id"] for guild in admin_guilds]))
                guilds = [guild for guild in admin_guilds if guild["id"] in bot_guild_ids]
            except Exception as exc:
                current_app.logger.warning(
                    "Dashboard server selection service unavailable (%s)",
                    type(exc).__name__,
                )
                server_error = (
                    "Nexus service is temporarily unavailable. Please retry."
                    if session.get("lang", "en") != "fr"
                    else "Le service Nexus est temporairement indisponible. Réessayez."
                )
                guilds = []
        try:
            records = get_bot_service().api_audit_snapshot("global", limit=100)
            login_history = [
                {
                    "action": record.get("action", "Dashboard login"),
                    "timestamp": (
                        record["timestamp"].astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                        if isinstance(record.get("timestamp"), datetime.datetime)
                        else "—"
                    ),
                }
                for record in records
                if isinstance(record, dict)
                and record.get("actor_id") == user_id
                and record.get("action") == "Dashboard login"
            ][:5]
        except Exception as exc:
            # Login history is best-effort; it must never block access to the dashboard.
            current_app.logger.warning(
                "Dashboard login history unavailable (%s)", type(exc).__name__
            )
            login_history = []
    else:
        user = None
    return render_template(
        "login.html",
        user=user,
        authenticated=authenticated,
        avatar_url=avatar_url,
        guilds=guilds,
        server_error=server_error,
        login_history=login_history,
        google_login_enabled=all(
            current_app.config.get(key) or os.environ.get(key)
            for key in (
                "GOOGLE_CLIENT_ID",
                "GOOGLE_CLIENT_SECRET",
                "GOOGLE_REDIRECT_URI",
                "DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY",
            )
        ),
    )


@routes.route("/login/discord")
def dash_login_discord():
    client_id, _client_secret, redirect_uri = _oauth_config()
    if not client_id or not redirect_uri:
        return jsonify({"error": "Discord OAuth is not configured"}), 503
    state = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    code_challenge = create_code_challenge(code_verifier)
    session["oauth_state"] = state
    session["oauth_state_created_at"] = time.time()
    session["oauth_code_verifier"] = code_verifier
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    query = urlencode(params)
    return redirect(f"{DISCORD_API_BASE}/oauth2/authorize?{query}")


@routes.route("/callback")
def dash_callback():
    # OAuth parameters must be unambiguous. Reject parameter-pollution attempts
    # instead of silently trusting the first value supplied by the client.
    states = request.args.getlist("state")
    if len(states) != 1:
        session.pop("oauth_state", None)
        session.pop("oauth_state_created_at", None)
        session.pop("oauth_code_verifier", None)
        return jsonify({"error": "Invalid state"}), 403
    state = states[0]
    expected_state = session.get("oauth_state")
    state_created_at = session.get("oauth_state_created_at")
    code_verifier = session.get("oauth_code_verifier")
    now = time.time()
    state_is_fresh = is_fresh_state_timestamp(state_created_at, now)
    verifier_is_valid = is_valid_code_verifier(code_verifier)
    if (
        not isinstance(state, str)
        or not state
        or not isinstance(expected_state, str)
        or not expected_state
        or not state_is_fresh
        or not secrets.compare_digest(state, expected_state)
        or not verifier_is_valid
    ):
        session.pop("oauth_state", None)
        session.pop("oauth_state_created_at", None)
        session.pop("oauth_code_verifier", None)
        return jsonify({"error": "Invalid state"}), 403

    # Server-side stores can consume state with an atomic compare-and-swap.
    # This prevents two concurrent callbacks from both redeeming the same
    # state/PKCE verifier. Cookie sessions retain the legacy local fallback.
    consume_state = getattr(current_app.session_interface, "consume_oauth_state", None)
    if callable(consume_state):
        try:
            consumed = consume_state(session, state)
        except Exception as exc:
            current_app.logger.warning(
                "OAuth session state consumption unavailable (%s)",
                type(exc).__name__,
            )
            session.clear()
            return jsonify({"error": "OAuth session storage unavailable"}), 503
        if not consumed:
            # A concurrent callback may have consumed this state already.
            # Do not revoke the shared session ID used by the winning request.
            return jsonify({"error": "Invalid state"}), 403
    else:
        session.pop("oauth_state", None)
        session.pop("oauth_state_created_at", None)
        session.pop("oauth_code_verifier", None)

    codes = request.args.getlist("code")
    if not codes:
        return jsonify({"error": "Missing code"}), 400
    if len(codes) != 1:
        return jsonify({"error": "Invalid code"}), 400
    code = codes[0]
    if not is_valid_oauth_code(code):
        return jsonify({"error": "Invalid code"}), 400

    client_id, client_secret, redirect_uri = _oauth_config()
    if not all((client_id, client_secret, redirect_uri)):
        session.clear()
        return jsonify({"error": "Discord OAuth is not configured"}), 503

    # Preserve only the explicit, session-bound account-link intent across the
    # authorization-code exchange. All other pre-authentication state is cleared.
    oauth_intent = session.get("oauth_intent")
    link_discord_user_id = session.get("link_discord_user_id")
    session.clear()

    try:
        token_r = _oauth_http_client().post(
            f"{DISCORD_API_BASE}/oauth2/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10,
            allow_redirects=False,
        )
        if token_r.status_code != 200:
            return jsonify({"error": "Token exchange failed"}), 400

        token_data = token_r.json()
        access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        # Discord's bearer token is opaque, but it must be bounded and safe for
        # an HTTP Authorization header. Reject whitespace and control characters.
        if (
            not isinstance(access_token, str)
            or len(access_token) > 4096
            or re.fullmatch(r"[A-Za-z0-9._~+/=-]+", access_token) is None
        ):
            return jsonify({"error": "Invalid token response"}), 502

        # Refresh tokens never enter the browser session; the link flow encrypts
        # them immediately in MongoDB after Discord identity is revalidated.
        refresh_token = token_data.get("refresh_token")

        expires_in = token_data.get("expires_in")
        if (
            isinstance(expires_in, bool)
            or not isinstance(expires_in, (int, float))
            or not is_finite_number(expires_in)
            or expires_in <= 0
        ):
            return jsonify({"error": "Invalid token expiration"}), 502

        user_r = _oauth_http_client().get(
            f"{DISCORD_API_BASE}/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
            allow_redirects=False,
        )
        if user_r.status_code != 200:
            return jsonify({"error": "Discord user lookup failed"}), 502

        user_data = user_r.json()
        user_id = user_data.get("id") if isinstance(user_data, dict) else None
        if not isinstance(user_id, str) or not re.fullmatch(r"\d{17,20}", user_id):
            return jsonify({"error": "Invalid Discord user response"}), 502
    except (OAuthTransportError, ValueError) as exc:
        current_app.logger.warning(
            "Discord OAuth callback exchange unavailable (%s)",
            type(exc).__name__,
        )
        return jsonify({"error": "Discord authentication is temporarily unavailable"}), 502

    if oauth_intent in {"google_link", "google_unlink"}:
        if (
            not isinstance(link_discord_user_id, str)
            or not secrets.compare_digest(link_discord_user_id, user_id)
        ):
            session.clear()
            return jsonify({"error": "Discord account reauthorization failed"}), 403

    if oauth_intent == "google_link":
        if (
            not isinstance(refresh_token, str)
            or not 1 <= len(refresh_token) <= 4096
            or re.fullmatch(r"[A-Za-z0-9._~+/=-]+", refresh_token) is None
        ):
            session.clear()
            return jsonify({"error": "Discord account reauthorization failed"}), 403

    # Rotate any pre-authentication identifier only after both OAuth exchange
    # and identity lookup succeed. Server-side backends must invalidate the old
    # opaque ID before persisting the authenticated session.
    if oauth_intent == "google_unlink":
        try:
            _session_backend_action("rotate_session")
            service = get_bot_service()
            service.account_unlink_google_for_discord_user(user_id)
        except Exception as exc:
            current_app.logger.warning(
                "Google account unlink unavailable (%s)", type(exc).__name__
            )
            session.clear()
            return jsonify({"error": "Unable to unlink Google account safely"}), 503
        try:
            user_name = user_data.get("global_name") or user_data.get("username") or "Discord user"
            service.api_record_audit(
                "global", user_id, user_name, "Google account unlinked", "Account settings"
            )
        except Exception as exc:
            current_app.logger.warning(
                "Google account unlink audit failed (%s)", type(exc).__name__
            )
        session["access_token"] = access_token
        session["token_expires_at"] = time.time() + min(expires_in, 60 * 60 * 24)
        session["dash_user"] = user_data
        session["csrf_token"] = secrets.token_urlsafe(32)
        return redirect(url_for("account_settings"))

    if oauth_intent == "google_link":
        try:
            _session_backend_action("rotate_session")
        except Exception as exc:
            current_app.logger.warning(
                "Google account-link session rotation unavailable (%s)",
                type(exc).__name__,
            )
            session.clear()
            return jsonify({"error": "OAuth session storage unavailable"}), 503
        session["access_token"] = access_token
        session["token_expires_at"] = time.time() + min(expires_in, 60 * 60 * 24)
        session["dash_user"] = user_data
        session["csrf_token"] = secrets.token_urlsafe(32)
        try:
            from web.account import start_google_authorization
            return start_google_authorization(user_id, refresh_token)
        except Exception as exc:
            current_app.logger.warning(
                "Google account-link authorization start unavailable (%s)",
                type(exc).__name__,
            )
            session.clear()
            return jsonify({"error": "Unable to start Google account linking"}), 503

    try:
        _session_backend_action("rotate_session")
    except Exception as exc:
        current_app.logger.warning(
            "Discord OAuth session rotation unavailable (%s)", type(exc).__name__
        )
        # A failed rotation must never fall through to an authenticated save.
        # The old identifier may already be revoked, so clear local state and
        # require a fresh OAuth attempt rather than reusing either session.
        session.clear()
        return jsonify({"error": "OAuth session storage unavailable"}), 503

    # Store credentials only after both OAuth exchange and identity lookup succeed.
    session["access_token"] = access_token
    session["token_expires_at"] = time.time() + min(expires_in, 60 * 60 * 24)
    session["dash_user"] = user_data
    session["csrf_token"] = secrets.token_urlsafe(32)

    try:
        user_name = user_data.get("global_name") or user_data.get("username") or "Discord user"
        get_bot_service().api_record_audit(
            "global", user_id, user_name, "Dashboard login", "Discord OAuth"
        )
    except Exception as exc:
        # Authentication success must not depend on audit storage availability.
        print(
            f"[AUTH] Discord dashboard login audit failed ({type(exc).__name__})",
            flush=True,
        )

    return redirect(url_for("dash_login"))


@routes.route("/logout", methods=["POST"])
def dash_logout():
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if (
        not isinstance(token, str)
        or not isinstance(expected, str)
        or re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token) is None
        or re.fullmatch(r"[A-Za-z0-9_-]{32,256}", expected) is None
        or not secrets.compare_digest(token, expected)
    ):
        return jsonify({"error": "Invalid CSRF token"}), 403
    try:
        _session_backend_action("revoke_session")
    except Exception as exc:
        # Never leave credentials in a session after logout invalidation fails.
        current_app.logger.warning(
            "Dashboard logout session revocation unavailable (%s)", type(exc).__name__
        )
        session.clear()
        return jsonify({"error": "Unable to revoke session. Please retry."}), 503
    session.clear()
    return redirect(url_for("dash_login"))
