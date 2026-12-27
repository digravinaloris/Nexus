"""Tests de caractérisation : routes publiques et authentification du site web.

/ (statut JSON), /favicon.ico, /status, login / callback / logout (OAuth Discord,
`requests` mocké), kill-switch par e-mail + TOTP, formulaire public d'appel.
Écrits AVANT l'extraction vers web/public.py et web/auth.py : ils décrivent le
comportement existant et doivent passer à l'identique après.
"""
import datetime
import os
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
import requests as requests_module

from conftest import GUILD, FakeChannel

# Endpoint Flask -> (règle, méthodes) de TOUTES les routes non-REST. Les templates
# font url_for('dash_guild_page'...) : ces noms ne doivent jamais changer.
GOLDEN_ENDPOINTS = [
    ('appeal_form_page', '/appeal/<token>', ('GET',)),
    ('appeal_form_submit', '/appeal/<token>', ('POST',)),
    ('dash_appeal_accept', '/dashboard/<guild_id>/appeals/<int:case_id>/accept', ('POST',)),
    ('dash_appeal_deny', '/dashboard/<guild_id>/appeals/<int:case_id>/deny', ('POST',)),
    ('dash_appeals_page', '/dashboard/<guild_id>/appeals', ('GET',)),
    ('dash_automod', '/dashboard/<guild_id>/automod', ('POST',)),
    ('dash_callback', '/callback', ('GET',)),
    ('dash_cases_page', '/dashboard/<guild_id>/cases', ('GET',)),
    ('dash_export_audit_csv', '/dashboard/<guild_id>/audit/export.csv', ('GET',)),
    ('dash_export_audit_pdf', '/dashboard/<guild_id>/audit/export.pdf', ('GET',)),
    ('dash_features_page', '/dashboard/<guild_id>/features', ('GET', 'POST')),
    ('dash_guild_page', '/dashboard/<guild_id>', ('GET', 'POST')),
    ('dash_home', '/dashboard', ('GET',)),
    ('dash_login', '/login', ('GET',)),
    ('dash_login_discord', '/login/discord', ('GET',)),
    ('dash_logout', '/logout', ('POST',)),
    ('dash_permission_add', '/dashboard/<guild_id>/permissions/add', ('POST',)),
    ('dash_permission_remove', '/dashboard/<guild_id>/permissions/remove', ('POST',)),
    ('dash_permission_template', '/dashboard/<guild_id>/permissions/template', ('POST',)),
    ('dash_presence_ping', '/dashboard/<guild_id>/presence/ping', ('POST',)),
    ('dash_presence_who', '/dashboard/<guild_id>/presence/who', ('GET',)),
    ('dash_set_lang', '/dashboard/lang/<lang_code>', ('POST',)),
    ('dash_set_theme', '/dashboard/theme/<theme_name>', ('POST',)),
    ('dash_settings_page', '/dashboard/<guild_id>/settings', ('GET',)),
    ('dash_settings_save', '/dashboard/<guild_id>/settings/<section>', ('POST',)),
    ('dash_template_import', '/dashboard/<guild_id>/templates/import/<code>', ('GET', 'POST')),
    ('dash_template_marketplace', '/dashboard/<guild_id>/templates', ('GET',)),
    ('dash_toggle_lock', '/dashboard/<guild_id>/lock', ('POST',)),
    ('favicon', '/favicon.ico', ('GET',)),
    ('static_nexus_css', '/static/nexus.css', ('GET',)),
    ('github_release_webhook', '/webhooks/github/releases', ('POST',)),
    ('home', '/', ('GET',)),
    ('killswitch_confirm_page', '/admin/kill-switch/<token>', ('GET',)),
    ('killswitch_submit', '/admin/kill-switch/<token>', ('POST',)),
    ('public_status_page', '/status', ('GET',)),
    ('verify_page', '/verify/<token>', ('GET',)),
    ('verify_submit', '/verify/<token>', ('POST',)),
]


