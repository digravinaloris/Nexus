"""Opt-in runtime construction for encrypted MongoDB-backed Flask sessions."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
import json
import re
from threading import Lock

from nexus_runtime.session_store import MongoSessionStore
from web.mongo_session_interface import MongoSessionInterface


class LazyIndexedMongoSessionStore(MongoSessionStore):
    """Create Mongo indexes on first use, after the bot initializes MongoDB."""

    def __init__(self, *, db_getter):
        super().__init__(db_getter=db_getter)
        self._indexes_ready = False
        self._index_lock = Lock()

    def _ensure_indexes(self):
        if self._indexes_ready:
            return
        with self._index_lock:
            if self._indexes_ready:
                return
            super().ensure_indexes()
            self._indexes_ready = True

    def ensure_indexes(self):
        self._ensure_indexes()

    def insert(self, document):
        self._ensure_indexes()
        return super().insert(document)

    def find_active(self, session_hash, *, now):
        self._ensure_indexes()
        return super().find_active(session_hash, now=now)

    def compare_and_swap(
        self,
        session_hash,
        *,
        expected_revision,
        expected_idle_expires_at,
        updates,
        now,
    ):
        self._ensure_indexes()
        return super().compare_and_swap(
            session_hash,
            expected_revision=expected_revision,
            expected_idle_expires_at=expected_idle_expires_at,
            updates=updates,
            now=now,
        )

    def revoke(self, session_hash, *, now, updates, expected_revision=None):
        self._ensure_indexes()
        return super().revoke(
            session_hash,
            now=now,
            updates=updates,
            expected_revision=expected_revision,
        )


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate keyring version")
        result[key] = value
    return result


def _parse_keyring(raw: str) -> dict[int, bytes]:
    if not isinstance(raw, str) or not raw.strip():
        raise RuntimeError("NEXUS_SESSION_KEYRING_JSON must be configured")
    try:
        values = json.loads(raw, object_pairs_hook=_unique_json_object)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("NEXUS_SESSION_KEYRING_JSON must be valid JSON") from exc
    if not isinstance(values, dict) or not values:
        raise RuntimeError("NEXUS_SESSION_KEYRING_JSON must be a non-empty object")

    keyring = {}
    for version_text, encoded_key in values.items():
        if not isinstance(version_text, str) or re.fullmatch(r"[1-9][0-9]{0,8}", version_text) is None:
            raise RuntimeError("Session keyring versions must be positive integer strings")
        if not isinstance(encoded_key, str) or not encoded_key:
            raise RuntimeError("Session keyring values must be base64 strings")
        try:
            key = base64.b64decode(encoded_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RuntimeError("Session keyring values must be valid base64") from exc
        if len(key) != 32:
            raise RuntimeError("Every MongoDB session key must decode to exactly 32 bytes")
        keyring[int(version_text)] = key
    return keyring


def _parse_positive_integer(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name, str(default))
    if not isinstance(raw, str) or re.fullmatch(r"[1-9][0-9]{0,8}", raw.strip()) is None:
        raise RuntimeError(f"{name} must be a positive integer")
    return int(raw.strip())


def create_mongo_session_interface(
    *,
    db_getter,
    environ: Mapping[str, str],
) -> MongoSessionInterface:
    """Build the production-capable adapter without resolving Mongo at startup.

    The caller controls opt-in. The database getter must resolve the runtime's
    already initialized database and raise while Mongo is not ready.
    """
    if not callable(db_getter):
        raise TypeError("db_getter must be callable")
    if not isinstance(environ, Mapping):
        raise TypeError("environ must be a mapping")

    backend = environ.get("NEXUS_SESSION_BACKEND", "").strip().lower()
    if backend != "mongodb":
        raise RuntimeError("NEXUS_SESSION_BACKEND must be set to 'mongodb'")

    keyring = _parse_keyring(environ.get("NEXUS_SESSION_KEYRING_JSON", ""))
    active_version = _parse_positive_integer(
        environ,
        "NEXUS_SESSION_ACTIVE_KEY_VERSION",
        1,
    )
    if active_version not in keyring:
        raise RuntimeError("NEXUS_SESSION_ACTIVE_KEY_VERSION is not present in the keyring")

    idle_timeout = _parse_positive_integer(
        environ,
        "NEXUS_SESSION_IDLE_TIMEOUT_SECONDS",
        1800,
    )
    absolute_timeout = _parse_positive_integer(
        environ,
        "NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS",
        86400,
    )

    store = LazyIndexedMongoSessionStore(db_getter=db_getter)
    try:
        return MongoSessionInterface(
            store=store,
            keyring=keyring,
            active_key_version=active_version,
            idle_timeout=idle_timeout,
            absolute_timeout=absolute_timeout,
        )
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Invalid MongoDB session runtime configuration") from exc


def optional_mongo_session_interface(
    *,
    backend: str,
    db_getter,
    environ: Mapping[str, str],
) -> MongoSessionInterface | None:
    """Return None by default; reject unknown backends instead of downgrading."""
    normalized = backend.strip().lower() if isinstance(backend, str) else ""
    if not normalized:
        return None
    if normalized != "mongodb":
        raise RuntimeError("Unsupported NEXUS_SESSION_BACKEND; expected 'mongodb'")
    return create_mongo_session_interface(
        db_getter=db_getter,
        environ={**environ, "NEXUS_SESSION_BACKEND": normalized},
    )
