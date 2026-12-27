"""Tests de caractérisation : pages /dashboard/* (HTML) du site web.

Écrits AVANT l'extraction vers web/dashboard.py : ils décrivent le comportement
existant (statuts, redirections, effets en base, entrées d'audit, messages flash)
et doivent passer à l'identique après. Session de dashboard factice (cookie Flask),
`requests` mocké pour la liste des serveurs Discord, mongomock, faux Discord.
"""
import datetime
import time
import types

import pytest
import requests as requests_module

from conftest import FakeChannel, FakeGuild, FakeRole

GID = "123456789012345678"  # snowflake plausible (le dashboard exige 17-19 chiffres)
OWNER_ID = "42"


class PermRole(FakeRole):
    def __init__(self, rid, name, admin=False, default=False):
        super().__init__(rid, name, default=default)
        self.permissions = types.SimpleNamespace(
            administrator=admin, manage_guild=False, ban_members=False,
            kick_members=False, manage_roles=False)


class DashGuild(FakeGuild):
    def __init__(self):
        super().__init__(int(GID), "Test Guild")
        self.owner_id = int(OWNER_ID)
        self.roles = [PermRole(int(GID), "@everyone", default=True), PermRole(9, "Mods"),
                      PermRole(10, "Admins", admin=True), PermRole(11, "Verified")]
        self.text_channels = [FakeChannel(55, "general"), FakeChannel(56, "logs")]
        self.voice_channels = [FakeChannel(66, "voice")]
        self.unbanned = []

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)

    async def unban(self, obj, reason=None):
        self.unbanned.append(obj.id)


@pytest.fixture
def dash(env, monkeypatch):
    env.guild = DashGuild()
    env.guilds.clear()
    env.guilds[int(GID)] = env.guild
    env.dm = []

    class User:
        async def send(self, text):
            env.dm.append(text)

    async def fetch_user(uid):
        return User()

    monkeypatch.setattr(env.nexus.bot, "fetch_user", fetch_user)
    monkeypatch.setattr(env.nexus.bot, "start_time", time.time(), raising=False)

    def fake_get(url, **kw):
        class R:
            status_code = 200

            def json(self_inner):
                return env.discord_guilds
        return R()

    env.discord_guilds = [{"id": GID, "name": "Managed Server", "permissions": "8"}]
    monkeypatch.setattr(requests_module, "get", fake_get)

    def login(user_id=OWNER_ID, name="bob"):
        with env.client.session_transaction() as sess:
            sess.clear()
            sess["access_token"] = "AT"
            sess["token_expires_at"] = 4102444800
            sess["dash_user"] = {"id": user_id, "username": name}
            sess["csrf_token"] = "csrf-test-token-012345678901234567890123456789"

    env.login = login
    env.url = lambda path="": f"/dashboard/{GID}{path}"
    env.cfg = lambda: __import__("config_store").get_config(GID)
    env.audit = lambda: [d["action"] for d in env.col.audit.find({"guild_id": GID})]
    # Existing tests simulate valid browser form submissions.
    original_post = env.client.post
    def post_with_csrf(*args, **kwargs):
        data = kwargs.get("data")
        if data is None:
            data = {}
        if isinstance(data, dict) and "csrf_token" not in data:
            data = dict(data)
            with env.client.session_transaction() as sess:
                data["csrf_token"] = sess.get("csrf_token", "")
            kwargs["data"] = data
        return original_post(*args, **kwargs)
    env.client.post = post_with_csrf
    env.raw_post = original_post
    login()
    return env


def flashes(client):
    with client.session_transaction() as sess:
        return list(sess.get("_flashes", []))


# ------------------------------------------------------------ langue / thème

def test_lang_and_theme_switch(env):
    c = env.client
    with c.session_transaction() as sess:
        sess["csrf_token"] = "csrf-test-token-012345678901234567890123456789"
    resp = c.post("/dashboard/lang/fr?next=/status", data={"csrf_token": "csrf-test-token-012345678901234567890123456789"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/status")
    with c.session_transaction() as sess:
        assert sess["lang"] == "fr"
    c.post("/dashboard/lang/zz", data={"csrf_token": "csrf-test-token-012345678901234567890123456789"})  # langue inconnue : ignorée
    with c.session_transaction() as sess:
        assert sess["lang"] == "fr"
    resp = c.post("/dashboard/theme/light", data={"csrf_token": "csrf-test-token-012345678901234567890123456789"})
    assert resp.headers["Location"].endswith("/dashboard")  # sans ?next -> dashboard
    c.post("/dashboard/theme/pink", data={"csrf_token": "csrf-test-token-012345678901234567890123456789"})
    with c.session_transaction() as sess:
        assert sess["theme"] == "light"


def test_dashboard_mutations_reject_weak_session_csrf_token(dash):
    with dash.client.session_transaction() as sess:
        sess["csrf_token"] = "short-token"
    response = dash.raw_post(dash.url("/features"), data={
        "feat__antinuke": "on", "csrf_token": "short-token"
    })
    assert response.status_code == 400


def test_dashboard_mutations_reject_missing_or_invalid_csrf_tokens(dash):
    before = dash.cfg().copy()
    missing = dash.raw_post(dash.url("/features"), data={"feat__antinuke": "on"})
    invalid = dash.raw_post(dash.url("/features"), data={
        "feat__antinuke": "on", "csrf_token": "attacker-controlled-token"
    })
    assert missing.status_code == 400
    assert invalid.status_code == 400
    assert dash.cfg() == before


@pytest.mark.parametrize("failing_operation", [
    "dashboard_set_feature_toggles",
])
def test_feature_toggle_post_returns_generic_503_when_service_fails(
    dash, monkeypatch, failing_operation
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenFeatureService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private feature transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenFeatureService())
    response = dash.client.post(dash.url("/features"), data={"feat__antinuke": "on"})

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private feature transport details" not in response.data


# ------------------------------------------------------------- liste serveurs

def test_dashboard_home_lists_only_manageable_guilds(dash):
    dash.discord_guilds.append({"id": "999999999999999999", "name": "Not Mine", "permissions": "8"})
    dash.discord_guilds.append({"id": "888888888888888888", "name": "No Admin", "permissions": "4"})
    text = dash.client.get("/dashboard").get_data(as_text=True)
    assert "Managed Server" in text
    assert "Not Mine" not in text and "No Admin" not in text  # bot absent / pas admin


def test_dashboard_home_requires_login(env):
    resp = env.client.get("/dashboard")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")


def test_guild_page_uses_overview_snapshot_dtos(dash, monkeypatch):
    import web.dashboard as dashboard_module

    real_service = dashboard_module.get_bot_service()
    class OverviewService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def dashboard_overview_snapshot(self, guild_id, ticket_category_id=None):
            assert guild_id == GID and ticket_category_id is None
            return {
                "id": GID, "name": "DTO Guild", "owner_id": OWNER_ID,
                "text_channels": [{"id": "56", "name": "logs"}],
                "roles": [{
                    "id": "9", "name": "Admins",
                    "permissions": {"administrator": True},
                    "safe_for_autorole": False,
                }],
                "role_names": {GID: "@everyone", "9": "Admins"},
                "open_tickets": [{"id": "77", "name": "ticket-bob"}],
            }

        def is_guild_owner(self, *_args):
            raise AssertionError("dashboard owner checks must not forward session identity to BotService")

        def api_health_snapshot(self, guild_id):
            return {"locked": False}

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: OverviewService())
    response = dash.client.get(dash.url())
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "DTO Guild" in body and "ticket-bob" in body
    assert "Admins" in body


def test_guild_page_post_validates_roles_and_channels_from_snapshot(dash, monkeypatch):
    import web.dashboard as dashboard_module

    real_service = dashboard_module.get_bot_service()
    class OverviewService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def dashboard_overview_snapshot(self, guild_id, ticket_category_id=None):
            return {
                "id": GID, "name": "DTO Guild", "owner_id": OWNER_ID,
                "text_channels": [{"id": "56", "name": "logs"}],
                "roles": [{
                    "id": "9", "name": "Admins",
                    "permissions": {"administrator": True},
                    "safe_for_autorole": False,
                }],
                "role_names": {GID: "@everyone", "9": "Admins"},
                "open_tickets": [],
            }

        def is_guild_owner(self, *_args):
            raise AssertionError("dashboard owner checks must not forward session identity to BotService")

        def api_health_snapshot(self, guild_id):
            return {"locked": False}

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: OverviewService())
    response = dash.client.post(dash.url(), data={
        "logs_channel": "56", "autorole": "9", "log_dashboard_actions": "on",
    })
    assert response.status_code == 302
    assert dash.cfg()["logs_channel"] == "logs" and dash.cfg()["autorole"] is None
    messages = [message for _, message in flashes(dash.client)]
    assert any("Admins" in message and "unsafe" in message for message in messages)

    dash.client.post(dash.url(), data={"logs_channel": "999", "autorole": "999"})
    assert dash.cfg()["logs_channel"] == "logs" and dash.cfg()["autorole"] is None