def test_web_endpoint_names_and_rules_are_stable(nexus):
    rows = sorted(
        (r.endpoint, r.rule, tuple(sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS"))))
        for r in nexus.api.url_map.iter_rules()
        if r.endpoint != "static"
    )
    assert rows == sorted(GOLDEN_ENDPOINTS)


# -------------------------------------------------------------------- home

def test_home_without_mongo_is_still_200(nexus, monkeypatch):
    from compat import core
    core.reset()
    monkeypatch.setattr(nexus, "mongo", None)
    resp = nexus.api.test_client().get("/")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "alive" and body["mongodb"] == "unreachable"
    assert body["discord_gateway"] == "disconnected" and body["guild_count"] == 0


def test_home_reports_components(env):
    body = env.client.get("/").get_json()
    assert body == {"status": "alive", "discord_gateway": "connected",
                    "mongodb": "connected", "guild_count": 1}
    env.ready = False
    body = env.client.get("/").get_json()
    assert body["discord_gateway"] == "disconnected" and body["guild_count"] == 0


@pytest.mark.parametrize("path", ["/", "/status"])
def test_public_health_and_status_handle_service_outages(env, monkeypatch, caplog, path):
    def fail():
        raise RuntimeError("private status transport details")

    monkeypatch.setattr("web.public.get_bot_service", fail)
    response = env.client.get(path)

    assert response.status_code == 503
    assert "private status transport details" not in response.get_data(as_text=True)
    assert "private status transport details" not in caplog.text
    assert "unavailable" in response.get_data(as_text=True).lower()
    if path == "/":
        assert response.is_json
        assert response.get_json() == {"status": "unavailable"}
    else:
        assert response.mimetype == "text/plain"


def test_favicon_is_served_from_repo_root(env):
    resp = env.client.get("/favicon.ico")
    assert resp.status_code == 200 and resp.mimetype == "image/png"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert len(resp.data) == os.path.getsize(os.path.join(root, "Nexus.png"))
    resp.close()


def test_shared_stylesheet_uses_versioned_public_cache_only(env):
    version = env.nexus.api.config["STATIC_ASSET_VERSION"]
    response = env.client.get(f"/static/nexus.css?v={version}")
    assert response.status_code == 200
    assert response.mimetype == "text/css"
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert b":root" in response.data
    assert response.headers["X-Content-Type-Options"] == "nosniff"

    unversioned = env.client.get("/static/nexus.css")
    assert unversioned.status_code == 200
    assert unversioned.headers["Cache-Control"] == "public, max-age=3600"


# ------------------------------------------------------------------ status

def test_status_page_offline_and_online(env, monkeypatch):
    env.ready = False
    resp = env.client.get("/status")
    assert resp.status_code == 503 and "Bot is offline" in resp.get_data(as_text=True)
    env.ready = True
    monkeypatch.setattr(env.nexus.bot, "start_time", __import__("time").time() - 3700, raising=False)
    resp = env.client.get("/status")
    text = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "All systems operational" in text
    assert "1h" in text  # uptime formaté (3700 s)


# ------------------------------------------------------------------- login

def test_login_redirects_to_discord_with_state(env):
    resp = env.client.get("/login/discord")
    assert resp.status_code == 302
    loc = urlparse(resp.headers["Location"])
    assert loc.netloc == "discord.com" and loc.path == "/api/oauth2/authorize"
    q = parse_qs(loc.query)
    assert q["scope"] == ["identify guilds"] and q["response_type"] == ["code"]
    with env.client.session_transaction() as sess:
        assert sess["oauth_state"] == q["state"][0] and len(q["state"][0]) >= 32


def _fake_requests(monkeypatch, token_status=200, guilds=None, user=None):
    calls = []

    class Resp:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload

        def json(self):
            return self._payload

    def post(url, **kw):
        calls.append(("POST", url))
        return Resp(token_status, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600})

    def get(url, **kw):
        calls.append(("GET", url))
        if url.endswith("/users/@me/guilds"):
            return Resp(200, guilds if guilds is not None else [])
        return Resp(200, user or {"id": "12345678901234567", "username": "bob"})

    monkeypatch.setattr(requests_module, "post", post)
    monkeypatch.setattr(requests_module, "get", get)
    return calls


def test_callback_rejects_bad_state_and_missing_code(env, monkeypatch):
    _fake_requests(monkeypatch)
    resp = env.client.get("/callback?state=x&code=c")
    assert resp.status_code == 403 and resp.get_json() == {"error": "Invalid state"}
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "good"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = datetime.datetime.now(datetime.timezone.utc).timestamp()
    resp = env.client.get("/callback?state=good")
    assert resp.status_code == 400 and resp.get_json() == {"error": "Missing code"}


def test_callback_token_exchange_failure(env, monkeypatch):
    _fake_requests(monkeypatch, token_status=400)
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "s"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = datetime.datetime.now(datetime.timezone.utc).timestamp()
    resp = env.client.get("/callback?state=s&code=c")
    assert resp.status_code == 400 and resp.get_json() == {"error": "Token exchange failed"}


def test_callback_success_stores_session_and_redirects(env, monkeypatch):
    calls = _fake_requests(monkeypatch, user={"id": "12345678901234567", "username": "bob"})
    with env.client.session_transaction() as sess:
        sess["oauth_state"] = "s"
        sess["oauth_code_verifier"] = "A" * 43
        sess["oauth_state_created_at"] = datetime.datetime.now(datetime.timezone.utc).timestamp()
    resp = env.client.get("/callback?state=s&code=c")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert sess["access_token"] == "AT"
        assert "refresh_token" not in sess
        assert sess["dash_user"] == {"id": "12345678901234567", "username": "bob"}
        assert "oauth_state" not in sess  # état consommé (usage unique)
    assert [c[0] for c in calls] == ["POST", "GET"]


def test_logout_clears_session(env):
    csrf_token = "test-csrf-token-" + "x" * 32
    with env.client.session_transaction() as sess:
        sess["access_token"] = "AT"
        sess["csrf_token"] = csrf_token
    resp = env.client.post("/logout", data={"csrf_token": csrf_token})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess


# --------------------------------------- garde-fous du dashboard (auth.py)

def test_dashboard_guards(env, monkeypatch):
    guild = f"{GUILD}"
    page = f"/dashboard/{guild}/cases"
    # pas connecté -> redirigé vers /login
    resp = env.client.get(page)
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        sess["access_token"] = "AT"
        sess["token_expires_at"] = 4102444800
        sess["dash_user"] = {"id": "42", "username": "bob"}
    # identifiant de serveur invalide -> 400
    assert env.client.get("/dashboard/12/cases").status_code == 400
    # connecté mais pas admin de ce serveur -> 403
    _fake_requests(monkeypatch, guilds=[{"id": "999999999999999999", "permissions": "8"}])
    resp = env.client.get(f"/dashboard/{'1' * 18}/cases")
    assert resp.status_code == 403 and resp.get_json() == {"error": "Forbidden"}


def test_dashboard_guard_admin_but_bot_absent_or_not_ready(env, monkeypatch):
    gid = str(GUILD).ljust(18, "0")  # snowflake plausible : 18 chiffres
    env.guilds.clear()
    env.guilds[int(gid)] = env.guild
    _fake_requests(monkeypatch, guilds=[{"id": gid, "permissions": "8"}])
    with env.client.session_transaction() as sess:
        sess["access_token"] = "AT"
        sess["token_expires_at"] = 4102444800
    env.ready = False
    resp = env.client.get(f"/dashboard/{gid}/cases")
    assert resp.status_code == 403 and resp.get_json() == {"error": "Bot not present on this server"}
    env.ready = True
    env.guilds.clear()
    resp = env.client.get(f"/dashboard/{gid}/cases")
    assert resp.status_code == 403
    # non-admin (permission 0x8 absente) -> 403 Forbidden
    _fake_requests(monkeypatch, guilds=[{"id": gid, "permissions": "4"}])
    with env.client.session_transaction() as sess:
        sess.pop("admin_guilds_cache", None)
        sess.pop("admin_guilds_cache_at", None)
    assert env.client.get(f"/dashboard/{gid}/cases").get_json() == {"error": "Forbidden"}


def test_dashboard_guard_discord_401_forces_new_login(env, monkeypatch):
    class R:
        status_code = 401

    monkeypatch.setattr(requests_module, "get", lambda *a, **k: R())
    with env.client.session_transaction() as sess:
        sess["access_token"] = "AT"
        sess["token_expires_at"] = 4102444800
    resp = env.client.get(f"/dashboard/{'1' * 18}/cases")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    with env.client.session_transaction() as sess:
        assert "access_token" not in sess  # session purgée


def test_dashboard_page_renders_for_admin(env, monkeypatch):
    gid = "1" * 18
    env.guilds.clear()
    env.guilds[int(gid)] = env.guild
    _fake_requests(monkeypatch, guilds=[{"id": gid, "permissions": "8"}])
    with env.client.session_transaction() as sess:
        sess["access_token"] = "AT"
        sess["token_expires_at"] = 4102444800
        sess["dash_user"] = {"id": "42", "username": "bob"}
    from compat.sanctions_store import log_sanction
    log_sanction(int(gid), 10, "ban", "spam-reason-xyz", "mobile_app")
    resp = env.client.get(f"/dashboard/{gid}/cases")
    assert resp.status_code == 200
    assert "spam-reason-xyz" in resp.get_data(as_text=True)


# -------------------------------------------------------------- kill-switch

def _csrf_data(env, **fields):
    token = "test-csrf-token-" + "x" * 32
    with env.client.session_transaction() as sess:
        sess["csrf_token"] = token
    return {"csrf_token": token, **fields}


def _token(env, token="tok", used=False, attempts=0, expires_in=600):
    env.col.killswitch_tokens.insert_one({
        "token": token, "used": used, "attempts": attempts,
        "expires_at": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=expires_in)})


