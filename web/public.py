"""Public pages: health JSON, status, emergency lock switch, and appeals."""
import datetime
import os

from flask import Response, current_app, jsonify, render_template, request, send_from_directory
import pyotp

from web.bot_service import get_bot_service
from web.routing import Routes

routes = Routes()

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@routes.route('/')
def home():
    # Keep the historical JSON health endpoint for hosting and uptime checks.
    try:
        snapshot = get_bot_service().health_snapshot()
    except Exception:
        current_app.logger.warning("Public health snapshot unavailable")
        return jsonify({"status": "unavailable"}), 503
    return jsonify(snapshot)


@routes.route('/favicon.ico')
def favicon():
    return send_from_directory(ROOT_DIR, "Nexus.png", mimetype="image/png", max_age=86400)


@routes.route("/static/nexus.css")
def static_nexus_css():
    """Serve the shared stylesheet from the explicit, allowlisted asset path."""
    return send_from_directory(
        os.path.join(ROOT_DIR, "static"),
        "nexus.css",
        mimetype="text/css",
        conditional=True,
    )


def install_static_asset_cache_policy(app):
    """Set long-lived caching only for the exact versioned public stylesheet."""
    @app.after_request
    def cache_static_nexus_css(response):
        if request.endpoint != "static_nexus_css":
            return response
        asset_version = app.config.get("STATIC_ASSET_VERSION")
        if asset_version and request.args.get("v") == asset_version:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
        return response


def _killswitch_token_doc(token, service=None):
    service = get_bot_service() if service is None else service
    doc = service.public_get_killswitch_token(token)
    if not doc:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    expires_at = doc["expires_at"]
    if expires_at.tzinfo is None:
        # MongoDB may return naive UTC datetimes; normalize before comparison.
        expires_at = expires_at.replace(tzinfo=datetime.timezone.utc)
    if doc.get("used") or expires_at < now or doc.get("attempts", 0) >= 5:
        return None
    return doc


def get_client_ip():
    """Return the peer address; forwarded headers are untrusted by default."""
    return request.remote_addr or "unknown"


@routes.route("/admin/kill-switch/<token>", methods=["GET"])
def killswitch_confirm_page(token):
    ip = get_client_ip()
    try:
        service = get_bot_service()
        if _killswitch_token_doc(token, service) is None:
            try:
                service.api_record_audit(
                    "global", None, f"Unknown (IP {ip})",
                    "Viewed an invalid/expired kill-switch link",
                )
            except Exception:
                current_app.logger.warning(
                    "Kill-switch invalid-link audit recording failed"
                )
            return render_template("killswitch_invalid.html"), 410
        try:
            service.api_record_audit(
                "global", None, f"Unknown (IP {ip})",
                "Opened the kill-switch confirmation page",
            )
        except Exception:
            current_app.logger.warning(
                "Kill-switch confirmation audit recording failed"
            )
        locked = service.public_global_lock_state()
    except Exception:
        current_app.logger.warning("Kill-switch confirmation unavailable")
        return "Service temporarily unavailable", 503
    return render_template(
        "killswitch_confirm.html",
        locked=locked,
        error=False,
    )


@routes.route("/admin/kill-switch/<token>", methods=["POST"])
def killswitch_submit(token):
    ip = get_client_ip()
    try:
        service = get_bot_service()
        doc = _killswitch_token_doc(token, service)
    except Exception:
        current_app.logger.warning("Kill-switch submission unavailable")
        return "Service temporarily unavailable", 503
    if doc is None:
        return render_template("killswitch_invalid.html"), 410

    code = request.form.get("code", "").strip()
    totp_secret = current_app.config.get("TOTP_SECRET")
    valid = bool(totp_secret) and bool(code) and pyotp.TOTP(totp_secret).verify(
        code, valid_window=1
    )

    if not valid:
        try:
            new_attempts = service.public_increment_killswitch_attempts(token)
            if new_attempts is None:
                return render_template("killswitch_invalid.html"), 410
            attempts_left = max(0, 5 - new_attempts)
            try:
                service.api_record_audit(
                    "global", None, f"Unknown (IP {ip})",
                    "Failed kill-switch code attempt", f"{new_attempts}/5 attempts used",
                )
            except Exception:
                # The attempt counter is already committed; audit failure must
                # not disguise the consumed attempt as an unprocessed request.
                current_app.logger.warning(
                    "Kill-switch failed-attempt audit recording failed"
                )
            locked = service.public_global_lock_state()
        except Exception:
            current_app.logger.warning("Kill-switch submission unavailable")
            return "Service temporarily unavailable", 503
        if new_attempts >= 5:
            try:
                service.notify_owner_bruteforce(ip)
            except Exception:
                current_app.logger.warning(
                    "Kill-switch brute-force notification delivery failed"
                )
        return render_template(
            "killswitch_confirm.html",
            locked=locked,
            error=True,
            attempts_left=attempts_left,
        )

    # Consume the one-time token before applying the global state change.
    try:
        if not service.public_mark_killswitch_token_used(token):
            return render_template("killswitch_invalid.html"), 410
        new_state = not service.public_global_lock_state()
        service.public_set_global_lock(new_state)
    except Exception:
        current_app.logger.warning("Kill-switch submission unavailable")
        return "Service temporarily unavailable", 503

    # The state change is already committed. Audit persistence is best-effort:
    # reporting a 503 here would invite a retry with a consumed one-time token.
    try:
        service.api_record_audit(
            "global", None, f"Owner (email + authenticator, IP {ip})",
            "Locked bot globally" if new_state else "Unlocked bot globally",
        )
    except Exception:
        current_app.logger.warning("Kill-switch state changed but audit recording failed")

    try:
        service.notify_owner_killswitch(new_state)
    except Exception:
        current_app.logger.warning("Kill-switch notification delivery failed")

    return render_template("killswitch_done.html", locked=new_state)


