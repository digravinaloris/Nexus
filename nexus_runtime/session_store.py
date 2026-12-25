"""Atomic MongoDB primitives for the future opaque Flask session backend.

This module deliberately does not install itself into Flask or change the
production session configuration. The database provider is resolved lazily:
the web server starts before Discord's on_ready() initializes MongoDB.
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Callable, Mapping

from pymongo.errors import DuplicateKeyError


class SessionStorageUnavailable(RuntimeError):
    """MongoDB could not safely complete a session operation."""


class SessionConflict(RuntimeError):
    """A session identifier already exists or a compare-and-swap lost."""


_ALLOWED_UPDATES = frozenset({
    "ciphertext",
    "nonce",
    "key_version",
    "aad_version",
    "idle_expires_at",
})


def _utc_datetime(timestamp: int) -> datetime:
    if type(timestamp) is not int or timestamp < 1:
        raise ValueError("timestamp must be a positive integer")
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


class MongoSessionStore:
    """Small, fail-closed persistence boundary with atomic revision checks.

    db_getter must return the already initialized PyMongo database. It is
    called for every operation rather than at construction time, so creating
    the Flask app before MongoDB is ready is safe.
    """

    def __init__(self, *, db_getter: Callable, collection_name: str = "web_sessions"):
        if not callable(db_getter):
            raise TypeError("db_getter must be callable")
        if not isinstance(collection_name, str) or not collection_name:
            raise ValueError("collection_name must be a non-empty string")
        self._db_getter = db_getter
        self._collection_name = collection_name

    def _collection(self):
        try:
            database = self._db_getter()
            if database is None:
                raise RuntimeError("MongoDB is not initialized")
            return database[self._collection_name]
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB session storage is unavailable"
            ) from exc

    def ensure_indexes(self) -> None:
        """Create uniqueness, lookup, and best-effort TTL cleanup indexes."""
        collection = self._collection()
        try:
            collection.create_index(
                [("session_hash", 1)],
                unique=True,
                name="uniq_web_session_hash",
            )
            collection.create_index(
                [("purge_at", 1)],
                expireAfterSeconds=0,
                name="ttl_web_session_purge",
            )
            collection.create_index(
                [("expires_at", 1), ("idle_expires_at", 1)],
                name="web_session_expiry",
            )
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB session indexes are unavailable"
            ) from exc

    @staticmethod
    def _validate_document(document: Mapping) -> dict:
        if not isinstance(document, Mapping):
            raise TypeError("session document must be a mapping")
        required = {
            "session_hash",
            "ciphertext",
            "nonce",
            "key_version",
            "created_at",
            "expires_at",
            "idle_expires_at",
            "revision",
            "revoked_at",
            "purge_at",
        }
        if not required.issubset(document):
            raise ValueError("session document is missing required fields")
        result = dict(document)
        if (
            not isinstance(result["session_hash"], str)
            or re.fullmatch(r"[0-9a-f]{64}", result["session_hash"]) is None
        ):
            raise ValueError("session_hash must be a canonical lowercase SHA-256 digest")
        if any(type(result[name]) is not int for name in (
            "key_version", "created_at", "expires_at", "idle_expires_at", "revision"
        )):
            raise ValueError("session metadata must use integer values")
        if "aad_version" in result and (
            type(result["aad_version"]) is not int or result["aad_version"] not in {1, 2, 3}
        ):
            raise ValueError("session AAD version is unsupported")
        if result["revoked_at"] is not None and (
            type(result["revoked_at"]) is not int or result["revoked_at"] < 1
        ):
            raise ValueError("revoked_at must be null or a positive integer timestamp")
        if (
            result["key_version"] < 1
            or result["created_at"] < 1
            or result["expires_at"] <= result["created_at"]
            or result["idle_expires_at"] <= result["created_at"]
            or result["idle_expires_at"] > result["expires_at"]
            or result["revision"] < 0
        ):
            raise ValueError("session metadata is inconsistent")
        if not isinstance(result["ciphertext"], bytes) or len(result["ciphertext"]) < 16:
            raise ValueError("ciphertext must contain an authenticated payload")
        if not isinstance(result["nonce"], bytes) or len(result["nonce"]) != 12:
            raise ValueError("AES-GCM nonce must be exactly 12 bytes")
        purge_at = result["purge_at"]
        if not isinstance(purge_at, datetime):
            raise ValueError("purge_at must be a datetime")
        # PyMongo returns naive UTC datetimes by default. Treat those as UTC,
        # while normalizing explicitly aware values before comparing them.
        if purge_at.tzinfo is None:
            purge_at = purge_at.replace(tzinfo=timezone.utc)
        else:
            purge_at = purge_at.astimezone(timezone.utc)
        if purge_at < _utc_datetime(result["expires_at"]):
            raise ValueError("purge_at cannot precede absolute session expiry")
        return result

    def insert(self, document: Mapping) -> None:
        """Insert a new session; never overwrite a colliding session digest."""
        validated = self._validate_document(document)
        try:
            self._collection().insert_one(validated)
        except DuplicateKeyError as exc:
            raise SessionConflict("session identifier already exists") from exc
        except SessionConflict:
            raise
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB could not create the session"
            ) from exc

    def find_active(self, session_hash: str, *, now: int) -> dict | None:
        """Return an unrevoked, non-expired session; expiry is checked on read."""
        if (
            not isinstance(session_hash, str)
            or re.fullmatch(r"[0-9a-f]{64}", session_hash) is None
        ):
            raise ValueError("session_hash must be a canonical lowercase SHA-256 digest")
        _utc_datetime(now)  # Validate the timestamp before querying MongoDB.
        try:
            document = self._collection().find_one({
                "session_hash": session_hash,
                "revoked_at": {"$eq": None, "$exists": True},
                "expires_at": {"$gt": now},
                "idle_expires_at": {"$gt": now},
            })
            if document is None:
                return None
            # Validate the security-relevant metadata before handing it to crypto.
            validated = self._validate_document(document)
            if validated["created_at"] > now:
                return None
            return validated
        except (TypeError, ValueError):
            raise
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB could not read the session"
            ) from exc

    def compare_and_swap(
        self,
        session_hash: str,
        *,
        expected_revision: int,
        expected_idle_expires_at: int,
        updates: Mapping,
        now: int,
    ) -> int | None:
        """Atomically update an exact live revision and return its new revision.

        None means another request changed, revoked, or expired the record.
        """
        if (
            not isinstance(session_hash, str)
            or re.fullmatch(r"[0-9a-f]{64}", session_hash) is None
        ):
            raise ValueError("session_hash must be a canonical lowercase SHA-256 digest")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        if type(expected_idle_expires_at) is not int or expected_idle_expires_at < 1:
            raise ValueError("expected idle expiry must be a positive integer")
        if type(now) is not int or now < 1:
            raise ValueError("now must be a positive integer")
        if not isinstance(updates, Mapping) or not updates:
            raise ValueError("updates must be a non-empty mapping")
        if set(updates) - _ALLOWED_UPDATES:
            raise ValueError("updates contain unsupported fields")
        if "revision" in updates or "session_hash" in updates or "revoked_at" in updates:
            raise ValueError("updates cannot change session identity or revision")
        if "ciphertext" in updates and (
            not isinstance(updates["ciphertext"], bytes) or len(updates["ciphertext"]) < 16
        ):
            raise ValueError("ciphertext must contain an authenticated payload")
        if "nonce" in updates and (
            not isinstance(updates["nonce"], bytes) or len(updates["nonce"]) != 12
        ):
            raise ValueError("AES-GCM nonce must be exactly 12 bytes")
        if "key_version" in updates and (
            type(updates["key_version"]) is not int or updates["key_version"] < 1
        ):
            raise ValueError("key_version must be a positive integer")
        if "aad_version" in updates and (
            type(updates["aad_version"]) is not int or updates["aad_version"] not in {1, 2, 3}
        ):
            raise ValueError("session AAD version is unsupported")
        if "idle_expires_at" in updates and (
            type(updates["idle_expires_at"]) is not int or updates["idle_expires_at"] <= now
        ):
            raise ValueError("idle expiry must be a future integer timestamp")

        query = {
            "session_hash": session_hash,
            "revoked_at": {"$eq": None, "$exists": True},
            "revision": expected_revision,
            "idle_expires_at": {"$eq": expected_idle_expires_at, "$gt": now},
            "expires_at": {"$gt": now},
        }
        if "idle_expires_at" in updates:
            # Sliding expiry may move, but it must never outlive the immutable
            # absolute expiry stored on the same document.
            query["$expr"] = {"$gte": ["$expires_at", updates["idle_expires_at"]]}

        try:
            result = self._collection().update_one(
                query,
                {"$set": dict(updates), "$inc": {"revision": 1}},
            )
            if result.matched_count != 1:
                return None
            return expected_revision + 1
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB could not update the session"
            ) from exc

    def revoke(
        self,
        session_hash: str,
        *,
        now: int,
        updates: Mapping,
        expected_revision: int | None = None,
    ) -> bool:
        """Atomically store AAD-v3 ciphertext bound to the revocation timestamp."""
        if (
            not isinstance(session_hash, str)
            or re.fullmatch(r"[0-9a-f]{64}", session_hash) is None
        ):
            raise ValueError("session_hash must be a canonical lowercase SHA-256 digest")
        if type(now) is not int or now < 1:
            raise ValueError("now must be a positive integer")
        if not isinstance(updates, Mapping) or set(updates) != {
            "ciphertext", "nonce", "key_version", "aad_version"
        }:
            raise ValueError("revocation requires a complete authenticated ciphertext update")
        if (
            not isinstance(updates["ciphertext"], bytes) or len(updates["ciphertext"]) < 16
            or not isinstance(updates["nonce"], bytes) or len(updates["nonce"]) != 12
            or type(updates["key_version"]) is not int or updates["key_version"] < 1
            or type(updates["aad_version"]) is not int or updates["aad_version"] != 3
        ):
            raise ValueError("revocation ciphertext metadata is invalid")
        query = {
            "session_hash": session_hash,
            "revoked_at": {"$eq": None, "$exists": True},
        }
        if expected_revision is not None:
            if type(expected_revision) is not int or expected_revision < 0:
                raise ValueError("expected_revision must be a non-negative integer")
            query["revision"] = expected_revision
        try:
            result = self._collection().update_one(
                query,
                {"$set": {
                    **dict(updates),
                    "revoked_at": now,
                    "purge_at": _utc_datetime(now + 86400),
                }},
            )
            return result.modified_count == 1
        except Exception as exc:
            raise SessionStorageUnavailable(
                "MongoDB could not revoke the session"
            ) from exc