def test_killswitch_invalid_expired_used_or_locked_out_tokens_are_410(env):
    assert env.client.get("/admin/kill-switch/nope").status_code == 410
    _token(env, "expired", expires_in=-5)
    _token(env, "used", used=True)
    _token(env, "five", attempts=5)
    for t in ("expired", "used", "five"):
        assert env.client.get(f"/admin/kill-switch/{t}").status_code == 410
        assert env.client.post(f"/admin/kill-switch/{t}", data=_csrf_data(env, code="1")).status_code == 410
    actions = [d["action"] for d in env.col.audit.find({"guild_id": "global"})]
    assert actions.count("Viewed an invalid/expired kill-switch link") == 4


def test_public_sensitive_forms_reject_missing_csrf_token(env):
    _token(env)
    _appeal(env)

    response = env.client.post("/admin/kill-switch/tok", data={"code": "123456"})
    assert response.status_code == 400
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["attempts"] == 0

    response = env.client.post("/appeal/ap", data={"appeal_text": "Please review."})
    assert response.status_code == 400
    assert env.col.ban_appeals.find_one({"token": "ap"})["status"] == "pending"

    kill_page = env.client.get("/admin/kill-switch/tok")
    appeal_page = env.client.get("/appeal/ap")
    assert 'name="csrf_token"' in kill_page.get_data(as_text=True)
    assert 'name="csrf_token"' in appeal_page.get_data(as_text=True)


