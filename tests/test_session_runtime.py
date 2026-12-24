"""Tests for the opt-in MongoDB session runtime factory."""

import base64
import json

import mongomock
import pytest

from nexus_runtime.session_runtime import (
    LazyIndexedMongoSessionStore,
    create_mongo_session_interface,
    optional_mongo_session_interface,
)
from nexus_runtime.session_store import SessionStorageUnavailable
from web.mongo_session_interface import MongoSessionInterface


KEY_V1 = b"a" * 32
KEY_V2 = b"b" * 32


def runtime_env(*, keyring=None, active="1", **overrides):
    values = {
        "NEXUS_SESSION_BACKEND": "mongodb",
        "NEXUS_SESSION_KEYRING_JSON": json.dumps(
            keyring or {"1": base64.b64encode(KEY_V1).decode("ascii")}
        ),
        "NEXUS_SESSION_ACTIVE_KEY_VERSION": active,
    }
    values.update(overrides)
    return values


def test_runtime_factory_is_lazy_and_does_not_connect_to_mongodb():
    calls = []

    def db_getter():
        calls.append("called")
        return mongomock.MongoClient().db

    interface = create_mongo_session_interface(
        db_getter=db_getter,
        environ=runtime_env(),
    )

    assert isinstance(interface, MongoSessionInterface)
    assert isinstance(interface.store, LazyIndexedMongoSessionStore)
    assert calls == []


def test_lazy_store_waits_for_mongo_and_creates_indexes_on_first_operation():
    state = {"database": None}

    def db_getter():
        if state["database"] is None:
            raise RuntimeError("MongoDB has not initialized")
        return state["database"]

    interface = create_mongo_session_interface(
        db_getter=db_getter,
        environ=runtime_env(),
    )

    with pytest.raises(SessionStorageUnavailable):
        interface.store.find_active("a" * 64, now=1_800_000_000)

    state["database"] = mongomock.MongoClient().discordbot
    assert interface.store.find_active("a" * 64, now=1_800_000_000) is None

    indexes = state["database"].web_sessions.index_information()
    assert indexes["uniq_web_session_hash"]["unique"] is True
    assert indexes["ttl_web_session_purge"]["expireAfterSeconds"] == 0
    assert "web_session_expiry" in indexes


def test_runtime_factory_supports_versioned_key_rotation_configuration():
    interface = create_mongo_session_interface(
        db_getter=lambda: mongomock.MongoClient().discordbot,
        environ=runtime_env(
            keyring={
                "1": base64.b64encode(KEY_V1).decode("ascii"),
                "2": base64.b64encode(KEY_V2).decode("ascii"),
            },
            active="2",
            NEXUS_SESSION_IDLE_TIMEOUT_SECONDS="900",
            NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS="43200",
        ),
    )

    assert interface.keyring == {1: KEY_V1, 2: KEY_V2}
    assert interface.active_key_version == 2
    assert interface.idle_timeout == 900
    assert interface.absolute_timeout == 43200


def test_optional_runtime_backend_is_disabled_by_default():
    calls = []

    def db_getter():
        calls.append("called")
        return None

    interface = optional_mongo_session_interface(
        backend="",
        db_getter=db_getter,
        environ={},
    )

    assert interface is None
    assert calls == []


def test_optional_runtime_backend_rejects_unknown_backend_without_fallback():
    with pytest.raises(RuntimeError, match="Unsupported NEXUS_SESSION_BACKEND"):
        optional_mongo_session_interface(
            backend="redis",
            db_getter=lambda: None,
            environ={},
        )


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({}, "NEXUS_SESSION_BACKEND"),
        (
            {"NEXUS_SESSION_BACKEND": "mongodb"},
            "NEXUS_SESSION_KEYRING_JSON",
        ),
        (
            runtime_env(keyring={"1": base64.b64encode(b"short").decode("ascii")}),
            "exactly 32 bytes",
        ),
        (
            runtime_env(active="2"),
            "not present in the keyring",
        ),
        (
            runtime_env(NEXUS_SESSION_IDLE_TIMEOUT_SECONDS="0"),
            "must be a positive integer",
        ),
        (
            runtime_env(
                NEXUS_SESSION_IDLE_TIMEOUT_SECONDS="900",
                NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS="300",
            ),
            "Invalid MongoDB session runtime configuration",
        ),
        (
            runtime_env(
                NEXUS_SESSION_KEYRING_JSON='{"1":"YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE=","1":"YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="}'
            ),
            "valid JSON",
        ),
    ],
)
def test_runtime_factory_rejects_invalid_configuration(environment, message):
    with pytest.raises(RuntimeError, match=message):
        create_mongo_session_interface(
            db_getter=lambda: mongomock.MongoClient().discordbot,
            environ=environment,
        )



def test_runtime_session_interface_passes_flask_server_side_session_gate():
    from web.app_factory import create_web_app

    calls = []

    def db_getter():
        calls.append("called")
        return mongomock.MongoClient().discordbot

    interface = create_mongo_session_interface(
        db_getter=db_getter,
        environ=runtime_env(),
    )
    app = create_web_app(
        config={"SECRET_KEY": "session-runtime-test-secret"},
        environ={},
        session_interface=interface,
        require_server_side_sessions=True,
    )

    assert app.session_interface is interface
    assert app.config["SESSION_COOKIE_NAME"] == "__Host-nexus_session"
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert calls == []
