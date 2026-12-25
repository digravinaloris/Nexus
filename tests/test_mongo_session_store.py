"""Tests for the isolated MongoDB session persistence primitives."""

from datetime import datetime, timezone

import mongomock
import pytest

from nexus_runtime.session_store import (
    MongoSessionStore,
    SessionConflict,
    SessionStorageUnavailable,
)


def _document(session_hash="a" * 64, *, now=1000, revision=0):
    return {
        "session_hash": session_hash,
        "ciphertext": b"x" * 32,
        "nonce": b"n" * 12,
        "key_version": 1,
        "created_at": now - 10,
        "expires_at": now + 3600,
        "idle_expires_at": now + 900,
        "revision": revision,
        "revoked_at": None,
        # Keep the Mongo TTL cleanup date in the future; logical expiry is tested via expires_at.
        "purge_at": datetime(2100, 1, 1, tzinfo=timezone.utc),
    }


def test_store_resolves_database_lazily_after_runtime_initialization():
    state = {"database": None}
    store = MongoSessionStore(db_getter=lambda: state["database"])

    with pytest.raises(SessionStorageUnavailable):
        store.ensure_indexes()

    state["database"] = mongomock.MongoClient().db
    store.ensure_indexes()
    store.insert(_document())
    assert store.find_active("a" * 64, now=1000)["revision"] == 0


def test_indexes_enforce_unique_hash_and_ttl_cleanup():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    with pytest.raises(SessionConflict):
        store.insert(_document())

    indexes = database.web_sessions.index_information()
    assert indexes["uniq_web_session_hash"]["unique"] is True
    assert indexes["ttl_web_session_purge"]["expireAfterSeconds"] == 0


def test_insert_rejects_ttl_purge_before_absolute_expiry():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    document = _document()
    document["purge_at"] = datetime.fromtimestamp(2000, tz=timezone.utc)

    with pytest.raises(ValueError, match="purge_at cannot precede"):
        store.insert(document)


def test_find_active_checks_idle_and_absolute_expiration():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    assert store.find_active("a" * 64, now=1000) is not None
    assert store.find_active("a" * 64, now=1900) is None
    assert store.find_active("a" * 64, now=5000) is None




def test_find_active_never_treats_a_missing_revocation_field_as_active():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    document = _document()
    del document["revoked_at"]
    database.web_sessions.insert_one(document)

    assert store.find_active("a" * 64, now=1000) is None

def test_compare_and_swap_updates_only_expected_live_revision():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    revision = store.compare_and_swap(
        "a" * 64,
        expected_revision=0,
        expected_idle_expires_at=1900,
        updates={
            "ciphertext": b"y" * 32,
            "nonce": b"m" * 12,
            "idle_expires_at": 1950,
        },
        now=1000,
    )
    assert revision == 1
    assert store.find_active("a" * 64, now=1000)["revision"] == 1

    stale = store.compare_and_swap(
        "a" * 64,
        expected_revision=0,
        expected_idle_expires_at=1900,
        updates={"ciphertext": b"z" * 32},
        now=1000,
    )
    assert stale is None


def test_compare_and_swap_rejects_identity_and_unknown_field_changes():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    for updates in ({"session_hash": "b" * 64}, {"revoked_at": 1001}, {"unknown": 1}):
        with pytest.raises(ValueError):
            store.compare_and_swap(
                "a" * 64,
                expected_revision=0,
                expected_idle_expires_at=1900,
                updates=updates,
                now=1000,
            )


def test_compare_and_swap_cannot_change_absolute_expiry_or_ttl_purge_date_or_write_invalid_metadata():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    invalid_updates = (
        {"expires_at": 2000},
        {"purge_at": datetime(2100, 1, 1, tzinfo=timezone.utc)},
        {"ciphertext": b"short"},
        {"nonce": b"short"},
        {"key_version": True},
        {"aad_version": 4},
        {"idle_expires_at": True},
    )
    for updates in invalid_updates:
        with pytest.raises(ValueError):
            store.compare_and_swap(
                "a" * 64,
                expected_revision=0,
                expected_idle_expires_at=1900,
                updates=updates,
                now=1000,
            )

    # The sliding expiry cannot be extended beyond the document's absolute expiry.
    assert store.compare_and_swap(
        "a" * 64,
        expected_revision=0,
        expected_idle_expires_at=1900,
        updates={"idle_expires_at": 5000},
        now=1000,
    ) is None
    document = database.web_sessions.find_one({"session_hash": "a" * 64})
    assert document["expires_at"] == 4600
    assert document["idle_expires_at"] == 1900
    assert document["revision"] == 0


def test_revoke_is_atomic_and_stale_revision_cannot_revoke():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    store.insert(_document())

    revocation = {
        "ciphertext": b"r" * 32, "nonce": b"z" * 12,
        "key_version": 1, "aad_version": 3,
    }
    assert store.revoke("a" * 64, now=1000, updates=revocation, expected_revision=4) is False
    assert store.find_active("a" * 64, now=1000) is not None
    assert store.revoke("a" * 64, now=1000, updates=revocation, expected_revision=0) is True
    assert store.find_active("a" * 64, now=1000) is None
    assert store.revoke("a" * 64, now=1000, updates=revocation) is False


def test_malformed_documents_fail_closed():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    store.ensure_indexes()
    document = _document()
    document["nonce"] = b"short"
    database.web_sessions.insert_one(document)

    with pytest.raises(ValueError):
        store.find_active("a" * 64, now=1000)


def test_session_hash_must_be_canonical_lowercase_hex():
    database = mongomock.MongoClient().db
    store = MongoSessionStore(db_getter=lambda: database)
    invalid = _document(session_hash="A" * 64)

    with pytest.raises(ValueError):
        store.insert(invalid)