@pytest.mark.parametrize("method", ["get", "post"])
def test_killswitch_service_outage_returns_generic_503(env, monkeypatch, caplog, method):
    def fail():
        raise RuntimeError("private kill-switch service details")

    monkeypatch.setattr("web.public.get_bot_service", fail)
    if method == "get":
        response = env.client.get("/admin/kill-switch/private-token")
    else:
        response = env.client.post(
            "/admin/kill-switch/private-token",
            data=_csrf_data(env, code="123456"),
        )

    assert response.status_code == 503
    assert "private kill-switch service details" not in response.get_data(as_text=True)
    assert "private kill-switch service details" not in caplog.text
    assert "Kill-switch" in caplog.text


def test_killswitch_confirm_page_has_no_side_effect(env):
    _token(env)
    resp = env.client.get(
        "/admin/kill-switch/tok",
        headers={"X-Forwarded-For": "1.2.3.4, 9.9.9.9"},
        environ_base={"REMOTE_ADDR": "203.0.113.9"},
    )
    assert resp.status_code == 200 and "Lock the bot down?" in resp.get_data(as_text=True)
    from compat.config_store import get_global_lock
    assert get_global_lock() is False
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["used"] is False
    doc = env.col.audit.find_one({"guild_id": "global"})
    # A forged forwarding header must never replace the actual peer address.
    assert doc["actor_name"] == "Unknown (IP 203.0.113.9)"