# ------------------------------------------------------------------ présence

def test_presence_ping_and_who_with_ttl(dash, monkeypatch):
    assert dash.client.get(dash.url("/presence/who")).get_json() == {"viewers": []}
    assert dash.client.post(dash.url("/presence/ping")).get_json() == {"ok": True}
    assert dash.client.get(dash.url("/presence/who")).get_json() == {"viewers": ["bob"]}
    real = time.time
    monkeypatch.setattr("web.in_process_bot_service.time.time", lambda: real() + 30)  # > 25 s de TTL
    assert dash.client.get(dash.url("/presence/who")).get_json() == {"viewers": []}


@pytest.mark.parametrize(("method", "path", "service_method"), [
    ("post", "/presence/ping", "dashboard_presence_ping"),
    ("get", "/presence/who", "dashboard_presence_viewers"),
])
def test_presence_endpoints_return_generic_503_when_service_is_unavailable(
    dash, monkeypatch, method, path, service_method
):
    from web import dashboard

    class BrokenPresenceService:
        def __getattr__(self, name):
            if name == service_method:
                def fail(*args, **kwargs):
                    raise RuntimeError("private presence transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenPresenceService())
    response = getattr(dash.client, method)(dash.url(path))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private presence transport details" not in response.data


# ------------------------------------------------------------ page principale

def test_guild_page_renders_and_audit_is_owner_only(dash):
    from audit import record_audit
    record_audit(GID, "1", "Admin", "ZetaAction", "d")
    resp = dash.client.get(dash.url())
    text = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "Test Guild" in text and "ZetaAction" in text
    dash.login(user_id="777", name="notowner")  # admin mais pas propriétaire
    text = dash.client.get(dash.url()).get_data(as_text=True)
    assert "Test Guild" in text and "ZetaAction" not in text


def test_guild_page_applies_server_language_when_session_has_none(dash):
    from config_store import update_config
    update_config(GID, "language", "fr")
    dash.client.get(dash.url())
    with dash.client.session_transaction() as sess:
        assert sess["lang"] == "fr"


def test_guild_page_post_updates_general_config(dash):
    resp = dash.client.post(dash.url(), data={
        "logs_channel": "56", "autorole": "9", "log_dashboard_actions": "on"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/dashboard/{GID}")
    cfg = dash.cfg()
    assert cfg["logs_channel"] == "logs" and cfg["autorole"] == 9
    assert cfg["log_dashboard_actions"] is True
    assert "Updated general config" in dash.audit()
    entry = dash.col.audit.find_one({"action": "Updated general config"})
    assert "logs channel → #logs" in entry["details"] and "autorole → @Mods" in entry["details"]
    # valeur invalide (id inconnu) : rien ne change, autorole "none" efface
    dash.client.post(dash.url(), data={"logs_channel": "99999", "autorole": "none"})
    cfg = dash.cfg()
    assert cfg["logs_channel"] == "logs" and cfg["autorole"] is None
    assert cfg["log_dashboard_actions"] is False  # case décochée


def test_dashboard_audit_skips_threaded_discord_copy_when_disabled(dash, monkeypatch):
    from web import dashboard

    monkeypatch.setitem(dash.client.application.config, "NEXUS_DASHBOARD_DISCORD_LOG_ENABLED", False)

    def unexpected_thread(*_args, **_kwargs):
        pytest.fail("the Worker-compatible dashboard path must not start a thread")

    monkeypatch.setattr(dashboard.threading, "Thread", unexpected_thread)
    response = dash.client.post(dash.url(), data={"logs_channel": "56"})

    assert response.status_code == 302
    assert "Updated general config" in dash.audit()


def test_guild_page_post_keeps_changes_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url(),
        data={"logs_channel": "56", "autorole": "9", "log_dashboard_actions": "on"},
    )

    assert response.status_code == 302
    cfg = dash.cfg()
    assert cfg["autorole"] == 9
    assert cfg["log_dashboard_actions"] is True
    assert cfg["logs_channel"] == "logs"
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


def test_guild_page_post_reports_partial_success_when_later_config_write_fails(
    dash, monkeypatch
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class PartiallyBrokenGeneralConfigService:
        def dashboard_set_feature_toggles(self, *_args, **_kwargs):
            raise RuntimeError("private feature toggle transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(
        dashboard, "get_bot_service", lambda: PartiallyBrokenGeneralConfigService()
    )
    response = dash.client.post(
        dash.url(),
        data={"autorole": "9", "log_dashboard_actions": "on"},
    )

    assert response.status_code == 302
    assert dash.cfg()["autorole"] == 9
    assert dash.cfg()["log_dashboard_actions"] is False
    messages = [message for _, message in flashes(dash.client)]
    assert any("Some configuration changes were saved" in message for message in messages)
    assert all("private feature toggle transport details" not in message for message in messages)


def test_guild_page_post_rejects_risky_autorole(dash):
    dash.client.post(dash.url(), data={"autorole": "10"})
    messages = [m for _, m in flashes(dash.client)]
    assert any("Admins" in m and "unsafe" in m for m in messages)
    assert dash.cfg()["autorole"] is None


@pytest.mark.parametrize(("data", "failing_operation"), [
    ({"autorole": "none"}, "dashboard_set_autorole"),
    ({"autorole": "invalid", "log_dashboard_actions": "on"}, "dashboard_set_feature_toggles"),
    ({"autorole": "invalid", "logs_channel": "56"}, "dashboard_set_logs_channel"),
])
def test_guild_page_post_returns_generic_503_when_config_write_fails(
    dash, monkeypatch, data, failing_operation
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenGeneralConfigService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private general config transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenGeneralConfigService())
    response = dash.client.post(dash.url(), data=data)

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private general config transport details" not in response.data


def test_automod_exempt_roles_are_filtered_to_real_roles(dash):
    resp = dash.client.post(dash.url("/automod"), data={"allowed_roles": ["9", "424242", "abc"]})
    assert resp.status_code == 302
    assert dash.cfg()["allowed_roles"] == [9]
    assert "Updated anti-raid exemptions" in dash.audit()


def test_automod_exemption_update_succeeds_when_audit_fails(dash, monkeypatch):
    from web import dashboard

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(dash.url("/automod"), data={"allowed_roles": ["9"]})

    assert response.status_code == 302
    assert dash.cfg()["allowed_roles"] == [9]
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


def test_automod_exempt_roles_preserve_everyone_role_support(dash):
    resp = dash.client.post(dash.url("/automod"), data={"allowed_roles": [GID]})
    assert resp.status_code == 302
    assert dash.cfg()["allowed_roles"] == [int(GID)]



@pytest.mark.parametrize(("path", "data", "failing_operation"), [
    ("/automod", {"allowed_roles": ["9"]}, "dashboard_roles_snapshot"),
    ("/automod", {"allowed_roles": ["9"]}, "dashboard_set_automod_exempt_roles"),
    ("/permissions/add", {"commands": ["ban"], "role_id": "9"}, "dashboard_roles_snapshot"),
    ("/permissions/add", {"commands": ["ban"], "role_id": "9"}, "dashboard_add_command_role"),
    ("/permissions/template", {"template_id": "custom:missing", "role_id": "9"}, "dashboard_config_snapshot"),
    ("/permissions/remove", {"command": "ban", "role_id": "9"}, "dashboard_remove_command_role"),
])
def test_dashboard_role_write_routes_return_generic_503_on_service_outage(
    dash, monkeypatch, path, data, failing_operation
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenRoleService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private dashboard write transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenRoleService())
    response = dash.client.post(dash.url(path), data=data)

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private dashboard write transport details" not in response.data


# ----------------------------------------------------------------- permissions

def test_permission_routes_require_server_owner(dash):
    dash.login(user_id="777")
    for path, data in (("/permissions/add", {"commands": "ban", "role_id": "9"}),
                       ("/permissions/remove", {"command": "ban", "role_id": "9"}),
                       ("/permissions/template", {"template_id": "x", "role_id": "9"}),
                       ("/lock", {})):
        resp = dash.client.post(dash.url(path), data=data)
        assert resp.status_code == 403 and resp.get_json() == {"error": "Server owner required"}, path
    assert dash.client.get(dash.url("/audit/export.csv")).status_code == 403


def test_permission_add_remove_and_template(dash):
    nexus = dash.nexus
    cmds = list(nexus.MODERATION_COMMANDS)[:2]
    resp = dash.client.post(dash.url("/permissions/add"), data={
        "commands": [cmds[0], cmds[1], "bogus"], "role_id": "9"})
    assert resp.status_code == 302
    roles = dash.cfg()["command_roles"]
    assert roles[cmds[0]] == [9] and roles[cmds[1]] == [9] and "bogus" not in roles
    assert "Added command permissions" in dash.audit()
    # role inconnu -> aucune écriture
    dash.client.post(dash.url("/permissions/add"), data={"commands": cmds[0], "role_id": "31337"})
    assert dash.cfg()["command_roles"][cmds[0]] == [9]
    # retrait
    dash.client.post(dash.url("/permissions/remove"), data={"command": cmds[0], "role_id": "9"})
    assert dash.cfg()["command_roles"][cmds[0]] == []
    assert "Removed command permission" in dash.audit()
    # template intégré
    key = next(iter(nexus.COMMAND_TEMPLATES))
    dash.client.post(dash.url("/permissions/template"), data={"template_id": f"builtin:{key}", "role_id": "10"})
    for cmd in nexus.COMMAND_TEMPLATES[key]["commands"]:
        assert 10 in dash.cfg()["command_roles"][cmd]
    assert "Applied permission template" in dash.audit()
    # template perso
    from config_store import set_command_template
    set_command_template(GID, "mine", ["zzz_custom_cmd"])
    dash.client.post(dash.url("/permissions/template"), data={"template_id": "custom:mine", "role_id": "9"})
    assert dash.cfg()["command_roles"]["zzz_custom_cmd"] == [9]
    # role invalide -> redirection sans effet
    resp = dash.client.post(dash.url("/permissions/template"), data={"template_id": "custom:mine", "role_id": "x"})
    assert resp.status_code == 302


def test_lock_toggle(dash):
    dash.client.post(dash.url("/lock"))
    assert int(GID) in dash.nexus.bot.locked_guilds and "Locked the bot" in dash.audit()
    dash.client.post(dash.url("/lock"))
    assert int(GID) not in dash.nexus.bot.locked_guilds and "Unlocked the bot" in dash.audit()

def test_audit_exports(dash):
    from audit import record_audit
    record_audit(GID, "42", "Bob", "Did a thing", "some details")
    resp = dash.client.get(dash.url("/audit/export.csv"))
    assert resp.status_code == 200 and resp.mimetype == "text/csv"
    assert resp.headers["Content-Disposition"] == f"attachment; filename=audit_{GID}.csv"
    assert "Did a thing" in resp.get_data(as_text=True)
    resp = dash.client.get(dash.url("/audit/export.pdf"))
    assert resp.status_code == 200 and resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF")
    assert resp.headers["Content-Disposition"] == f"attachment; filename=audit_{GID}.pdf"


@pytest.mark.parametrize(("path", "failing_operation"), [
    ("/audit/export.csv", "dashboard_audit_export_records"),
    ("/audit/export.pdf", "guild_name"),
    ("/audit/export.pdf", "dashboard_audit_export_records"),
    ("/lock", "api_health_snapshot"),
    ("/lock", "set_guild_locked"),
])
def test_dashboard_audit_exports_and_lock_return_generic_503_on_service_outage(
    dash, monkeypatch, path, failing_operation
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenDashboardService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private audit and lock transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenDashboardService())
    if path == "/lock":
        response = dash.client.post(dash.url(path))
    else:
        response = dash.client.get(dash.url(path))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private audit and lock transport details" not in response.data


# ------------------------------------------------------------------- features

@pytest.mark.parametrize("failing_operation", ["guild_name", "dashboard_config_snapshot"])
def test_features_page_returns_generic_503_when_snapshot_service_fails(
    dash, monkeypatch, failing_operation
):
    from web import dashboard

    class BrokenFeaturesService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*args, **kwargs):
                    raise RuntimeError("private features transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenFeaturesService())
    response = dash.client.get(dash.url("/features"))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private features transport details" not in response.data


def test_features_page_and_toggle_audit(dash):
    resp = dash.client.get(dash.url("/features"))
    assert resp.status_code == 200 and "feat__antinuke" in resp.get_data(as_text=True)
    resp = dash.client.post(dash.url("/features"), data={"feat__antinuke": "on"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/dashboard/{GID}/features")
    cfg = dash.cfg()
    assert cfg["antinuke_enabled"] is True and cfg["remindme_enabled"] is False
    entry = dash.col.audit.find_one({"action": "Updated feature toggles"})
    assert entry["details"] == "enabled: antinuke | disabled: remindme"
    count = len(dash.audit())
    dash.client.post(dash.url("/features"), data={"feat__antinuke": "on"})  # inchangé
    assert len(dash.audit()) == count  # rien à auditer


def test_feature_toggle_keeps_change_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(dash.url("/features"), data={"feat__antinuke": "on"})

    assert response.status_code == 302
    assert dash.cfg()["antinuke_enabled"] is True
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


# ------------------------------------------------------------------- settings

@pytest.mark.parametrize(
    "failing_operation", ["dashboard_settings_snapshot", "dashboard_config_snapshot"]
)
def test_settings_page_returns_generic_503_when_snapshot_service_fails(
    dash, monkeypatch, failing_operation
):
    from web import dashboard

    class BrokenSettingsService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*args, **kwargs):
                    raise RuntimeError("private settings transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenSettingsService())
    response = dash.client.get(dash.url("/settings"))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private settings transport details" not in response.data


def test_settings_page_renders(dash):
    resp = dash.client.get(dash.url("/settings"))
    assert resp.status_code == 200 and "automod_spam_count" in resp.get_data(as_text=True)


@pytest.mark.parametrize(("section", "data", "failing_operation"), [
    ("automod", {"automod_spam_count": "24"}, "dashboard_settings_snapshot"),
    ("automod", {"automod_spam_count": "24"}, "dashboard_config_snapshot"),
    ("automod", {"automod_spam_count": "24"}, "dashboard_update_numeric_settings"),
    ("language", {"language": "fr"}, "dashboard_set_language"),
    ("lists", {"banned_words": "blocked-word"}, "dashboard_set_moderation_lists"),
    ("channels", {"welcome_channel_id": "55"}, "dashboard_update_resource_settings"),
])
def test_settings_save_returns_generic_503_when_service_fails(
    dash, monkeypatch, section, data, failing_operation
):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenSettingsSaveService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private settings save transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenSettingsSaveService())
    response = dash.client.post(dash.url(f"/settings/{section}"), data=data)

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private settings save transport details" not in response.data


def test_settings_save_reports_partial_success_when_later_write_fails(dash, monkeypatch):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class PartiallyBrokenSettingsService:
        def dashboard_update_resource_settings(self, *_args, **_kwargs):
            raise RuntimeError("private resource settings transport details")

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(
        dashboard, "get_bot_service", lambda: PartiallyBrokenSettingsService()
    )
    response = dash.client.post(
        dash.url("/settings/quarantine"),
        data={
            "quarantine_hold_minutes": "45",
            "quarantine_role_id": "9",
            "quarantine_channel_id": "56",
        },
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("#sec-quarantine")
    assert dash.cfg()["quarantine_hold_minutes"] == 45
    assert dash.cfg().get("quarantine_role_id") is None
    messages = [message for _, message in flashes(dash.client)]
    assert any("Some settings were saved before another update failed" in message for message in messages)
    assert all("private resource settings transport details" not in message for message in messages)


def test_settings_save_succeeds_when_audit_service_fails(dash, monkeypatch):
    from web import dashboard

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url("/settings/automod"),
        data={"automod_spam_count": "24"},
    )

    assert response.status_code == 302
    assert dash.cfg()["automod_spam_count"] == 24
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


def test_settings_async_save_returns_json_without_following_redirect(dash):
    headers = {"X-Nexus-Async": "1", "Accept": "application/json"}
    response = dash.client.post(
        dash.url("/settings/automod"),
        data={"automod_spam_count": "24", "automod_caps_ratio": "0.55"},
        headers=headers,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["redirect"].endswith("#sec-automod")
    assert any("saved" in item["message"].lower() or "enregistr" in item["message"].lower()
               for item in payload["messages"])
    assert dash.cfg()["automod_spam_count"] == 24

    invalid = dash.client.post(
        dash.url("/settings/automod"),
        data={"automod_spam_count": "not-a-number"},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.get_json()["ok"] is False
    assert dash.cfg()["automod_spam_count"] == 24


def _post(dash, section, data):
    return dash.client.post(dash.url(f"/settings/{section}"), data=data)


def test_settings_automod_valid_and_invalid(dash):
    resp = _post(dash, "automod", {"automod_spam_count": "20", "automod_caps_ratio": "0.5", "automod_raid_count": ""})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("#sec-automod")
    cfg = dash.cfg()
    assert cfg["automod_spam_count"] == 20 and cfg["automod_caps_ratio"] == 0.5
    assert cfg["automod_raid_count"] == 5  # champ vide ignoré (valeur par défaut conservée)
    assert "Updated settings (automod)" in dash.audit()
    _post(dash, "automod", {"automod_spam_count": "abc"})  # non numérique : rejeté, rien n'est écrit
    assert dash.cfg()["automod_spam_count"] == 20
    assert "error-automod" in [c for c, _ in flashes(dash.client)]
    # Hors bornes : la valeur est PLAFONNÉE (clamp) à [min, max], pas rejetée
    _post(dash, "automod", {"automod_spam_count": "5000"})
    assert dash.cfg()["automod_spam_count"] == 1000
    _post(dash, "automod", {"automod_spam_count": "0"})
    assert dash.cfg()["automod_spam_count"] == 1


def test_settings_protection_kick_always_after_mute(dash):
    _post(dash, "protection", {"warn_mute_threshold": "5", "warn_kick_threshold": "3"})
    cfg = dash.cfg()
    assert cfg["warn_mute_threshold"] == 5 and cfg["warn_kick_threshold"] == 6
    assert cfg["warn_escalation_enabled"] is False
    _post(dash, "protection", {"warn_escalation_enabled": "on"})
    assert dash.cfg()["warn_escalation_enabled"] is True


def test_settings_channels_and_roles_are_validated_against_the_server(dash):
    _post(dash, "channels", {"welcome_channel_id": "55", "jtc_channel_id": "66", "boost_channel_id": "none"})
    cfg = dash.cfg()
    assert cfg["welcome_channel_id"] == 55 and cfg["jtc_channel_id"] == 66
    assert cfg["boost_channel_id"] is None
    _post(dash, "channels", {"welcome_channel_id": "99999"})  # salon inexistant : tout est rejeté
    assert dash.cfg()["welcome_channel_id"] == 55
    _post(dash, "channels", {"welcome_channel_id": "66"})  # un salon vocal n'est pas un salon texte
    assert dash.cfg()["welcome_channel_id"] == 55
    _post(dash, "quarantine", {"quarantine_role_id": "9", "quarantine_channel_id": "56",
                                "quarantine_hold_minutes": "45"})
    cfg = dash.cfg()
    assert cfg["quarantine_role_id"] == 9 and cfg["quarantine_channel_id"] == 56
    assert cfg["quarantine_hold_minutes"] == 45
    _post(dash, "quarantine", {"quarantine_role_id": GID})  # @everyone refusé
    assert dash.cfg()["quarantine_role_id"] == 9
    _post(dash, "verification", {"verified_role_id": "9", "unverified_role_id": "9"})  # même rôle : refusé
    assert dash.cfg().get("verified_role_id") is None
    _post(dash, "verification", {"verified_role_id": "9", "unverified_role_id": "10"})  # rôle admin : refusé
    assert dash.cfg().get("verified_role_id") is None
    _post(dash, "verification", {"verified_role_id": "9", "unverified_role_id": "11"})
    assert dash.cfg()["verified_role_id"] == 9 and dash.cfg()["unverified_role_id"] == 11


def test_settings_lists_and_language(dash):
    _post(dash, "lists", {"banned_words": "Foo\n\nbar\nFOO", "banned_domains": "Example.COM"})
    cfg = dash.cfg()
    assert len(cfg["banned_words"]) >= 2 and all(w == w.lower() for w in cfg["banned_words"])
    assert cfg["banned_domains"] == ["example.com"]
    _post(dash, "language", {"language": "fr"})
    assert dash.cfg()["language"] == "fr"
    _post(dash, "language", {"language": "xx"})
    assert dash.cfg()["language"] == "fr"
    dash.login(user_id="777")
    resp = _post(dash, "language", {"language": "en"})
    assert resp.status_code == 403 and resp.get_json() == {"error": "Server owner required"}
    resp = _post(dash, "nope", {})
    assert resp.status_code == 404 and resp.get_json() == {"error": "Unknown settings section"}


# -------------------------------------------------------------------- templates

def _template(dash, code="abc12345", public=True):
    dash.col.templates.insert_one({
        "code": code, "name": "My preset", "public": public, "created_guild_name": "Origin",
        "created_at": datetime.datetime.now(datetime.timezone.utc),
        "snapshot": {"command_roles_by_name": {"ban": ["Mods"], "kick": ["Mods", "Ghost"]},
                     "feature_toggles": {"antinuke": True}, "automod": {"automod_spam_count": 7, "automod_raid_count": None},
                     "warn_escalation_enabled": True}})


def test_template_marketplace_lists_public_only(dash):
    _template(dash)
    dash.col.templates.insert_one({"code": "priv0000", "name": "SecretPreset", "public": False,
                                   "created_guild_name": "X", "created_at": datetime.datetime.now(datetime.timezone.utc),
                                   "snapshot": {}})
    text = dash.client.get(dash.url("/templates")).get_data(as_text=True)
    assert "My preset" in text and "SecretPreset" not in text


@pytest.mark.parametrize("failing_operation", ["dashboard_settings_snapshot", "dashboard_template_snapshot"])
def test_template_import_returns_generic_503_when_snapshot_fails(dash, monkeypatch, failing_operation):
    import web.dashboard as dashboard_module

    class BrokenImportService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*args, **kwargs):
                    raise RuntimeError("private template import transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: BrokenImportService())
    response = dash.client.get(dash.url("/templates/import/abc12345"))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private template import transport details" not in response.data


def test_template_import_unknown_get_and_apply(dash):
    resp = dash.client.get(dash.url("/templates/import/nope"))
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/dashboard/{GID}/templates")
    _template(dash)
    resp = dash.client.get(dash.url("/templates/import/abc12345"))
    page = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "My preset" in page
    assert "Mods" in page and "@everyone" not in page
    before_invalid_import = dash.col.config.find_one({"guild_id": GID})
    invalid = dash.client.post(
        dash.url("/templates/import/abc12345"),
        data={"map__0": "999", "map__1": "9"},
    )
    assert invalid.status_code == 302
    assert invalid.headers["Location"].endswith("/templates/import/abc12345")
    assert dash.col.config.find_one({"guild_id": GID}) == before_invalid_import
    resp = dash.client.post(dash.url("/templates/import/abc12345"), data={"map__0": "10", "map__1": "9"})
    # noms triés : ["Ghost", "Mods"] -> Ghost -> 10, Mods -> 9
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/dashboard/{GID}")
    cfg = dash.cfg()
    assert cfg["command_roles"]["ban"] == [9] and cfg["command_roles"]["kick"] == [9, 10] or \
        sorted(cfg["command_roles"]["kick"]) == [9, 10]
    assert cfg["antinuke_enabled"] is True and cfg["automod_spam_count"] == 7
    assert cfg["warn_escalation_enabled"] is True
    assert cfg.get("automod_raid_count") is None  # valeur None du snapshot ignorée (jamais écrite)
    assert any(a.startswith("Imported template 'My preset' from Origin") for a in dash.audit())


def test_template_import_reports_partial_success_when_role_write_fails(dash, monkeypatch):
    import web.dashboard as dashboard_module

    _template(dash)
    real_service = dashboard_module.get_bot_service()
    add_calls = 0

    class PartiallyBrokenTemplateService:
        def dashboard_add_command_role(self, guild_id, command, role_id):
            nonlocal add_calls
            add_calls += 1
            if add_calls == 2:
                raise RuntimeError("private command role transport details")
            return real_service.dashboard_add_command_role(guild_id, command, role_id)

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(
        dashboard_module, "get_bot_service", lambda: PartiallyBrokenTemplateService()
    )
    response = dash.client.post(
        dash.url("/templates/import/abc12345"),
        data={"map__0": "10", "map__1": "9"},
    )

    assert response.status_code == 302
    cfg = dash.cfg()
    assert cfg["antinuke_enabled"] is True
    assert cfg["automod_spam_count"] == 7
    assert cfg["command_roles"]["ban"] == [9]
    assert cfg["command_roles"].get("kick", []) == []
    messages = [message for _, message in flashes(dash.client)]
    assert any("command-role changes may be incomplete" in message for message in messages)
    assert all("private command role transport details" not in message for message in messages)


def test_template_import_keeps_changes_when_audit_recording_fails(dash, monkeypatch):
    import web.dashboard as dashboard_module

    _template(dash)

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard_module, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url("/templates/import/abc12345"),
        data={"map__0": "10", "map__1": "9"},
    )

    assert response.status_code == 302
    cfg = dash.cfg()
    assert cfg["antinuke_enabled"] is True
    assert cfg["automod_spam_count"] == 7
    assert 10 in cfg["command_roles"]["kick"]
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)



# ------------------------------------------------------------- cases / appeals

@pytest.mark.parametrize(
    ("path", "failing_operation"),
    [
        ("/cases", "guild_name"),
        ("/cases", "api_sanction_cases_snapshot"),
        ("/cases", "dashboard_sanction_types_snapshot"),
        ("/appeals", "guild_name"),
        ("/appeals", "dashboard_submitted_appeals_snapshot"),
    ],
)
def test_case_and_appeal_pages_return_generic_503_when_snapshot_fails(
    dash, monkeypatch, path, failing_operation
):
    import web.dashboard as dashboard_module

    class BrokenPageService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*args, **kwargs):
                    raise RuntimeError("private dashboard transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: BrokenPageService())
    response = dash.client.get(dash.url(path))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private dashboard transport details" not in response.data


def test_cases_page_filters_by_type(dash):
    from sanctions_store import log_sanction
    log_sanction(GID, 10, "ban", "reason-ban-xyz", "mobile_app")
    log_sanction(GID, 11, "warn", "reason-warn-xyz", "automod")
    text = dash.client.get(dash.url("/cases")).get_data(as_text=True)
    assert "reason-ban-xyz" in text and "reason-warn-xyz" in text
    text = dash.client.get(dash.url("/cases?type=warn")).get_data(as_text=True)
    assert "reason-warn-xyz" in text and "reason-ban-xyz" not in text


def _submitted(dash, token, sanction="ban", case_id=7):
    from sanctions_store import create_sanction_appeal
    dash.col.sanctions.insert_one({
        "guild_id": GID, "case_id": case_id, "user_id": "42",
        "type": sanction, "reason": "why-banned", "moderator_id": "staff",
        "timestamp": datetime.datetime.now(datetime.timezone.utc),
    })
    create_sanction_appeal(GID, case_id, sanction, 42, "Bob", "why-banned", token)
    dash.col.ban_appeals.update_one({"token": token}, {"$set": {
        "status": "submitted", "appeal_text": "appeal-body-xyz",
        "submitted_at": datetime.datetime.now(datetime.timezone.utc)}})


def test_appeals_review_accept_and_deny(dash):
    _submitted(dash, "t1")
    _submitted(dash, "t2", sanction="warn", case_id=8)
    text = dash.client.get(dash.url("/appeals")).get_data(as_text=True)
    assert "appeal-body-xyz" in text
    assert "t1" not in text and "/appeals/7/accept" in text
    resp = dash.client.post(dash.url("/appeals/7/accept"))
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/dashboard/{GID}/appeals")
    assert dash.col.ban_appeals.find_one({"token": "t1"})["status"] == "accepted"
    assert dash.guild.unbanned == [42]
    assert "Accepted appeal (via dashboard)" in dash.audit()
    assert any("accepted" in m for m in dash.dm)
    dash.client.post(dash.url("/appeals/8/deny"))
    assert dash.col.ban_appeals.find_one({"token": "t2"})["status"] == "denied"
    assert "Denied appeal (via dashboard)" in dash.audit()
    assert any("denied" in m for m in dash.dm)
    # déjà résolu -> flash "plus disponible", aucun changement
    resp = dash.client.post(dash.url("/appeals/7/accept"))
    assert resp.status_code == 302
    assert any("no longer available" in m for _, m in flashes(dash.client))


def test_dashboard_failed_appeal_reversal_releases_claim(dash, monkeypatch):
    import web.dashboard as dashboard_module

    _submitted(dash, "failed-accept")

    real_service = dashboard_module.get_bot_service()
    class FailedAppealService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def api_accept_appeal_by_case(self, *_args):
            return {"success": False, "message": "Discord temporarily unavailable"}

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: FailedAppealService())
    response = dash.client.post(dash.url("/appeals/7/accept"))
    assert response.status_code == 500

    appeal = dash.col.ban_appeals.find_one({"token": "failed-accept"})
    assert appeal["status"] == "submitted"
    assert "processing_at" not in appeal


@pytest.mark.parametrize("action", ["accept", "deny"])
def test_dashboard_appeal_claim_prevents_concurrent_resolution(dash, monkeypatch, action):
    import web.dashboard as dashboard_module

    token = f"race-{action}"
    _submitted(dash, token)
    dash.col.ban_appeals.update_one(
        {"token": token}, {"$set": {"status": "processing"}}
    )
    service = dashboard_module.get_bot_service()
    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: service)

    response = dash.client.post(dash.url(f"/appeals/7/{action}"))
    assert response.status_code == 302
    assert dash.col.ban_appeals.find_one({"token": token})["status"] == "processing"


@pytest.mark.parametrize("session_token, supplied_token", [
    ("csrf-test-token-012345678901234567890123456789", "é" * 40),
    ("é" * 40, "é" * 40),
    ("csrf-test-token-012345678901234567890123456789", "x" * 257),
])
def test_dashboard_mutations_reject_malformed_csrf_strings_without_500(dash, session_token, supplied_token):
    with dash.client.session_transaction() as sess:
        sess["csrf_token"] = session_token

    response = dash.client.post(
        dash.url("/lang/fr"),
        data={"csrf_token": supplied_token},
    )
    assert response.status_code == 400



def test_dashboard_home_uses_bot_service_for_available_guild_ids(dash, monkeypatch):
    from web import dashboard

    dash.discord_guilds.append({
        "id": "999999999999999999", "name": "Not In Bot", "permissions": "8"
    })

    class FakeBotService:
        def available_guild_ids(self, candidate_ids):
            assert candidate_ids == [GID, "999999999999999999"]
            return [GID]

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: FakeBotService())
    response = dash.client.get("/dashboard")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Managed Server" in body
    assert "Not In Bot" not in body



@pytest.mark.parametrize("is_owner", [True, False])
def test_dashboard_owner_guard_uses_trusted_guild_snapshot(dash, monkeypatch, is_owner):
    from flask import session
    from web import dashboard

    class FakeBotService:
        def dashboard_overview_snapshot(self, guild_id, ticket_category_id=None):
            assert guild_id == GID
            assert ticket_category_id is None
            return {
                "owner_id": int(OWNER_ID) if is_owner else "345678901234567890",
            }

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: FakeBotService())

    @dashboard.dash_owner_required
    def protected(guild_id):
        return "allowed"

    with dash.nexus.api.test_request_context(dash.url()):
        session["dash_user"] = {"id": OWNER_ID}
        result = protected(GID)
        if is_owner:
            assert result == "allowed"
        else:
            response, status = result
            assert status == 403
            assert response.get_json() == {"error": "Server owner required"}


