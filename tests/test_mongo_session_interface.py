"""Security and lifecycle tests for the encrypted MongoDB Flask session adapter."""

import mongomock
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Flask, jsonify, session
from flask.json.tag import TaggedJSONSerializer

from nexus_runtime.session_store import MongoSessionStore
from web.mongo_session_interface import MongoSessionInterface


COOKIE = "__Host-nexus_session"
KEY_V1 = b"a" * 32
KEY_V2 = b"b" * 32


class Clock:
    def __init__(self, value=1_800_000_000):
        self.value = value

    def __call__(self):
        return self.value


def make_app(*, database=None, clock=None, keyring=None, active=1, max_payload_bytes=16 * 1024):
    database = database if database is not None else mongomock.MongoClient().db
    clock = clock or Clock()
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    interface = MongoSessionInterface(
        store=store,
        keyring=keyring or {1: KEY_V1},
        active_key_version=active,
        idle_timeout=300,
        absolute_timeout=3600,
        max_payload_bytes=max_payload_bytes,
        clock=clock,
    )
    app = Flask(__name__)
    app.secret_key = "test-only-flask-secret"
    app.config.update(
        SESSION_COOKIE_NAME=COOKIE,
        SESSION_COOKIE_DOMAIN=None,
        SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.session_interface = interface

    @app.get("/set")
    def set_session():
        session["access_token"] = "private-access-token"
        session["oauth_state"] = "state-value"
        session["oauth_state_created_at"] = clock.value
        session["oauth_code_verifier"] = "verifier-value"
        return jsonify({"ok": True})

    @app.get("/read")
    def read_session():
        return jsonify({
            "access_token": session.get("access_token"),
            "oauth_state": session.get("oauth_state"),
        })

    @app.get("/oversized")
    def oversized_session():
        session["large"] = "x" * (interface.max_payload_bytes + 1)
        return jsonify({"ok": True})

    @app.get("/clear")
    def clear_session():
        session.clear()
        return jsonify({"ok": True})

    return app, database, interface, clock


def https_client(app):
    return app.test_client()


def cookie_value(client):
    cookie = client.get_cookie(COOKIE, domain="localhost")
    return cookie.value if cookie else None


def test_cookie_is_opaque_and_payload_is_encrypted():
    app, database, _interface, _clock = make_app()
    client = https_client(app)

    response = client.get("/set", base_url="https://localhost")
    assert response.status_code == 200
    sid = cookie_value(client)
    assert sid is not None
    assert len(sid) == 43
    assert "private-access-token" not in sid

    document = database.web_sessions.find_one({})
    assert document["session_hash"] != sid
    assert len(document["session_hash"]) == 64
    assert b"private-access-token" not in document["ciphertext"]
    assert b"state-value" not in document["ciphertext"]
    assert len(document["nonce"]) == 12
    assert document["key_version"] == 1
    assert document["aad_version"] == 3

    set_cookie = response.headers.get("Set-Cookie", "")
    assert "Secure" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie
    assert "Path=/" in set_cookie


def test_session_round_trips_through_mongodb():
    app, _database, _interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")

    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json() == {
        "access_token": "private-access-token",
        "oauth_state": "state-value",
    }


def test_invalid_cookie_is_cleared_without_creating_an_empty_record():
    app, database, _interface, _clock = make_app()
    client = https_client(app)
    client.set_cookie(COOKIE, "not-a-valid-session-id", domain="localhost")

    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json() == {"access_token": None, "oauth_state": None}
    assert database.web_sessions.count_documents({}) == 0
    assert "Max-Age=0" in response.headers.get("Set-Cookie", "")


@pytest.mark.parametrize(
    "field, mutate",
    [
        ("created_at", lambda value: value - 1),
        ("expires_at", lambda value: value + 1),
        ("idle_expires_at", lambda value: value + 1),
    ],
)
def test_authenticated_ciphertext_is_bound_to_all_lifecycle_metadata(field, mutate):
    app, database, _interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")

    document = database.web_sessions.find_one({})
    database.web_sessions.update_one(
        {"_id": document["_id"]},
        {"$set": {field: mutate(document[field])}},
    )

    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 503


def test_legacy_v1_session_is_read_and_upgraded_to_v3():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    document = database.web_sessions.find_one({})
    sid = cookie_value(client)

    nonce = b"\x01" * 12
    plaintext = TaggedJSONSerializer().dumps({
        "access_token": "private-access-token",
        "oauth_state": "state-value",
        "oauth_state_created_at": _clock.value,
        "oauth_code_verifier": "verifier-value",
    }).encode("utf-8")
    ciphertext = AESGCM(KEY_V1).encrypt(
        nonce,
        plaintext,
        interface._legacy_aad(
            document["session_hash"], document["key_version"], document["expires_at"]
        ),
    )
    database.web_sessions.update_one(
        {"_id": document["_id"]},
        {"$set": {"ciphertext": ciphertext, "nonce": nonce}, "$unset": {"aad_version": ""}},
    )

    client.set_cookie(COOKIE, sid, domain="localhost")
    response = client.get("/read", base_url="https://localhost")

    assert response.status_code == 200
    assert response.get_json()["access_token"] == "private-access-token"
    upgraded = database.web_sessions.find_one({"_id": document["_id"]})
    assert upgraded["aad_version"] == 3
    assert interface._decrypt(upgraded)["oauth_state"] == "state-value"




def test_legacy_v2_session_is_read_and_upgraded_to_v3():
    app, database, interface, clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    document = database.web_sessions.find_one({})
    sid = cookie_value(client)

    nonce = b"\\x02" * 12
    plaintext = TaggedJSONSerializer().dumps({
        "access_token": "private-access-token",
        "oauth_state": "state-value",
        "oauth_state_created_at": clock.value,
        "oauth_code_verifier": "verifier-value",
    }).encode("utf-8")
    ciphertext = AESGCM(KEY_V1).encrypt(
        nonce,
        plaintext,
        interface._aad(
            document["session_hash"], document["key_version"],
            document["created_at"], document["expires_at"], document["idle_expires_at"],
        ),
    )
    database.web_sessions.update_one(
        {"_id": document["_id"]},
        {"$set": {"ciphertext": ciphertext, "nonce": nonce, "aad_version": 2}},
    )

    client.set_cookie(COOKIE, sid, domain="localhost")
    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json()["access_token"] == "private-access-token"
    upgraded = database.web_sessions.find_one({"_id": document["_id"]})
    assert upgraded["aad_version"] == 3
    assert interface._decrypt(upgraded)["oauth_state"] == "state-value"

def test_key_rotation_reads_old_key_and_reencrypts_with_active_key():
    app, database, _old_interface, clock = make_app()
    old_client = https_client(app)
    old_client.get("/set", base_url="https://localhost")
    sid = cookie_value(old_client)
    assert database.web_sessions.find_one({})["key_version"] == 1

    new_app, _same_database, _new_interface, _ = make_app(
        database=database,
        clock=clock,
        keyring={1: KEY_V1, 2: KEY_V2},
        active=2,
    )
    new_client = https_client(new_app)
    new_client.set_cookie(COOKIE, sid, domain="localhost")
    response = new_client.get("/read", base_url="https://localhost")

    assert response.status_code == 200
    assert response.get_json()["access_token"] == "private-access-token"
    document = database.web_sessions.find_one({})
    assert document["key_version"] == 2


def test_missing_historical_key_fails_closed():
    app, database, _interface, clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    sid = cookie_value(client)

    new_app, _db, _new_interface, _ = make_app(
        database=database,
        clock=clock,
        keyring={2: KEY_V2},
        active=2,
    )
    new_client = https_client(new_app)
    new_client.set_cookie(COOKIE, sid, domain="localhost")
    assert new_client.get("/read", base_url="https://localhost").status_code == 503


def test_concurrent_oauth_callback_consumes_state_only_once():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    sid = cookie_value(client)

    with app.test_request_context(
        "/callback",
        base_url="https://localhost",
        headers={"Cookie": f"{COOKIE}={sid}"},
    ):
        first = interface.open_session(app, __import__("flask").request)
    with app.test_request_context(
        "/callback",
        base_url="https://localhost",
        headers={"Cookie": f"{COOKIE}={sid}"},
    ):
        second = interface.open_session(app, __import__("flask").request)

    assert interface.consume_oauth_state(first, "state-value") is True
    assert interface.consume_oauth_state(second, "state-value") is False
    assert second.suppress_save is True
    assert database.web_sessions.count_documents({"revoked_at": None}) == 1

    active = database.web_sessions.find_one({"revoked_at": None})
    payload = interface._decrypt(active)
    assert "oauth_state" not in payload
    assert "oauth_code_verifier" not in payload


def test_rotation_revokes_old_id_before_issuing_new_id():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    old_sid = cookie_value(client)
    old_hash = interface._hash_sid(old_sid)

    with app.test_request_context(
        "/callback",
        base_url="https://localhost",
        headers={"Cookie": f"{COOKIE}={old_sid}"},
    ):
        current = interface.open_session(app, __import__("flask").request)
        current.clear()
        current["access_token"] = "new-authenticated-token"
        interface.rotate_session(current)

    assert database.web_sessions.find_one({"session_hash": old_hash})["revoked_at"]
    active = database.web_sessions.find_one({"revoked_at": None})
    assert active is not None
    assert active["session_hash"] != old_hash
    assert interface._decrypt(active)["access_token"] == "new-authenticated-token"


def test_logout_revokes_record_and_clears_cookie():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    sid = cookie_value(client)
    session_hash = interface._hash_sid(sid)

    response = client.get("/clear", base_url="https://localhost")
    assert response.status_code == 200
    assert database.web_sessions.find_one({"session_hash": session_hash})["revoked_at"]
    assert cookie_value(client) is None


def test_idle_timeout_expires_session_and_absolute_expiry_is_not_extended():
    app, database, interface, clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    document = database.web_sessions.find_one({})
    absolute_expiry = document["expires_at"]

    clock.value += 200
    client.get("/read", base_url="https://localhost")
    refreshed = database.web_sessions.find_one({})
    assert refreshed["idle_expires_at"] > document["idle_expires_at"]
    assert refreshed["expires_at"] == absolute_expiry

    clock.value = absolute_expiry + 1
    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json()["access_token"] is None
    assert cookie_value(client) is None
    assert database.web_sessions.find_one({})["expires_at"] <= clock.value


@pytest.mark.parametrize(
    "kwargs",
    [
        {"keyring": {1: b"short"}},
        {"keyring": {True: KEY_V1}},
        {"keyring": {1: KEY_V1}, "active": 2},
    ],
)
def test_invalid_key_configuration_is_rejected(kwargs):
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    with pytest.raises(ValueError):
        MongoSessionInterface(
            store=store,
            keyring=kwargs.get("keyring", {1: KEY_V1}),
            active_key_version=kwargs.get("active", 1),
        )



def test_storage_outage_blocks_route_before_authenticated_logic_runs():
    app, _database, interface, _clock = make_app()
    client = https_client(app)
    side_effects = []

    @app.get("/guarded")
    def guarded():
        session.get("access_token")
        side_effects.append("executed")
        return jsonify({"ok": True})

    client.get("/set", base_url="https://localhost")

    def unavailable_database():
        raise RuntimeError("MongoDB is unavailable")

    interface.store._db_getter = unavailable_database
    response = client.get("/guarded", base_url="https://localhost")

    assert response.status_code == 503
    assert side_effects == []



def test_oversized_session_payload_is_rejected_before_insert():
    app, database, _interface, _clock = make_app()
    client = https_client(app)

    response = client.get("/oversized", base_url="https://localhost")

    assert response.status_code == 503
    assert database.web_sessions.count_documents({}) == 0
    assert cookie_value(client) is None


def test_oversized_stored_ciphertext_fails_closed_before_decryption():
    app, database, _interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    document = database.web_sessions.find_one({})
    database.web_sessions.update_one(
        {"_id": document["_id"]},
        {"$set": {"ciphertext": b"x" * (16 * 1024 + 17)}},
    )

    response = client.get("/read", base_url="https://localhost")

    assert response.status_code == 503


def test_session_payload_limit_configuration_is_bounded():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)

    for value in (True, 0, 1023, 1024 * 1024 + 1):
        with pytest.raises(ValueError, match="max_payload_bytes"):
            MongoSessionInterface(
                store=store,
                keyring={1: KEY_V1},
                active_key_version=1,
                max_payload_bytes=value,
            )


