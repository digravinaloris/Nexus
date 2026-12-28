"""Tests des modules extraits de main.py à l'étape 2a :
config_store, sanctions_store, audit, i18n.

Ils tournent sur une fausse base MongoDB en mémoire (mongomock) branchée via
`core.init_db()`, donc ils testent les VRAIES requêtes ($set, $addToSet, $pull,
$inc, tri...) sans aucune connexion réseau.
"""
import ast
import datetime
import os
import sys

import pytest

if os.getenv("CI"):
    import mongomock  # en CI : échec franc si la dépendance manque (pas de skip silencieux)
else:
    mongomock = pytest.importorskip("mongomock")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import audit  # noqa: E402
import config_store  # noqa: E402
import core  # noqa: E402
import sanctions_store  # noqa: E402

UTC = datetime.timezone.utc


@pytest.fixture(autouse=True)
def mongo_db():
    client = mongomock.MongoClient()
    database = client["discordbot"]
    core.init_db(client, database)
    old_bot = core.bot
    core.bot = None
    yield database
    core.bot = old_bot
    core.reset()


# ---------------------------------------------------------------- hygiène

MODULES = ["core", "config_store", "sanctions_store", "killswitch_store", "faq_store", "audit", "i18n", "utils"]


@pytest.mark.parametrize("module", MODULES)
def test_extracted_modules_never_import_main(module):
    """Sous `python main.py`, le module s'appelle __main__ : un `import main`
    le rechargerait une 2e fois (2e bot, commandes en double)."""
    with open(os.path.join(ROOT, "compat", f"{module}.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] != "main" for a in node.names), module
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "main", module


# ----------------------------------------------------------- config_store

def test_get_config_creates_defaults_once(mongo_db):
    cfg = config_store.get_config(123)
    assert cfg["guild_id"] == "123"
    assert cfg["logs_channel"] == "logs"
    assert cfg["quarantine_hold_minutes"] == 30
    assert cfg["remindme_enabled"] is True
    assert cfg["banned_words"] == []
    assert mongo_db["config"].count_documents({"guild_id": "123"}) == 1
    config_store.get_config(123)  # 2e appel : pas de doublon
    assert mongo_db["config"].count_documents({"guild_id": "123"}) == 1


def test_get_config_is_per_guild(mongo_db):
    config_store.update_config(1, "logs_channel", "mod-logs")
    assert config_store.get_config(1)["logs_channel"] == "mod-logs"
    assert config_store.get_config(2)["logs_channel"] == "logs"


def test_update_config_upserts(mongo_db):
    config_store.update_config(5, "autorole", "999")
    doc = mongo_db["config"].find_one({"guild_id": "5"})
    assert doc["autorole"] == "999"


def test_update_config_fields_updates_multiple_fields(mongo_db):
    config_store.update_config_fields(6, {"language": "fr", "autorole": "123"})
    cfg = config_store.get_config(6)
    assert cfg["language"] == "fr"
    assert cfg["autorole"] == "123"


def test_update_config_fields_rejects_empty_updates():
    with pytest.raises(ValueError):
        config_store.update_config_fields(6, {})


def test_command_roles_add_remove(mongo_db):
    config_store.get_config(7)
    config_store.add_command_role(7, "ban", "10")
    config_store.add_command_role(7, "ban", "10")  # $addToSet : pas de doublon
    config_store.add_command_role(7, "ban", "11")
    assert config_store.get_config(7)["command_roles"]["ban"] == ["10", "11"]
    config_store.remove_command_role(7, "ban", "10")
    assert config_store.get_config(7)["command_roles"]["ban"] == ["11"]


def test_set_command_template(mongo_db):
    config_store.get_config(8)
    config_store.set_command_template(8, "trial", ["warn", "mute"])
    assert config_store.get_config(8)["command_templates"]["trial"] == ["warn", "mute"]


def test_global_lock_defaults_to_false_and_toggles():
    assert config_store.get_global_lock() is False
    config_store.set_global_lock(True)
    assert config_store.get_global_lock() is True
    config_store.set_global_lock(False)
    assert config_store.get_global_lock() is False


@pytest.mark.parametrize("invalid", [None, 0, 1, "false", [], {}])
def test_global_lock_setter_rejects_non_boolean_values(invalid):
    with pytest.raises(ValueError, match="global lock state must be a boolean"):
        config_store.set_global_lock(invalid)
    assert config_store.get_global_lock() is False


# -------------------------------------------------------- sanctions_store

def test_warns_default_zero_and_set():
    assert sanctions_store.get_warns(1, 42) == 0
    sanctions_store.set_warns(1, 42, 3)
    assert sanctions_store.get_warns(1, 42) == 3
    assert sanctions_store.get_warns(2, 42) == 0  # autre serveur
    sanctions_store.set_warns(1, 42, 0)
    assert sanctions_store.get_warns(1, 42) == 0

@pytest.mark.parametrize("invalid", [None, -1, 1.5, "1", True, [], {}])
def test_get_warns_rejects_corrupt_persisted_counts(invalid, mongo_db):
    mongo_db["warns"].insert_one({"guild_id": "1", "user_id": "42", "count": invalid})

    with pytest.raises(ValueError, match="stored warning count must be a non-negative integer"):
        sanctions_store.get_warns(1, 42)


@pytest.mark.parametrize("invalid", [None, -1, -100, 1.5, 2.75, "1", True, False, [], {}])
def test_set_warns_rejects_non_integer_or_negative_counts(invalid, mongo_db):
    sanctions_store.set_warns(1, 42, 3)

    with pytest.raises(ValueError, match="warning count must be a non-negative integer"):
        sanctions_store.set_warns(1, 42, invalid)

    assert sanctions_store.get_warns(1, 42) == 3


def test_warn_counter_updates_are_atomic_and_never_negative(mongo_db):
    assert sanctions_store.increment_warns(1, 42) == 1
    assert sanctions_store.increment_warns(1, 42) == 2
    assert sanctions_store.increment_warns(2, 42) == 1
    assert sanctions_store.decrement_warns(1, 42) == 1
    assert sanctions_store.decrement_warns(1, 42) == 0
    assert sanctions_store.decrement_warns(1, 42) is None
    assert sanctions_store.get_warns(1, 42) == 0
    assert sanctions_store.get_warns(2, 42) == 1

def test_dashboard_warning_counts_are_scoped_and_time_bounded():
    since = datetime.datetime(2026, 11, 27, tzinfo=UTC)
    sanctions_store.set_warns(1, 42, 2)
    sanctions_store.set_warns(1, 43, 0)
    sanctions_store.set_warns(2, 44, 5)
    core.col.sanctions.insert_one({
        "guild_id": "1",
        "type": "warn",
        "timestamp": since + datetime.timedelta(hours=1),
    })
    core.col.sanctions.insert_one({
        "guild_id": "1",
        "type": "ban",
        "timestamp": since + datetime.timedelta(hours=1),
    })
    core.col.sanctions.insert_one({
        "guild_id": "1",
        "type": "warn",
        "timestamp": since - datetime.timedelta(seconds=1),
    })
    core.col.sanctions.insert_one({
        "guild_id": "2",
        "type": "warn",
        "timestamp": since + datetime.timedelta(hours=1),
    })

    assert sanctions_store.get_dashboard_warning_counts(1, since) == {
        "warned_count": 1,
        "warns_today": 1,
    }


def test_locked_channels_lifecycle():
    sanctions_store.mark_channel_locked(1, 100, "general", 7)
    sanctions_store.mark_channel_locked(1, 101, "voice", 7, channel_type="voice")
    streamed = sanctions_store.iter_locked_channels(1)
    assert {c["channel_id"] for c in streamed} == {"100", "101"}
    locked = sanctions_store.get_locked_channels(1)
    assert isinstance(locked, list)
    assert {c["channel_id"] for c in locked} == {"100", "101"}
    assert {c["channel_type"] for c in locked} == {"text", "voice"}
    sanctions_store.mark_channel_unlocked(1, 100)
    assert [c["channel_id"] for c in sanctions_store.iter_locked_channels(1)] == ["101"]
    assert [c["channel_id"] for c in sanctions_store.get_locked_channels(1)] == ["101"]
    assert list(sanctions_store.iter_locked_channels(2)) == []
    assert sanctions_store.get_locked_channels(2) == []


def test_case_ids_increment_per_guild():
    assert sanctions_store.get_next_case_id(1) == 1
    assert sanctions_store.get_next_case_id(1) == 2
    assert sanctions_store.get_next_case_id(2) == 1  # compteur indépendant


def test_log_sanction_and_get_case():
    case_id = sanctions_store.log_sanction(1, 42, "ban", "spam", 7)
    assert case_id == 1
    doc = sanctions_store.get_case(1, case_id)
    assert doc["user_id"] == "42" and doc["type"] == "ban"
    assert doc["reason"] == "spam" and doc["moderator_id"] == "7"
    assert sanctions_store.get_case(2, case_id) is None  # scopé par serveur
    second = sanctions_store.log_sanction(1, 43, "warn", "", "automod")
    assert second == 2
    assert sanctions_store.get_case(1, second)["reason"] == "No reason provided"


def test_sanction_appeals_roundtrip():
    sanctions_store.create_sanction_appeal(1, 5, "ban", 42, "Bob", "spam", "tok123")
    appeal = sanctions_store.get_ban_appeal("tok123")
    assert appeal["status"] == "pending" and appeal["user_name"] == "Bob"
    assert appeal["ban_reason"] == "spam"
    assert appeal["appeal_text"] is None
    assert sanctions_store.get_ban_appeal_by_case(1, 5)["token"] == "tok123"
    assert sanctions_store.get_ban_appeal("nope") is None


def test_warnlist_snapshot_is_guild_scoped_and_bounded(mongo_db):
    for user_id in range(1, 5):
        sanctions_store.set_warns(1, user_id, user_id)
    sanctions_store.set_warns(2, 99, 5)
    docs = sanctions_store.get_warnlist(1, limit=2)
    assert len(docs) == 2
    assert all(doc["guild_id"] == "1" for doc in docs)


def test_appeal_case_id_actions_are_guild_scoped_and_atomic(mongo_db):
    sanctions_store.create_sanction_appeal(1, 7, "ban", 42, "Bob", "reason", "secret-token")
    mongo_db["ban_appeals"].update_one({"token": "secret-token"}, {"$set": {
        "status": "submitted", "appeal_text": "Please review", "submitted_at": datetime.datetime.now(UTC),
    }})
    assert sanctions_store.claim_sanction_appeal_by_case(1, 7) is True
    assert sanctions_store.claim_sanction_appeal_by_case(1, 7) is False
    assert sanctions_store.resolve_sanction_appeal_by_case(2, 7, "denied") is False
    assert sanctions_store.release_sanction_appeal_claim_by_case(1, 7) is True
    assert sanctions_store.claim_sanction_appeal_by_case(1, 7) is True
    assert sanctions_store.resolve_sanction_appeal_by_case(1, 7, "accepted") is True
    assert mongo_db["ban_appeals"].find_one({"token": "secret-token"})["status"] == "accepted"
    with pytest.raises(ValueError):
        sanctions_store.resolve_sanction_appeal_by_case(1, 7, "processing")


def test_sanction_stats_are_zero_filled():
    sanctions_store.log_sanction(1, 42, "warn", "a", 7)
    sanctions_store.log_sanction(1, 43, "ban", "b", 7)
    sanctions_store.log_sanction(2, 44, "warn", "c", 7)  # autre serveur : ignoré
    series = sanctions_store.get_sanction_stats(1, days=7)
    assert len(series) == 7  # un point par jour, même les jours calmes
    assert [v for _, v in series][-1] == 2  # aujourd'hui
    assert sum(v for _, v in series) == 2

def test_sanction_stats_group_timestamps_by_utc_day(mongo_db):
    now = datetime.datetime.now(UTC)
    today = now.date()
    yesterday = today - datetime.timedelta(days=1)
    mongo_db["sanctions"].insert_many([
        {"guild_id": "1", "timestamp": datetime.datetime.combine(today, datetime.time(1))},
        {"guild_id": "1", "timestamp": datetime.datetime.combine(today, datetime.time(12))},
        {"guild_id": "1", "timestamp": datetime.datetime.combine(yesterday, datetime.time(23))},
        {"guild_id": "2", "timestamp": datetime.datetime.combine(today, datetime.time(8))},
    ])

    series = sanctions_store.get_sanction_stats(1, days=3)

    assert [count for _, count in series] == [0, 1, 2]


# ------------------------------------------------------------------ audit

def test_record_audit_truncates_details(mongo_db):
    audit.record_audit(1, 42, "Bob", "config change", "x" * 900)
    doc = mongo_db["audit_log"].find_one({"guild_id": "1"})
    assert doc["actor_id"] == "42" and doc["actor_name"] == "Bob"
    assert len(doc["details"]) == 500


def test_record_audit_never_raises_when_mongo_not_ready(capsys):
    core.reset()
    audit.record_audit(1, None, "Web", "x")  # ne doit pas lever
    assert "Failed to record audit entry" in capsys.readouterr().out


class FakeBot:
    def get_user(self, user_id):
        return "CachedUser" if user_id == 7 else None


def test_get_audit_log_merges_sources_sorted_desc(mongo_db):
    core.bot = FakeBot()
    now = datetime.datetime.now(UTC)
    mongo_db["audit_log"].insert_one({
        "guild_id": "1", "actor_name": "Admin", "action": "config",
        "details": "d", "timestamp": now - datetime.timedelta(minutes=10)})
    for mod, minutes in (("mobile_app", 5), ("automod", 4), ("7", 3), ("999", 2)):
        mongo_db["sanctions"].insert_one({
            "guild_id": "1", "moderator_id": mod, "type": "mute", "case_id": minutes,
            "reason": "r", "timestamp": now - datetime.timedelta(minutes=minutes)})
    entries = audit.get_audit_log(1, limit=10)
    assert [e["actor_name"] for e in entries] == [
        "Moderator 999", "CachedUser", "🤖 AutoMod", "📱 Mobile App", "Admin"]
    assert entries[0]["action"] == "Mute (case #2)"
    assert len(audit.get_audit_log(1, limit=2)) == 2
    assert audit.get_audit_log(2) == []


def test_sparkline_svg():
    assert audit.build_sparkline_svg([]) == ""
    svg = audit.build_sparkline_svg([("01/01", 0), ("02/01", 5)])
    assert svg.startswith("<svg") and svg.count("<rect") == 2
    assert "02/01: 5" in svg


# ------------------------------------------------------------------- i18n

def test_i18n_loads_both_languages():
    import i18n
    assert set(i18n.TRANSLATIONS) == {"en", "fr"}
    assert i18n.TRANSLATIONS["en"] and i18n.TRANSLATIONS["fr"]


def test_i18n_t_follows_session_language_with_fallbacks():
    flask = pytest.importorskip("flask")
    import i18n
    app = flask.Flask("t")
    app.secret_key = "x"
    en_key = next(k for k, v in i18n.TRANSLATIONS["en"].items() if isinstance(v, str))
    with app.test_request_context():
        assert i18n.current_lang() == "en" and i18n.current_theme() == "dark"
        assert i18n.t(en_key) == i18n.TRANSLATIONS["en"][en_key]
        assert i18n.t("cle_inexistante_xyz") == "cle_inexistante_xyz"
        flask.session["lang"] = "fr"
        flask.session["theme"] = "light"
        assert i18n.current_lang() == "fr" and i18n.current_theme() == "light"
        assert i18n.t(en_key) == i18n.TRANSLATIONS["fr"].get(en_key, i18n.TRANSLATIONS["en"][en_key])



def test_rest_sanction_query_helpers_are_guild_scoped_and_sorted(mongo_db):
    sanctions_store.set_warns(1, 42, 2)
    sanctions_store.set_warns(1, 43, 0)
    sanctions_store.set_warns(2, 44, 5)
    assert [(d["user_id"], d["count"]) for d in sanctions_store.get_warnlist(1)] == [("42", 2)]

    older = sanctions_store.log_sanction(1, 42, "warn", "older", 7)
    newer = sanctions_store.log_sanction(1, 43, "ban", "newer", 7)
    sanctions_store.log_sanction(2, 44, "warn", "other guild", 7)
    mongo_db["sanctions"].update_one({"guild_id": "1", "case_id": older}, {"$set": {"timestamp": datetime.datetime.now(UTC) - datetime.timedelta(days=1)}})
    mongo_db["sanctions"].update_one({"guild_id": "1", "case_id": newer}, {"$set": {"timestamp": datetime.datetime.now(UTC)}})
    assert sanctions_store.get_sanction_cases(1, limit=1)[0]["case_id"] == newer
    assert [c["case_id"] for c in sanctions_store.get_sanction_cases(1, "warn", 10)] == [older]

    sanctions_store.create_sanction_appeal(1, 1, "ban", 42, "Bob", "r", "pending")
    mongo_db["ban_appeals"].update_one({"token": "pending"}, {"$set": {"status": "submitted", "submitted_at": datetime.datetime.now(UTC)}})
    sanctions_store.create_sanction_appeal(1, 2, "ban", 43, "Alice", "r", "other")
    mongo_db["ban_appeals"].update_one({"token": "other"}, {"$set": {"status": "submitted", "submitted_at": datetime.datetime.now(UTC)}})
    sanctions_store.create_sanction_appeal(2, 3, "ban", 44, "Carol", "r", "foreign")
    mongo_db["ban_appeals"].update_one({"token": "foreign"}, {"$set": {"status": "submitted", "submitted_at": datetime.datetime.now(UTC)}})
    assert {a["token"] for a in sanctions_store.get_submitted_appeals(1)} == {"pending", "other"}



def test_get_sanction_types_is_guild_scoped(mongo_db):
    sanctions_store.log_sanction(1, 42, "warn", "warning", 7)
    sanctions_store.log_sanction(1, 43, "ban", "ban", 7)
    sanctions_store.log_sanction(2, 44, "mute", "other guild", 7)
    assert set(sanctions_store.get_sanction_types(1)) == {"warn", "ban"}
    assert set(sanctions_store.get_sanction_types(2)) == {"mute"}



def test_faq_store_add_remove_toggle_lifecycle(mongo_db, monkeypatch):
    import faq_store

    assert faq_store.get_faq(1) is None

    # Appends/removals must use Mongo atomic operators, not a stale read/replace.
    with monkeypatch.context() as patch:
        patch.setattr(
            faq_store,
            "get_faq",
            lambda guild_id: (_ for _ in ()).throw(AssertionError("unexpected read")),
        )
        faq_store.add_faq_entry(1, {"id": "abc", "keywords": ["help"], "response": "answer"})
        faq_store.add_faq_entry(1, {"id": "def", "keywords": ["rules"], "response": "rules answer"})
        assert faq_store.remove_faq_entry(1, "abc") is True
        assert faq_store.remove_faq_entry(1, "missing") is False

    doc = faq_store.get_faq(1)
    assert doc.get("enabled", False) is False
    assert doc["entries"] == [{"id": "def", "keywords": ["rules"], "response": "rules answer"}]
    faq_store.set_faq_enabled(1, True)
    faq_store.set_faq_enabled(2, False)
    assert faq_store.get_faq(1)["enabled"] is True
    assert faq_store.get_faq(2)["enabled"] is False



def test_faq_store_get_or_create_and_save_preserve_enabled(mongo_db):
    import faq_store

    doc = faq_store.get_or_create_faq(5)
    assert {key: doc[key] for key in ("guild_id", "enabled", "entries")} == {"guild_id": "5", "enabled": False, "entries": []}
    faq_store.set_faq_enabled(5, True)
    faq_store.save_faq_entries(5, [{"id": "x", "keywords": ["test"], "response": "answer"}])
    assert faq_store.get_faq(5)["enabled"] is True
    assert faq_store.get_faq(5)["entries"][0]["id"] == "x"
    assert mongo_db["faq"].count_documents({"guild_id": "5"}) == 1



def test_sanctions_store_submits_only_pending_appeals(mongo_db):
    sanctions_store.create_sanction_appeal(1, 7, "ban", 42, "Bob", "reason", "appeal-token")
    submitted_at = datetime.datetime.now(UTC)
    assert sanctions_store.submit_ban_appeal("appeal-token", "please review", submitted_at) is True
    doc = mongo_db["ban_appeals"].find_one({"token": "appeal-token"})
    assert doc["status"] == "submitted"
    assert doc["appeal_text"] == "please review"
    stored_at = doc["submitted_at"].replace(tzinfo=UTC)
    expected_at = submitted_at.replace(microsecond=(submitted_at.microsecond // 1000) * 1000)
    assert stored_at == expected_at
    assert sanctions_store.submit_ban_appeal("appeal-token", "duplicate", submitted_at) is False


def test_killswitch_store_token_lifecycle(mongo_db):
    import stores.killswitch_store as killswitch_store

    mongo_db["killswitch_tokens"].insert_one({"token": "one-time", "used": False, "attempts": 0, "expires_at": datetime.datetime.now(UTC) + datetime.timedelta(minutes=5)})
    assert killswitch_store.get_killswitch_token("one-time")["attempts"] == 0
    assert killswitch_store.increment_killswitch_attempts("one-time") == 1
    assert killswitch_store.mark_killswitch_token_used("one-time") is True
    assert killswitch_store.mark_killswitch_token_used("one-time") is False
    doc = killswitch_store.get_killswitch_token("one-time")
    assert doc["attempts"] == 1 and doc["used"] is True
    assert killswitch_store.get_killswitch_token("missing") is None


def test_killswitch_store_stops_attempts_at_limit(mongo_db):
    import stores.killswitch_store as killswitch_store

    mongo_db["killswitch_tokens"].insert_one({"token": "limited", "used": False, "attempts": 4, "expires_at": datetime.datetime.now(UTC) + datetime.timedelta(minutes=5)})
    assert killswitch_store.increment_killswitch_attempts("limited") == 5
    assert killswitch_store.increment_killswitch_attempts("limited") is None
    assert killswitch_store.mark_killswitch_token_used("limited") is False


@pytest.mark.parametrize("operation", ["increment_killswitch_attempts", "mark_killswitch_token_used"])
@pytest.mark.parametrize("attempts", [-1, -100])
def test_killswitch_store_rejects_negative_attempt_counters(mongo_db, operation, attempts):
    from stores import killswitch_store

    mongo_db["killswitch_tokens"].insert_one({
        "token": f"corrupt-{attempts}",
        "used": False,
        "attempts": attempts,
        "expires_at": datetime.datetime.now(UTC) + datetime.timedelta(minutes=5),
    })

    result = getattr(killswitch_store, operation)(f"corrupt-{attempts}")
    assert result is (None if operation == "increment_killswitch_attempts" else False)
    record = killswitch_store.get_killswitch_token(f"corrupt-{attempts}")
    assert record["attempts"] == attempts
    assert record["used"] is False

 
 
@pytest.mark.parametrize("operation", ["increment_killswitch_attempts", "mark_killswitch_token_used"])
@pytest.mark.parametrize("attempts", [1.5, 2.75, "1", True, None])
def test_killswitch_store_rejects_non_integer_attempt_counters(mongo_db, operation, attempts):
    from stores import killswitch_store

    token = f"malformed-{operation}-{attempts!r}"
    mongo_db["killswitch_tokens"].insert_one({
        "token": token,
        "used": False,
        "attempts": attempts,
        "expires_at": datetime.datetime.now(UTC) + datetime.timedelta(minutes=5),
    })

    result = getattr(killswitch_store, operation)(token)
    assert result is (None if operation == "increment_killswitch_attempts" else False)
    record = killswitch_store.get_killswitch_token(token)
    assert record["attempts"] == attempts
    assert record["used"] is False


def test_killswitch_store_rejects_expired_tokens_atomically(mongo_db):
    import stores.killswitch_store as killswitch_store

    mongo_db["killswitch_tokens"].insert_one({
        "token": "expired",
        "used": False,
        "attempts": 0,
        "expires_at": datetime.datetime.now(UTC) - datetime.timedelta(seconds=1),
    })

    assert killswitch_store.increment_killswitch_attempts("expired") is None
    assert killswitch_store.mark_killswitch_token_used("expired") is False
    record = killswitch_store.get_killswitch_token("expired")
    assert record["attempts"] == 0
    assert record["used"] is False


# ------------------------------------------------ persistence helpers extracted from main.py

def test_sticky_store_lifecycle(mongo_db):
    from stores import sticky_store

    posted_at = datetime.datetime(2026, 11, 27, tzinfo=UTC)
    sticky_store.set_sticky_message(1, 100, "Rules")
    sticky = sticky_store.get_sticky_message(100)
    assert sticky["guild_id"] == "1"
    assert sticky["content"] == "Rules"
    assert sticky["last_message_id"] is None

    sticky_store.mark_sticky_message_posted(100, 999, posted_at)
    sticky = sticky_store.get_sticky_message(100)
    assert sticky["last_message_id"] == "999"
    assert sticky["last_reposted_at"] == posted_at.replace(tzinfo=None)

    sticky_store.remove_sticky_message(100)
    assert sticky_store.get_sticky_message(100) is None


def test_reaction_role_store_lifecycle(mongo_db):
    from stores import reaction_roles_store

    reaction_roles_store.save_reaction_role(1, 200, 300, "⭐", 400, 500)
    mapping = reaction_roles_store.get_reaction_role(1, 200, "⭐")
    assert mapping["channel_id"] == "300"
    assert mapping["role_id"] == "400"
    assert mapping["creator_id"] == "500"
    assert reaction_roles_store.get_reaction_role(2, 200, "⭐") is None

    reaction_roles_store.delete_reaction_roles(1, 200)
    assert reaction_roles_store.get_reaction_role(1, 200, "⭐") is None


def test_tempban_store_lifecycle_and_sanction_history(mongo_db):
    unban_at = datetime.datetime(2026, 11, 28, tzinfo=UTC)
    sanctions_store.save_tempban(1, 42, unban_at)
    active = sanctions_store.get_active_tempbans()
    assert len(active) == 1
    assert active[0]["unban_at"] == unban_at.replace(tzinfo=None)
    streamed = list(sanctions_store.iter_active_tempbans())
    assert [row["_id"] for row in streamed] == [active[0]["_id"]]

    sanctions_store.remove_tempban(1, 42)
    assert sanctions_store.get_active_tempbans() == []

    first = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    core.col.sanctions.insert_one({
        "guild_id": "1", "user_id": "42", "type": "warn", "timestamp": first,
    })
    core.col.sanctions.insert_one({
        "guild_id": "1", "user_id": "42", "type": "ban",
        "timestamp": first + datetime.timedelta(seconds=1),
    })
    history = sanctions_store.get_sanction_history(1, 42)
    assert [entry["type"] for entry in history] == ["ban", "warn"]


# ------------------------------------------------ server backup persistence

def test_server_backup_store_lifecycle_and_retention(mongo_db):
    from stores import server_backup_store

    ids = []
    for minute in range(6):
        ids.append(server_backup_store.insert_server_backup({
            "guild_id": "1",
            "created_at": datetime.datetime(2026, 11, 27, 12, minute, tzinfo=UTC),
            "roles": [],
            "channels": [],
        }))

    backups = server_backup_store.list_server_backups(1)
    assert len(backups) == 5
    assert backups[0]["_id"] == ids[-1]
    assert backups[-1]["_id"] == ids[1]
    assert server_backup_store.get_server_backup(1, str(ids[-1]))["_id"] == ids[-1]
    assert server_backup_store.get_server_backup(2, str(ids[-1])) is None
    assert server_backup_store.get_server_backup(1, "not-an-object-id") is None


# ------------------------------------------------ guild cleanup persistence

def test_guild_cleanup_store_is_scoped_to_one_guild(mongo_db):
    from stores.guild_cleanup_store import cleanup_guild_data

    collection_names = ("config", "warns", "locked_channels", "sanctions", "reaction_roles", "notes")
    for name in collection_names:
        mongo_db[name].insert_one({"guild_id": "1", "sentinel": "remove"})
        mongo_db[name].insert_one({"guild_id": "2", "sentinel": "keep"})

    cleanup_guild_data(1)

    for name in collection_names:
        assert mongo_db[name].count_documents({"guild_id": "1"}) == 0
        assert mongo_db[name].count_documents({"guild_id": "2"}) == 1


# ------------------------------------------------ sanction and staff-note stores

def test_sanction_store_case_updates_and_queries(mongo_db):
    case_id = sanctions_store.log_sanction(1, 42, "warn", "original", 7)
    edited_at = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    sanctions_store.update_case_reason(1, case_id, "corrected", 8, "Moderator", edited_at)
    sanctions_store.add_case_followup_note(1, case_id, "Moderator", "Reviewed", edited_at)

    case = sanctions_store.get_case(1, case_id)
    assert case["reason"] == "corrected"
    assert case["edited"] is True
    assert case["edited_by"] == "8"
    assert case["followup_notes"][0]["text"] == "Reviewed"
    assert len(sanctions_store.list_guild_sanctions(1)) == 1
    assert [row["case_id"] for row in sanctions_store.iter_guild_sanctions(1)] == [case_id]
    assert len(sanctions_store.list_sanctions_since(1, edited_at.replace(tzinfo=None))) == 1


def test_sanction_store_deletes_user_moderation_data(mongo_db):
    sanctions_store.set_warns(1, 42, 3)
    sanctions_store.log_sanction(1, 42, "ban", "reason", 7)
    mongo_db["notes"].insert_one({"guild_id": "1", "user_id": "42", "text": "private"})
    sanctions_store.delete_user_moderation_data(1, 42)

    assert sanctions_store.get_warns(1, 42) == 0
    assert sanctions_store.get_sanction_history(1, 42) == []
    assert mongo_db["notes"].count_documents({"guild_id": "1", "user_id": "42"}) == 0


def test_notes_store_lifecycle(mongo_db):
    from stores import notes_store

    created_at = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    notes_store.add_member_note(1, 42, "Staff-only note", 7, created_at)
    notes = notes_store.get_member_notes(1, 42)
    assert len(notes) == 1
    assert notes[0]["text"] == "Staff-only note"
    assert notes[0]["moderator_id"] == "7"
    assert notes_store.get_member_notes(2, 42) == []


# ------------------------------------------------ scheduled task and quarantine stores

def test_scheduled_announcement_store_lifecycle(mongo_db):
    from stores import scheduled_tasks_store

    now = datetime.datetime(2026, 11, 27, 12, 0)
    due_id = scheduled_tasks_store.create_announcement(1, 10, "Hello", now, 7).inserted_id
    scheduled_tasks_store.create_announcement(1, 10, "Later", now + datetime.timedelta(hours=1), 7)
    due = scheduled_tasks_store.get_due_announcements(now)
    assert len(due) == 1
    assert due[0]["_id"] == due_id
    scheduled_tasks_store.mark_announcement_sent(due_id)
    assert scheduled_tasks_store.get_due_announcements(now) == []


def test_reminder_store_lifecycle_and_global_user_reminder(mongo_db):
    from stores import scheduled_tasks_store

    now = datetime.datetime(2026, 11, 27, 12, 0)
    reminder_id = scheduled_tasks_store.create_reminder(42, None, "Check this", now, now).inserted_id
    assert scheduled_tasks_store.get_due_reminders(now)[0]["_id"] == reminder_id
    reminder = mongo_db["reminders"].find_one({"_id": reminder_id})
    assert reminder["guild_id"] is None
    assert reminder["user_id"] == "42"
    scheduled_tasks_store.mark_reminder_sent(reminder_id)
    assert scheduled_tasks_store.get_due_reminders(now) == []


def test_quarantine_store_lifecycle_and_reminder_flag(mongo_db):
    from stores import quarantine_store

    joined_at = datetime.datetime(2026, 11, 27, 12, 0)
    entry_id = quarantine_store.create_quarantine_entry(1, 42, 2, joined_at).inserted_id
    pending = list(quarantine_store.iter_pending_quarantine_reviews())
    assert len(pending) == 1
    assert pending[0]["user_id"] == "42"
    assert quarantine_store.get_pending_quarantine_reviews() == pending
    quarantine_store.mark_quarantine_reminded(entry_id)
    assert quarantine_store.get_pending_quarantine_reviews() == []


# ------------------------------------------------ role menu persistence

def test_role_menu_store_roundtrip(mongo_db):
    from stores import role_menu_store

    items = [{"label": "Updates", "role_id": 123}]
    role_menu_store.save_role_menu(1, 456, 789, items)
    menu = role_menu_store.get_role_menu(456)

    assert menu["guild_id"] == "1"
    assert menu["message_id"] == "456"
    assert menu["channel_id"] == "789"
    assert menu["items"] == items
    assert role_menu_store.get_role_menu(999) is None


# ------------------------------------------------ invite tracking persistence

def test_invite_tracking_store_records_queries_and_ranks(mongo_db):
    from stores import invite_tracking_store

    created_at = datetime.datetime(2026, 11, 27, 12, 0)
    invite_tracking_store.record_invite_use(1, 10, 100, "alpha", created_at)
    invite_tracking_store.record_invite_use(1, 10, 101, "alpha", created_at)
    invite_tracking_store.record_invite_use(1, 20, 102, "beta", created_at)
    invite_tracking_store.record_invite_use(2, 30, 200, "other-guild", created_at)

    member_invite = invite_tracking_store.get_invite_for_member(1, 100)
    assert member_invite["inviter_id"] == "10"
    assert member_invite["invite_code"] == "alpha"
    assert invite_tracking_store.get_invite_for_member(2, 100) is None

    leaderboard = invite_tracking_store.get_inviter_leaderboard(1, limit=1)
    assert leaderboard == [{"_id": "10", "count": 2}]


# ------------------------------------------------ global template persistence

def test_template_store_uses_global_shareable_codes(mongo_db):
    from stores import template_store

    assert template_store.template_code_exists("shared") is False
    template_store.create_template({
        "code": "shared",
        "created_guild_id": "1",
        "snapshot": {"features": ["tickets"]},
    })

    assert template_store.template_code_exists("shared") is True
    assert template_store.get_template_by_code("shared")["created_guild_id"] == "1"
    # Templates are globally addressable by code, not scoped to the importing guild.
    assert template_store.get_template_by_code("shared")["snapshot"] == {"features": ["tickets"]}
    assert template_store.get_template_by_code("missing") is None
    assert template_store.get_public_template_by_code("shared") is None

    template_store.create_template({
        "code": "public-share",
        "public": True,
        "created_guild_id": "2",
        "snapshot": {"features": ["tickets"]},
    })
    assert template_store.get_public_template_by_code("public-share")["created_guild_id"] == "2"
    assert template_store.get_public_template_by_code("missing") is None


def test_killswitch_store_creates_secure_expiring_token(mongo_db):
    from stores import killswitch_store

    token = killswitch_store.create_killswitch_token()
    record = killswitch_store.get_killswitch_token(token)

    assert isinstance(token, str)
    assert len(token) >= 40
    assert record["token"] == token
    assert record["used"] is False
    assert record["attempts"] == 0
    assert record["expires_at"] - record["created_at"] == datetime.timedelta(minutes=30)


def test_sanctions_store_submits_and_resolves_appeal(mongo_db):
    from stores import sanctions_store

    sanctions_store.create_sanction_appeal(1, 7, "ban", 42, "Member", "reason", "appeal-token")
    submitted_at = datetime.datetime(2026, 11, 27, 12, 0)
    assert sanctions_store.submit_ban_appeal("appeal-token", "Please review", submitted_at)
    submitted = sanctions_store.get_ban_appeal("appeal-token")
    assert submitted["status"] == "submitted"
    assert submitted["appeal_text"] == "Please review"
    assert submitted["submitted_at"] == submitted_at

    resolved_at = submitted_at + datetime.timedelta(minutes=1)
    assert sanctions_store.resolve_submitted_sanction_appeal("appeal-token", "accepted", resolved_at)
    resolved = sanctions_store.get_ban_appeal("appeal-token")
    assert resolved["status"] == "accepted"
    assert resolved["resolved_at"] == resolved_at

    with pytest.raises(ValueError):
        sanctions_store.resolve_submitted_sanction_appeal("appeal-token", "processing")


# ------------------------------------------------ per-guild bot lock persistence

def test_per_guild_locks_persist_and_restore_independently(mongo_db):
    config_store.add_locked_guild_id(101)
    config_store.add_locked_guild_id("202")
    config_store.add_locked_guild_id(101)  # $addToSet prevents duplicates

    assert config_store.get_locked_guild_ids() == {101, 202}
    config_store.remove_locked_guild_id(101)
    assert config_store.get_locked_guild_ids() == {202}
    assert mongo_db["bot_state"].find_one({"_id": "guild_locks"})["locked_guild_ids"] == ["202"]


def test_per_guild_lock_removal_clears_legacy_numeric_and_string_ids(mongo_db):
    mongo_db["bot_state"].insert_one({
        "_id": "guild_locks",
        "locked_guild_ids": [101, "101", "202"],
    })

    config_store.remove_locked_guild_id("101")

    stored = mongo_db["bot_state"].find_one({"_id": "guild_locks"})
    assert stored["locked_guild_ids"] == ["202"]
    assert config_store.get_locked_guild_ids() == {202}


def test_per_guild_lock_store_ignores_corrupt_ids(mongo_db):
    mongo_db["bot_state"].insert_one({
        "_id": "guild_locks",
        "locked_guild_ids": ["303", "not-a-guild", None, -1, "0"],
    })
    assert config_store.get_locked_guild_ids() == {303}


def test_per_guild_lock_store_rejects_non_positive_ids():
    with pytest.raises(ValueError):
        config_store.add_locked_guild_id(0)
    with pytest.raises(ValueError):
        config_store.remove_locked_guild_id(-1)

def test_latest_sanction_case_is_scoped_to_user_and_sanction_types(mongo_db):
    old = datetime.datetime(2026, 12, 1, tzinfo=UTC)
    newer = datetime.datetime(2026, 12, 2, tzinfo=UTC)
    core.col.sanctions.insert_many([
        {"guild_id": "1", "case_id": 10, "user_id": "42", "type": "ban", "timestamp": old},
        {"guild_id": "1", "case_id": 11, "user_id": "42", "type": "warn", "timestamp": newer},
        {"guild_id": "1", "case_id": 12, "user_id": "99", "type": "ban", "timestamp": newer},
        {"guild_id": "2", "case_id": 13, "user_id": "42", "type": "ban", "timestamp": newer},
    ])

    latest = sanctions_store.get_latest_sanction_case(1, 42, ("ban", "softban"))
    assert latest["case_id"] == 10

    core.col.sanctions.insert_one({
        "guild_id": "1", "case_id": 14, "user_id": "42",
        "type": "softban", "timestamp": newer,
    })
    latest = sanctions_store.get_latest_sanction_case(1, 42, ("ban", "softban"))
    assert latest["case_id"] == 14

def test_stale_ban_appeal_does_not_unban_a_newer_ban(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from services import moderation_actions

    lookup = Mock(return_value={"case_id": 22})
    monkeypatch.setattr(moderation_actions, "get_latest_sanction_case", lookup)
    guild = SimpleNamespace(id=123, unban=AsyncMock())

    result = asyncio.run(
        moderation_actions.reverse_sanction(guild, "ban", "456", 18)
    )

    assert "no automatic change" in result
    lookup.assert_called_once_with(123, "456", ("ban", "tempban", "softban"))
    guild.unban.assert_not_awaited()


def test_matching_ban_appeal_reverses_only_its_current_case(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from services import moderation_actions

    monkeypatch.setattr(
        moderation_actions,
        "get_latest_sanction_case",
        lambda guild_id, user_id, sanction_types: {"case_id": 18},
    )
    guild = SimpleNamespace(id=123, unban=AsyncMock())

    result = asyncio.run(
        moderation_actions.reverse_sanction(guild, "ban", "456", 18)
    )

    assert result == "user unbanned"
    guild.unban.assert_awaited_once()




def test_matching_ban_appeal_treats_only_not_found_as_already_unbanned(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import discord
    from services import moderation_actions

    monkeypatch.setattr(
        moderation_actions,
        "get_latest_sanction_case",
        lambda guild_id, user_id, sanction_types: {"case_id": 18},
    )
    response = SimpleNamespace(status=404, reason="Not Found")
    guild = SimpleNamespace(
        id=123,
        unban=AsyncMock(side_effect=discord.NotFound(response, "Unknown Ban")),
    )

    result = asyncio.run(
        moderation_actions.reverse_sanction(guild, "ban", "456", 18)
    )

    assert result == "user was already not banned"


def test_matching_ban_appeal_propagates_forbidden_unban_error(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import discord
    from services import moderation_actions

    monkeypatch.setattr(
        moderation_actions,
        "get_latest_sanction_case",
        lambda guild_id, user_id, sanction_types: {"case_id": 18},
    )
    response = SimpleNamespace(status=403, reason="Forbidden")
    guild = SimpleNamespace(
        id=123,
        unban=AsyncMock(side_effect=discord.Forbidden(response, "Missing Permissions")),
    )

    with pytest.raises(discord.Forbidden):
        asyncio.run(
            moderation_actions.reverse_sanction(guild, "ban", "456", 18)
        )