def test_dashboard_owner_guard_rejects_malformed_snapshot_owner_id(dash, monkeypatch):
    from flask import session
    from web import dashboard

    class FakeBotService:
        def dashboard_overview_snapshot(self, guild_id, ticket_category_id=None):
            return {"owner_id": "not-a-discord-id"}

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: FakeBotService())

    @dashboard.dash_owner_required
    def protected(guild_id):
        return "allowed"

    with dash.nexus.api.test_request_context(dash.url()):
        session["dash_user"] = {"id": OWNER_ID}
        response, status = protected(GID)
        assert status == 403
        assert response.get_json() == {"error": "Server owner required"}


def test_dashboard_owner_guard_returns_generic_503_when_bot_service_is_unavailable(dash, monkeypatch):
    from flask import session
    from web import dashboard

    class BrokenBotService:
        def dashboard_overview_snapshot(self, guild_id, ticket_category_id=None):
            raise RuntimeError("private bot transport details")

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenBotService())

    @dashboard.dash_owner_required
    def protected(guild_id):
        pytest.fail("Protected owner-only view must not run when BotService is unavailable")

    with dash.nexus.api.test_request_context(dash.url()):
        session["dash_user"] = {"id": OWNER_ID}
        response, status = protected(GID)

    assert status == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}