def test_killswitch_wrong_code_counts_attempts_then_dies(env, monkeypatch):
    monkeypatch.setenv("TOTP_SECRET", pyotp.random_base32())
    _token(env)
    for i in range(4):
        resp = env.client.post("/admin/kill-switch/tok", data=_csrf_data(env, code="000000"))
        assert resp.status_code == 200
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["attempts"] == 4
    assert env.owner.sent == []
    env.client.post("/admin/kill-switch/tok", data=_csrf_data(env, code="000000"))  # 5e essai
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["attempts"] == 5
    assert len(env.owner.sent) == 1 and "Possible intrusion attempt" in env.owner.sent[0]
    assert env.client.get("/admin/kill-switch/tok").status_code == 410  # lien mort
    from compat.config_store import get_global_lock
    assert get_global_lock() is False


def test_killswitch_no_totp_secret_never_validates(env, monkeypatch):
    monkeypatch.delenv("TOTP_SECRET", raising=False)
    monkeypatch.setitem(env.nexus.api.config, "TOTP_SECRET", "")
    _token(env)
    env.client.post("/admin/kill-switch/tok", data=_csrf_data(env, code="123456"))
    from compat.config_store import get_global_lock
    assert get_global_lock() is False
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["attempts"] == 1


def test_killswitch_audit_failure_does_not_report_failed_state_change(env, monkeypatch, caplog):
    from web import public

    real_service = public.get_bot_service()

    class AuditUnavailableService:
        def api_record_audit(self, *_args, **_kwargs):
            raise RuntimeError("private audit transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(public, "get_bot_service", lambda: AuditUnavailableService())
    secret = pyotp.random_base32()
    monkeypatch.setitem(env.nexus.api.config, "TOTP_SECRET", secret)
    _token(env)
    code = pyotp.TOTP(secret).now()

    response = env.client.post(
        "/admin/kill-switch/tok",
        data=_csrf_data(env, code=code),
    )

    from compat.config_store import get_global_lock
    assert response.status_code == 200
    assert "Bot locked down" in response.get_data(as_text=True)
    assert get_global_lock() is True
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["used"] is True
    assert "Kill-switch state changed but audit recording failed" in caplog.text
    assert "private audit transport details" not in caplog.text


def test_killswitch_correct_code_toggles_global_lock_once(env, monkeypatch):
    secret = pyotp.random_base32()
    monkeypatch.setitem(env.nexus.api.config, "TOTP_SECRET", secret)
    _token(env)
    code = pyotp.TOTP(secret).now()
    resp = env.client.post("/admin/kill-switch/tok", data=_csrf_data(env, code=code))
    assert resp.status_code == 200 and "Bot locked down" in resp.get_data(as_text=True)
    from compat.config_store import get_global_lock
    assert get_global_lock() is True
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["used"] is True
    assert "locked down" in env.owner.sent[0]
    actions = [d["action"] for d in env.col.audit.find({"guild_id": "global"})]
    assert "Locked bot globally" in actions
    # Usage unique : le même lien ne sert plus
    assert env.client.post("/admin/kill-switch/tok", data=_csrf_data(env, code=code)).status_code == 410
    # Un 2e lien déverrouille
    _token(env, "tok2")
    env.client.post("/admin/kill-switch/tok2", data=_csrf_data(env, code=pyotp.TOTP(secret).now()))
    assert get_global_lock() is False and "unlocked" in env.owner.sent[1]


def test_killswitch_lock_failure_keeps_consumed_token_and_prevents_retry(
    env, monkeypatch, caplog
):
    """A failed lock write must not make the consumed one-time link replayable."""
    from web import public

    real_service = public.get_bot_service()
    lock_calls = []

    class LockUnavailableService:
        def public_toggle_global_lock(self):
            lock_calls.append("toggle")
            raise RuntimeError("private lock transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    secret = pyotp.random_base32()
    monkeypatch.setitem(env.nexus.api.config, "TOTP_SECRET", secret)
    monkeypatch.setattr(public, "get_bot_service", lambda: LockUnavailableService())
    _token(env)
    code = pyotp.TOTP(secret).now()

    response = env.client.post(
        "/admin/kill-switch/tok",
        data=_csrf_data(env, code=code),
    )

    from compat.config_store import get_global_lock
    assert response.status_code == 503
    assert "private lock transport details" not in response.get_data(as_text=True)
    assert "private lock transport details" not in caplog.text
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["used"] is True
    assert get_global_lock() is False
    assert lock_calls == ["toggle"]
    assert env.owner.sent == []
    actions = [doc["action"] for doc in env.col.audit.find({"guild_id": "global"})]
    assert "Locked bot globally" not in actions

    replay = env.client.post(
        "/admin/kill-switch/tok",
        data=_csrf_data(env, code=code),
    )
    assert replay.status_code == 410
    assert lock_calls == ["toggle"]


# ------------------------------------------------------------------ appeals

def _appeal(env, status="pending", token="ap", sanction="ban"):
    from compat.sanctions_store import create_sanction_appeal
    create_sanction_appeal(GUILD, 7, sanction, 42, "Bob", "reason-abc", token)
    if status != "pending":
        env.col.ban_appeals.update_one({"token": token}, {"$set": {"status": status}})


def test_appeal_form_states(env):
    assert env.client.get("/appeal/unknown").status_code == 404
    _appeal(env)
    resp = env.client.get("/appeal/ap")
    text = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "reason-abc" in text and "Test Guild" in text
    for status, title in (("submitted", "Already submitted"), ("accepted", "Appeal accepted"),
                          ("denied", "Appeal denied")):
        env.col.ban_appeals.update_one({"token": "ap"}, {"$set": {"status": status}})
        resp = env.client.get("/appeal/ap")
        assert resp.status_code == 200 and title in resp.get_data(as_text=True)



def test_appeal_get_uses_public_snapshot_only(env, monkeypatch):
    from types import SimpleNamespace

    calls = []
    snapshot = {
        "guild_id": str(GUILD),
        "case_id": 7,
        "status": "pending",
        "ban_reason": "reason-abc",
    }

    def public_snapshot(token):
        calls.append(token)
        return snapshot

    service = SimpleNamespace(
        public_appeal_form_snapshot=public_snapshot,
        guild_name=lambda guild_id: "Test Guild",
        api_get_appeal=lambda _token: pytest.fail("GET must not fetch the full appeal record"),
    )
    monkeypatch.setattr("web.public.get_bot_service", lambda: service)

    response = env.client.get("/appeal/public-token")

    assert response.status_code == 200
    assert "reason-abc" in response.get_data(as_text=True)
    assert "Test Guild" in response.get_data(as_text=True)
    assert calls == ["public-token"]


def test_appeal_get_public_snapshot_handles_missing_and_processed(env, monkeypatch):
    from types import SimpleNamespace

    state = {"value": None}
    service = SimpleNamespace(
        public_appeal_form_snapshot=lambda _token: state["value"],
        guild_name=lambda _guild_id: "Test Guild",
    )
    monkeypatch.setattr("web.public.get_bot_service", lambda: service)

    assert env.client.get("/appeal/missing").status_code == 404

    state["value"] = {
        "guild_id": str(GUILD),
        "case_id": 7,
        "status": "denied",
        "ban_reason": "reason-abc",
    }
    response = env.client.get("/appeal/processed")
    assert response.status_code == 200
    assert "Appeal denied" in response.get_data(as_text=True)


def test_appeal_get_public_snapshot_failure_is_generic_503(env, monkeypatch, caplog):
    from types import SimpleNamespace

    def unavailable(_token):
        raise RuntimeError("internal transport details must not leak")

    service = SimpleNamespace(public_appeal_form_snapshot=unavailable)
    monkeypatch.setattr("web.public.get_bot_service", lambda: service)

    response = env.client.get("/appeal/unavailable")
    assert response.status_code == 503
    assert "internal transport details" not in response.get_data(as_text=True)
    assert "internal transport details" not in caplog.text
    assert "Public appeal form snapshot unavailable" in caplog.text


def test_appeal_submit_failure_logs_no_transport_details(env, monkeypatch, caplog):
    from types import SimpleNamespace

    service = SimpleNamespace(
        public_appeal_form_snapshot=lambda _token: {
            "status": "pending",
            "guild_id": str(GUILD),
            "case_id": 12,
            "ban_reason": "test",
        },
        guild_name=lambda _guild_id: "Test Guild",
        public_submit_appeal=lambda *_args: (_ for _ in ()).throw(
            RuntimeError("private transport response must not be logged")
        ),
    )
    monkeypatch.setattr("web.public.get_bot_service", lambda: service)

    response = env.client.post(
        "/appeal/private-token",
        data=_csrf_data(env, appeal_text="Please review this case."),
    )

    assert response.status_code == 503
    assert "private transport response" not in response.get_data(as_text=True)
    assert "private transport response" not in caplog.text
    assert "Public appeal submission unavailable" in caplog.text


@pytest.mark.parametrize("failure_point", ["snapshot", "guild_name"])
def test_appeal_submit_preparation_failure_returns_generic_503(env, monkeypatch, caplog, failure_point):
    from types import SimpleNamespace

    def fail(*_args):
        raise RuntimeError("private appeal preparation details")

    service = SimpleNamespace(
        public_appeal_form_snapshot=(
            fail if failure_point == "snapshot" else lambda _token: {
                "status": "pending",
                "guild_id": str(GUILD),
                "case_id": 12,
                "ban_reason": "test",
            }
        ),
        guild_name=fail,
    )
    monkeypatch.setattr("web.public.get_bot_service", lambda: service)

    response = env.client.post(
        "/appeal/private-token",
        data=_csrf_data(env, appeal_text="Please review this case."),
    )

    assert response.status_code == 503
    assert "private appeal preparation details" not in response.get_data(as_text=True)
    assert "private appeal preparation details" not in caplog.text
    assert "Public appeal submission unavailable" in caplog.text


def test_appeal_submit_validates_saves_and_posts_for_review(env):
    from compat.config_store import update_config
    channel = FakeChannel(55, "appeals")
    env.guild.text_channels = [channel]
    update_config(GUILD, "appeal_channel_id", "55")
    assert env.client.post("/appeal/unknown", data=_csrf_data(env, appeal_text="x")).status_code == 404
    _appeal(env)
    # Texte vide : on réaffiche le formulaire, rien n'est enregistré
    resp = env.client.post("/appeal/ap", data=_csrf_data(env, appeal_text="   "))
    assert resp.status_code == 200 and "reason-abc" in resp.get_data(as_text=True)
    assert env.col.ban_appeals.find_one({"token": "ap"})["status"] == "pending"
    # Texte valide (tronqué à 1000 caractères)
    resp = env.client.post("/appeal/ap", data=_csrf_data(env, appeal_text="s" * 1500))
    assert resp.status_code == 200
    doc = env.col.ban_appeals.find_one({"token": "ap"})
    assert doc["status"] == "submitted" and len(doc["appeal_text"]) == 1000
    assert doc["submitted_at"] is not None
    _, embed = channel.sent[0]
    assert "Appeal" in embed.title and "Case #7" in embed.title and "🔨" in embed.title
    # Déjà soumis -> plus de nouvelle soumission
    assert env.client.post("/appeal/ap", data=_csrf_data(env, appeal_text="again")).status_code == 404
    assert len(channel.sent) == 1


def test_appeal_submit_works_without_review_channel(env):
    _appeal(env, sanction="warn", token="w")
    resp = env.client.post("/appeal/w", data=_csrf_data(env, appeal_text="please"))
    assert resp.status_code == 200
    assert env.col.ban_appeals.find_one({"token": "w"})["status"] == "submitted"


def test_public_responses_include_baseline_security_headers(env):
    response = env.client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"



def test_status_page_renders_transport_neutral_snapshot(env, monkeypatch):
    from web import public

    class FakeBotService:
        def public_status_snapshot(self):
            return {"online": True, "guild_count": 8, "latency_ms": 42, "uptime": "2h 4m"}

    monkeypatch.setattr(public, "get_bot_service", lambda: FakeBotService())
    response = env.client.get("/status")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "All systems operational" in body
    assert "42" in body and "2h 4m" in body


def test_tokenized_public_pages_are_never_cached(env):
    # These URLs carry bearer-like tokens and can render private appeal or
    # verification data. Even error responses must not be stored by browsers
    # or intermediary caches.
    for path, expected_status in (
        ("/appeal/unknown", 404),
        ("/admin/kill-switch/unknown", 410),
    ):
        response = env.client.get(path)
        assert response.status_code == expected_status
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Pragma"] == "no-cache"
        assert response.headers["Expires"] == "0"
    verify_response = env.client.get("/verify/unknown")
    assert verify_response.status_code in (410, 503)
    assert verify_response.headers["Cache-Control"] == "no-store"
    assert verify_response.headers["Pragma"] == "no-cache"
    assert verify_response.headers["Expires"] == "0"


def test_hsts_is_only_emitted_for_https_public_origins(env):
    env.nexus.api.config["PUBLIC_BASE_URL"] = "https://nexus.example"
    secure_response = env.client.get("/")
    assert secure_response.headers["Strict-Transport-Security"] == "max-age=31536000"

    env.nexus.api.config["PUBLIC_BASE_URL"] = "http://localhost"
    insecure_response = env.client.get("/")
    assert "Strict-Transport-Security" not in insecure_response.headers

def test_killswitch_failed_attempt_audit_failure_keeps_consumed_attempt_visible(
    env, monkeypatch, caplog
):
    from web import public

    real_service = public.get_bot_service()

    class AuditUnavailableService:
        def api_record_audit(self, *_args, **_kwargs):
            raise RuntimeError("private audit transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(public, "get_bot_service", lambda: AuditUnavailableService())
    secret = pyotp.random_base32()
    monkeypatch.setitem(env.nexus.api.config, "TOTP_SECRET", secret)
    monkeypatch.setattr(pyotp.TOTP, "verify", lambda *_args, **_kwargs: False)
    _token(env)

    response = env.client.post(
        "/admin/kill-switch/tok",
        data=_csrf_data(env, code="000000"),
    )

    assert response.status_code == 200
    assert "Incorrect code" in response.get_data(as_text=True)
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["attempts"] == 1
    assert env.col.killswitch_tokens.find_one({"token": "tok"})["used"] is False
    assert "Kill-switch failed-attempt audit recording failed" in caplog.text
    assert "private audit transport details" not in caplog.text

def test_killswitch_confirmation_pages_survive_audit_outages(env, monkeypatch, caplog):
    from web import public

    real_service = public.get_bot_service()

    class AuditUnavailableService:
        def api_record_audit(self, *_args, **_kwargs):
            raise RuntimeError("private audit transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(public, "get_bot_service", lambda: AuditUnavailableService())

    _token(env, "valid")
    valid_response = env.client.get("/admin/kill-switch/valid")
    invalid_response = env.client.get("/admin/kill-switch/missing")

    assert valid_response.status_code == 200
    assert "Lock the bot down?" in valid_response.get_data(as_text=True)
    assert invalid_response.status_code == 410
    assert "private audit transport details" not in valid_response.get_data(as_text=True)
    assert "private audit transport details" not in invalid_response.get_data(as_text=True)
    assert "private audit transport details" not in caplog.text
    assert "Kill-switch confirmation audit recording failed" in caplog.text
    assert "Kill-switch invalid-link audit recording failed" in caplog.text
