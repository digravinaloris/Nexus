"""web.verify -- public Cloudflare Turnstile verification page.

The URL token is the only credential: bound to a guild and member, valid for
10 minutes, single-use, with at most three failed attempts. No Discord login
or browser session is required.
"""
from flask import current_app, make_response, render_template, request
from urllib.parse import urlsplit

from security.turnstile import MAX_ATTEMPTS, check_turnstile, turnstile_configured
from web.bot_service import get_bot_service
from web.routing import Routes

routes = Routes()


def _turnstile_settings():
    config = current_app.config
    return (
        config.get("TURNSTILE_SITE_KEY", ""),
        config.get("TURNSTILE_SECRET_KEY", ""),
        config.get("PUBLIC_BASE_URL", ""),
    )


def _turnstile_is_configured():
    site, secret, base_url = _turnstile_settings()
    return turnstile_configured(site, secret, base_url)


def _page(template, status=200, **ctx):
    resp = make_response(render_template(template, **ctx), status)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _message(title, message, status=200):
    return _page("verify_message.html", status, title=title, message=message)


def _form(doc, status=200, error=None, service=None):
    site, _, _ = _turnstile_settings()
    service = get_bot_service() if service is None else service
    return _page(
        "verify.html",
        status,
        site_key=site,
        error=error,
        guild_name=service.guild_name(doc["guild_id"]),
        attempts_left=doc.get(
            "attempts_left",
            max(0, doc.get("max_attempts", MAX_ATTEMPTS) - doc.get("attempts", 0)),
        ),
    )


def _service_unavailable(exc=None):
    if exc is None:
        current_app.logger.warning("Public verification service unavailable")
    else:
        current_app.logger.warning(
            "Public verification service unavailable (%s)", type(exc).__name__
        )
    return _message(
        "Verification unavailable",
        "The verification service is temporarily unavailable. Please try again.",
        503,
    )


@routes.route("/verify/<token>", methods=["GET"])
def verify_page(token):
    if not _turnstile_is_configured():
        return _message("Verification unavailable", "Web verification isn't enabled on this bot.", 503)
    try:
        service = get_bot_service()
        doc = service.verify_challenge_form_snapshot(token)
        if doc is None:
            return _message("Link expired", "This verification link is invalid, expired or already used. "
                                            "Go back to Discord and click the Verify button again.", 410)
        return _form(doc, service=service)
    except Exception as exc:
        return _service_unavailable(exc)


@routes.route("/verify/<token>", methods=["POST"])
def verify_submit(token):
    if not _turnstile_is_configured():
        return _message("Verification unavailable", "Web verification isn't enabled on this bot.", 503)
    try:
        service = get_bot_service()
        doc = service.verify_challenge_form_snapshot(token)
        if doc is None:
            return _message("Link expired", "This verification link is invalid, expired or already used. "
                                            "Go back to Discord and click the Verify button again.", 410)
    except Exception as exc:
        return _service_unavailable(exc)

    response_token = request.form.get("cf-turnstile-response", "").strip()
    if not response_token:
        return _form(doc, 400, "Please complete the check before continuing.", service=service)

    _, secret, base_url = _turnstile_settings()
    expected_hostname = (urlsplit(base_url).hostname or "") if isinstance(base_url, str) else ""
    ok, reason = check_turnstile(
        response_token,
        None,  # Forwarded IPs are untrusted until a proxy hop policy is configured.
        http_client=current_app.config.get("TURNSTILE_HTTP_CLIENT"),
        secret_key=secret,
        expected_hostname=expected_hostname,
    )
    if not ok:
        if reason == "service_unavailable":
            return _form(doc, 503, "The verification service is unreachable. Please try again in a moment.", service=service)
        try:
            service.verify_record_failed_attempt(token)
            updated = service.verify_challenge_form_snapshot(token)
        except Exception as exc:
            return _service_unavailable(exc)
        if updated is None:
            return _message("Too many attempts", "This link has been disabled. Go back to Discord and click "
                                                 "the Verify button again.", 410)
        return _form(updated, 400, "The check failed. Please try again.", service=service)

    try:
        result = service.verify_complete(token)
    except Exception as exc:
        # Exception messages may contain request, provider, or credential data.
        # Keep the diagnostic useful without writing the exception payload to logs.
        print(f"[VERIFY] completion failed ({type(exc).__name__})", flush=True)
        return _message(
            "Verification failed",
            "The verification attempt could not finish. Return to Discord and request a new verification link. "
            "If the problem continues, contact a moderator.",
            500,
        )
    if result is None:
        return _message("Link expired", "This verification link was already used.", 410)
    if result.get("granted") is not True:
        error = result.get("error")
        if not isinstance(error, str) or not 1 <= len(error) <= 500:
            error = "Something went wrong while giving you access. Please contact a moderator."
        return _message(
            "Verification failed",
            f"{error} Return to Discord and request a new verification link. "
            "If the problem continues, contact a moderator.",
            500,
        )
    return _message("You're verified ✅", "You can close this tab and go back to Discord: the server is now unlocked.")