def test_read_only_dashboard_pages_use_guild_name_service(dash, monkeypatch):
    import web.dashboard as dashboard_module

    real_service = dashboard_module.get_bot_service()
    class GuildNameService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def guild_name(self, guild_id):
            assert guild_id == GID
            return "Service Guild Name"

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: GuildNameService())
    cases = dash.client.get(dash.url("/cases"))
    appeals = dash.client.get(dash.url("/appeals"))
    assert cases.status_code == 200 and "Service Guild Name" in cases.get_data(as_text=True)
    assert appeals.status_code == 200 and "Service Guild Name" in appeals.get_data(as_text=True)


@pytest.mark.parametrize("failing_operation", ["guild_name", "dashboard_public_templates_snapshot"])
def test_template_marketplace_returns_generic_503_when_service_fails(dash, monkeypatch, failing_operation):
    import web.dashboard as dashboard_module

    class BrokenMarketplaceService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*args, **kwargs):
                    raise RuntimeError("private marketplace transport details")
                return fail
            raise AssertionError(f"Unexpected BotService operation: {name}")

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: BrokenMarketplaceService())
    response = dash.client.get(dash.url("/templates"))

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private marketplace transport details" not in response.data


def test_feature_and_template_marketplace_pages_use_guild_name_service(dash, monkeypatch):
    import web.dashboard as dashboard_module

    real_service = dashboard_module.get_bot_service()
    class GuildNameService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def guild_name(self, guild_id):
            assert guild_id == GID
            return "Service Guild Name"

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: GuildNameService())
    features = dash.client.get(dash.url("/features"))
    marketplace = dash.client.get(dash.url("/templates"))
    assert features.status_code == 200 and "Service Guild Name" in features.get_data(as_text=True)
    assert marketplace.status_code == 200 and "Service Guild Name" in marketplace.get_data(as_text=True)