APPEAL_STATUS_COPY = {
    "submitted": (
        "Already submitted",
        "Your appeal has already been submitted and is awaiting review.",
    ),
    "accepted": (
        "Appeal accepted",
        "Your appeal was accepted — you should already be unbanned.",
    ),
    "denied": ("Appeal denied", "Your appeal was reviewed and denied."),
}


@routes.route("/appeal/<token>", methods=["GET"])
def appeal_form_page(token):
    # The read-only page uses an allowlisted form snapshot, not the full record.
    try:
        service = get_bot_service()
        appeal = service.public_appeal_form_snapshot(token)
        if not appeal:
            return render_template("appeal_invalid.html"), 404
        if appeal["status"] != "pending":
            title, message = APPEAL_STATUS_COPY.get(
                appeal["status"],
                ("Status", "This appeal has already been processed."),
            )
            return render_template(
                "appeal_status.html", title=title, message=message
            )
        return render_template(
            "appeal_form.html",
            guild_name=service.guild_name(appeal["guild_id"]),
            case_id=appeal["case_id"],
            ban_reason=appeal["ban_reason"] or "No reason provided",
        )
    except Exception:
        current_app.logger.warning("Public appeal form snapshot unavailable")
        return "Service temporarily unavailable", 503


@routes.route("/appeal/<token>", methods=["POST"])
def appeal_form_submit(token):
    try:
        service = get_bot_service()
        appeal = service.public_appeal_form_snapshot(token)
        if not appeal or appeal["status"] != "pending":
            return render_template("appeal_invalid.html"), 404

        appeal_text = request.form.get("appeal_text", "").strip()[:1000]
        guild_name = service.guild_name(appeal["guild_id"])
    except Exception:
        current_app.logger.warning("Public appeal submission unavailable")
        return "Service temporarily unavailable", 503

    if not appeal_text:
        return render_template(
            "appeal_form.html",
            guild_name=guild_name,
            case_id=appeal["case_id"],
            ban_reason=appeal["ban_reason"] or "No reason provided",
        )

    try:
        result = service.public_submit_appeal(
            token,
            appeal_text,
            datetime.datetime.now(datetime.timezone.utc),
        )
    except Exception:
        current_app.logger.warning("Public appeal submission unavailable")
        return "Service temporarily unavailable", 503
    if result is None:
        return render_template("appeal_invalid.html"), 404
    if not result["submitted"]:
        title, message = APPEAL_STATUS_COPY["submitted"]
        return render_template(
            "appeal_status.html", title=title, message=message
        )

    return render_template("appeal_done.html", case_id=result["case_id"])


@routes.route("/status")
def public_status_page():
    try:
        snapshot = get_bot_service().public_status_snapshot()
    except Exception:
        current_app.logger.warning("Public status snapshot unavailable")
        return Response("Service temporarily unavailable", status=503, mimetype="text/plain")
    if not snapshot["online"]:
        return render_template("status_page.html", online=False), 503
    return render_template(
        "status_page.html",
        online=True,
        guild_count=snapshot["guild_count"],
        latency_ms=snapshot["latency_ms"],
        uptime=snapshot["uptime"],
    )