def test_host_cookie_security_attributes_are_not_overridable_by_app_config():
    app, _database, _interface, _clock = make_app()
    app.config.update(
        SESSION_COOKIE_NAME="session",
        SESSION_COOKIE_DOMAIN="example.com",
        SESSION_COOKIE_PATH="/subpath",
        SESSION_COOKIE_SECURE=False,
        SESSION_COOKIE_HTTPONLY=False,
        SESSION_COOKIE_SAMESITE=None,
    )
    client = https_client(app)

    response = client.get("/set", base_url="https://localhost")
    header = response.headers.get("Set-Cookie", "")

    assert header.startswith(f"{COOKIE}=")
    assert "Secure" in header
    assert "HttpOnly" in header
    assert "SameSite=Lax" in header
    assert "Path=/" in header
    assert "Domain=" not in header


def test_revoked_session_cannot_be_resurrected_by_resetting_revoked_at():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    sid = cookie_value(client)
    session_hash = interface._hash_sid(sid)

    assert client.get("/clear", base_url="https://localhost").status_code == 200
    revoked = database.web_sessions.find_one({"session_hash": session_hash})
    assert revoked["aad_version"] == 3
    assert revoked["revoked_at"] is not None

    database.web_sessions.update_one(
        {"_id": revoked["_id"]}, {"$set": {"revoked_at": None}}
    )
    client.set_cookie(COOKIE, sid, domain="localhost")
    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 503


def test_revoked_session_with_removed_revocation_field_is_never_loaded():
    app, database, interface, _clock = make_app()
    client = https_client(app)
    client.get("/set", base_url="https://localhost")
    sid = cookie_value(client)
    session_hash = interface._hash_sid(sid)

    client.get("/clear", base_url="https://localhost")
    database.web_sessions.update_one(
        {"session_hash": session_hash}, {"$unset": {"revoked_at": ""}}
    )
    client.set_cookie(COOKIE, sid, domain="localhost")
    response = client.get("/read", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json()["access_token"] is None