@pytest.mark.parametrize("failure_mode", ["provider_error", "exception"])
def test_dashboard_discord_log_failures_redact_sensitive_details(dash, monkeypatch, capsys, failure_mode):
    import web.dashboard as dashboard_module
    from flask import session

    sensitive = "https://discord.com/api/webhooks/123/private-secret"

    class FakeService:
        def dashboard_record_audit(self, *_args):
            return None

        def api_log_dashboard_action(self, *_args):
            if failure_mode == "exception":
                raise RuntimeError(sensitive)
            return False, sensitive

    class ImmediateThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setitem(dash.nexus.api.config, "NEXUS_DASHBOARD_DISCORD_LOG_ENABLED", True)
    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: FakeService())
    monkeypatch.setattr(dashboard_module.threading, "Thread", ImmediateThread)

    with dash.nexus.api.test_request_context("/dashboard/123456789012345678"):
        session["dash_user"] = {"id": OWNER_ID, "username": "bob"}
        dashboard_module.dash_log_action(GID, "Test action")

    output = capsys.readouterr().out
    assert sensitive not in output
    assert "private-secret" not in output
    if failure_mode == "provider_error":
        assert "(provider error)" in output
    else:
        assert "(RuntimeError)" in output


@pytest.mark.parametrize("decision", ["accepted", "denied"])
def test_failed_appeal_finalization_preserves_claim_after_acceptance(dash, monkeypatch, decision):
    import web.dashboard as dashboard_module

    calls = []
    appeal = {
        "case_id": 17,
        "user_id": "987654321098765432",
        "sanction_type": "ban",
    }

    real_service = dashboard_module.get_bot_service()

    class AppealService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def dashboard_submitted_appeals_snapshot(self, guild_id, limit):
            assert guild_id == GID and limit == 100
            return [appeal]

        def api_claim_appeal_by_case(self, guild_id, case_id):
            calls.append(("claim", guild_id, case_id))
            return True

        def api_accept_appeal_by_case(self, guild_id, case_id):
            calls.append(("reverse", case_id))
            return {"success": True, "message": "Unbanned"}

        def api_resolve_appeal_by_case(self, guild_id, case_id, status):
            calls.append(("resolve", status))
            return False

        def api_release_appeal_claim_by_case(self, guild_id, case_id):
            calls.append(("release", guild_id, case_id))
            return True

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: AppealService())
    response = dash.client.post(
        dash.url("/appeals/17/" + ("accept" if decision == "accepted" else "deny")),
        follow_redirects=False,
    )

    assert ("claim", GID, 17) in calls
    assert ("resolve", decision) in calls
    if decision == "accepted":
        assert ("reverse", 17) in calls
        assert response.status_code == 503
        assert "remains locked" in response.get_json()["error"]
        assert ("release", GID, 17) not in calls
    else:
        assert response.status_code == 302
        assert ("release", GID, 17) in calls


@pytest.mark.parametrize("decision", ["accepted", "denied"])
def test_appeal_finalization_exception_releases_claim_and_returns_generic_503(
    dash, monkeypatch, capsys, decision
):
    import web.dashboard as dashboard_module

    calls = []
    appeal = {
        "case_id": 18,
        "user_id": "987654321098765432",
        "sanction_type": "ban",
    }
    real_service = dashboard_module.get_bot_service()

    class AppealService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def dashboard_submitted_appeals_snapshot(self, guild_id, limit):
            return [appeal]

        def api_claim_appeal_by_case(self, guild_id, case_id):
            calls.append(("claim", guild_id, case_id))
            return True

        def api_accept_appeal_by_case(self, guild_id, case_id):
            calls.append(("reverse", case_id))
            return {"success": True, "message": "Unbanned"}

        def api_resolve_appeal_by_case(self, guild_id, case_id, status):
            raise RuntimeError("mongodb://private-user:private-password@db.internal")

        def api_release_appeal_claim_by_case(self, guild_id, case_id):
            calls.append(("release", guild_id, case_id))
            return True

    monkeypatch.setattr(dashboard_module, "get_bot_service", lambda: AppealService())
    response = dash.client.post(
        dash.url("/appeals/18/" + ("accept" if decision == "accepted" else "deny")),
        follow_redirects=False,
    )

    assert response.status_code == 503
    if decision == "accepted":
        assert "remains locked" in response.get_json()["error"]
    else:
        assert response.get_json() == {
            "error": "Unable to finalize this appeal. Please retry later."
        }
    assert ("claim", GID, 18) in calls
    if decision == "accepted":
        assert ("reverse", 18) in calls
        assert ("release", GID, 18) not in calls
    else:
        assert ("release", GID, 18) in calls
    output = capsys.readouterr().out
    assert "RuntimeError" in output
    assert "mongodb://" not in output
    assert "private-password" not in output


@pytest.mark.parametrize("failing_operation", [
    "dashboard_config_snapshot",
    "dashboard_overview_snapshot",
    "dashboard_sanction_stats_snapshot",
    "api_audit_snapshot",
    "api_health_snapshot",
])
def test_guild_page_returns_generic_503_when_overview_service_fails(dash, monkeypatch, failing_operation):
    from web import dashboard

    real_service = dashboard.get_bot_service()

    class BrokenOverviewService:
        def __getattr__(self, name):
            if name == failing_operation:
                def fail(*_args, **_kwargs):
                    raise RuntimeError("private dashboard transport details")
                return fail
            return getattr(real_service, name)

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenOverviewService())
    response = dash.client.get(dash.url())

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private dashboard transport details" not in response.data


def test_dashboard_home_returns_generic_503_when_bot_service_is_unavailable(dash, monkeypatch):
    from web import dashboard

    class BrokenBotService:
        def available_guild_ids(self, _guild_ids):
            raise RuntimeError("private bot transport details")

    monkeypatch.setattr(dashboard, "get_bot_service", lambda: BrokenBotService())
    response = dash.client.get("/dashboard")

    assert response.status_code == 503
    assert response.get_json() == {"error": "Dashboard service temporarily unavailable"}
    assert b"private bot transport details" not in response.data


def test_dashboard_lock_toggle_succeeds_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(dash.url("/lock"))

    assert response.status_code == 302
    assert int(GID) in dash.nexus.bot.locked_guilds
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


def test_permission_remove_keeps_change_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    service = dashboard.get_bot_service()
    service.dashboard_add_command_role(GID, "ban", 9)

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url("/permissions/remove"),
        data={"command": "ban", "role_id": "9"},
    )

    assert response.status_code == 302
    assert dash.cfg()["command_roles"]["ban"] == []
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)



def test_permission_add_reports_partial_success_when_later_command_fails(dash, monkeypatch):
    from web import dashboard

    commands = list(dash.nexus.MODERATION_COMMANDS)[:2]
    real_service = dashboard.get_bot_service()
    calls = 0

    class PartiallyBrokenPermissionService:
        def dashboard_add_command_role(self, guild_id, command, role_id):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("private command permission transport details")
            return real_service.dashboard_add_command_role(guild_id, command, role_id)

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(
        dashboard, "get_bot_service", lambda: PartiallyBrokenPermissionService()
    )
    response = dash.client.post(
        dash.url("/permissions/add"),
        data={"commands": commands, "role_id": "9"},
    )

    assert response.status_code == 302
    cfg = dash.cfg()["command_roles"]
    assert cfg[commands[0]] == [9]
    assert cfg.get(commands[1], []) == []
    messages = [message for _, message in flashes(dash.client)]
    assert any("Some permissions were added before another update failed" in message for message in messages)
    assert all("private command permission transport details" not in message for message in messages)


def test_permission_template_reports_partial_success_when_later_command_fails(dash, monkeypatch):
    from web import dashboard

    template_id, template = next(
        (item for item in dash.nexus.COMMAND_TEMPLATES.items() if len(item[1]["commands"]) >= 2)
    )
    commands = template["commands"]
    real_service = dashboard.get_bot_service()
    calls = 0

    class PartiallyBrokenPermissionService:
        def dashboard_add_command_role(self, guild_id, command, role_id):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("private template permission transport details")
            return real_service.dashboard_add_command_role(guild_id, command, role_id)

        def __getattr__(self, name):
            return getattr(real_service, name)

    monkeypatch.setattr(
        dashboard, "get_bot_service", lambda: PartiallyBrokenPermissionService()
    )
    response = dash.client.post(
        dash.url("/permissions/template"),
        data={"template_id": f"builtin:{template_id}", "role_id": "10"},
    )

    assert response.status_code == 302
    cfg = dash.cfg()["command_roles"]
    assert 10 in cfg[commands[0]]
    assert 10 not in cfg.get(commands[1], [])
    messages = [message for _, message in flashes(dash.client)]
    assert any("Some template permissions were applied before another update failed" in message for message in messages)
    assert all("private template permission transport details" not in message for message in messages)


def test_permission_add_keeps_changes_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    command = list(dash.nexus.MODERATION_COMMANDS)[0]

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url("/permissions/add"),
        data={"commands": [command], "role_id": "9"},
    )

    assert response.status_code == 302
    assert dash.cfg()["command_roles"][command] == [9]
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)


def test_permission_template_keeps_changes_when_audit_recording_fails(dash, monkeypatch):
    from web import dashboard

    template_id, template = next(iter(dash.nexus.COMMAND_TEMPLATES.items()))

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("private audit transport details")

    monkeypatch.setattr(dashboard, "dash_log_action", fail_audit)
    response = dash.client.post(
        dash.url("/permissions/template"),
        data={"template_id": f"builtin:{template_id}", "role_id": "10"},
    )

    assert response.status_code == 302
    assert all(10 in dash.cfg()["command_roles"][command] for command in template["commands"])
    messages = [message for _, message in flashes(dash.client)]
    assert any("audit log is temporarily unavailable" in message for message in messages)
    assert all("private audit transport details" not in message for message in messages)

@pytest.mark.parametrize(
    ("action", "failing_operation"),
    [
        ("accept", "dashboard_record_audit"),
        ("accept", "api_notify_appeal_result_by_case"),
        ("deny", "dashboard_record_audit"),
        ("deny", "api_notify_appeal_result_by_case"),
    ],
)
def test_dashboard_appeal_decision_survives_followup_outage(
    dash, monkeypatch, caplog, action, failing_operation
):
    import web.dashboard as dashboard_module

    token = f"followup-{action}-{failing_operation}"
    _submitted(dash, token, case_id=17)

    real_service = dashboard_module.get_bot_service()

    class FollowupUnavailableService:
        def __getattr__(self, name):
            return getattr(real_service, name)

        def __getattribute__(self, name):
            if name in {"dashboard_record_audit", "api_notify_appeal_result_by_case"}:
                if name == failing_operation:
                    def fail(*_args, **_kwargs):
                        raise RuntimeError("private appeal follow-up transport details")
                    return fail
            return object.__getattribute__(self, name)

    monkeypatch.setattr(
        dashboard_module, "get_bot_service", lambda: FollowupUnavailableService()
    )

    response = dash.client.post(dash.url(f"/appeals/17/{action}"))

    expected_status = "accepted" if action == "accept" else "denied"
    assert response.status_code == 302
    assert dash.col.ban_appeals.find_one({"token": token})["status"] == expected_status
    assert "private appeal follow-up transport details" not in caplog.text
    assert "Dashboard" in caplog.text
