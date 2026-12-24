"""Encrypted, opaque-cookie Flask sessions backed by MongoDB.

This adapter is intentionally opt-in. Runtime wiring and rollout are handled
separately after the adapter has been reviewed and exercised in staging.
"""

from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
import os
import re
import secrets
import time
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask.sessions import SessionInterface, SessionMixin
from flask.json.tag import TaggedJSONSerializer
from werkzeug.datastructures import CallbackDict
from werkzeug.exceptions import ServiceUnavailable

from nexus_runtime.session_store import (
    MongoSessionStore,
    SessionConflict,
    SessionStorageUnavailable,
)


_COOKIE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_SESSION_SERIALIZER = TaggedJSONSerializer()
_NONCE_SIZE = 12


class MongoServerSideSession(CallbackDict, SessionMixin):
    """Mutable Flask session carrying only server-side lifecycle metadata."""

    def __init__(
        self,
        initial=None,
        *,
        sid=None,
        revision=0,
        created_at=None,
        expires_at=None,
        idle_expires_at=None,
        new=False,
        invalid_cookie=False,
        storage_error=False,
    ):
        def on_update(_self):
            _self.modified = True

        super().__init__(initial or (), on_update)
        self.sid = sid
        self.revision = revision
        self.created_at = created_at
        self.expires_at = expires_at
        self.idle_expires_at = idle_expires_at
        self.new = new
        self.invalid_cookie = invalid_cookie
        self.suppress_save = False
        self.storage_error = storage_error
        self.modified = False

    @property
    def permanent(self):
        # Permanent-session refresh is an interface behavior, not payload data.
        return True

    @permanent.setter
    def permanent(self, _value):
        pass


class MongoSessionInterface(SessionInterface):
    """Flask SessionInterface using opaque IDs and AES-GCM encrypted payloads.

    Keys are supplied as {positive_version: exactly_32_bytes}. The active key
    encrypts every new or refreshed record; older configured keys remain
    available only to decrypt sessions created before key rotation.
    """

    nexus_server_side_sessions = True
    nexus_opaque_cookie_sessions = True
    nexus_encrypted_session_payloads = True

    def __init__(
        self,
        *,
        store: MongoSessionStore,
        keyring: Mapping[int, bytes],
        active_key_version: int,
        idle_timeout: int = 1800,
        absolute_timeout: int = 86400,
        clock=time.time,
    ):
        if not isinstance(store, MongoSessionStore):
            raise TypeError("store must be a MongoSessionStore")
        if not isinstance(keyring, Mapping) or not keyring:
            raise ValueError("keyring must contain at least one versioned key")
        normalized = {}
        for version, key in keyring.items():
            if type(version) is not int or version < 1:
                raise ValueError("session key versions must be positive integers")
            if not isinstance(key, bytes) or len(key) != 32:
                raise ValueError("every session encryption key must be exactly 32 bytes")
            normalized[version] = key
        if type(active_key_version) is not int or active_key_version not in normalized:
            raise ValueError("active session key version is not present in the keyring")
        if type(idle_timeout) is not int or not 60 <= idle_timeout <= 86400:
            raise ValueError("idle_timeout must be between 60 and 86400 seconds")
        if type(absolute_timeout) is not int or not 300 <= absolute_timeout <= 604800:
            raise ValueError("absolute_timeout must be between 300 and 604800 seconds")
        if idle_timeout > absolute_timeout:
            raise ValueError("idle_timeout cannot exceed absolute_timeout")
        if not callable(clock):
            raise TypeError("clock must be callable")

        self.store = store
        self.keyring = normalized
        self.active_key_version = active_key_version
        self.idle_timeout = idle_timeout
        self.absolute_timeout = absolute_timeout
        self.clock = clock

    def _timestamp(self) -> int:
        try:
            value = self.clock()
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError
            result = int(value)
            if result < 1:
                raise ValueError
            return result
        except (TypeError, ValueError, OverflowError) as exc:
            raise ServiceUnavailable("Session clock is unavailable") from exc

    @staticmethod
    def _hash_sid(sid: str) -> str:
        return sha256(sid.encode("ascii")).hexdigest()

    @staticmethod
    def _new_sid() -> str:
        return secrets.token_urlsafe(32)

    @staticmethod
    def _aad(session_hash: str, key_version: int, expires_at: int) -> bytes:
        return (
            b"nexus-web-session:v1:"
            + bytes.fromhex(session_hash)
            + b":"
            + str(key_version).encode("ascii")
            + b":"
            + str(expires_at).encode("ascii")
        )

    def _encrypt(self, payload: Mapping, session_hash: str, expires_at: int):
        version = self.active_key_version
        nonce = os.urandom(_NONCE_SIZE)
        try:
            plaintext = _SESSION_SERIALIZER.dumps(dict(payload)).encode("utf-8")
            ciphertext = AESGCM(self.keyring[version]).encrypt(
                nonce, plaintext, self._aad(session_hash, version, expires_at)
            )
        except Exception as exc:
            raise ServiceUnavailable("Session payload could not be encrypted") from exc
        return ciphertext, nonce, version

    def _decrypt(self, document: Mapping) -> dict:
        version = document["key_version"]
        key = self.keyring.get(version)
        if key is None:
            raise ServiceUnavailable("Session encryption key version is unavailable")
        try:
            plaintext = AESGCM(key).decrypt(
                document["nonce"],
                document["ciphertext"],
                self._aad(
                    document["session_hash"],
                    version,
                    document["expires_at"],
                ),
            )
            payload = _SESSION_SERIALIZER.loads(plaintext.decode("utf-8"))
        except (InvalidTag, UnicodeDecodeError, TypeError, ValueError) as exc:
            raise ServiceUnavailable("Stored session payload is invalid") from exc
        if not isinstance(payload, dict):
            raise ServiceUnavailable("Stored session payload is invalid")
        return payload

    def _make_document(self, sid: str, payload: Mapping, now: int):
        session_hash = self._hash_sid(sid)
        expires_at = now + self.absolute_timeout
        idle_expires_at = min(now + self.idle_timeout, expires_at)
        ciphertext, nonce, version = self._encrypt(payload, session_hash, expires_at)
        return session_hash, {
            "session_hash": session_hash,
            "ciphertext": ciphertext,
            "nonce": nonce,
            "key_version": version,
            "created_at": now,
            "expires_at": expires_at,
            "idle_expires_at": idle_expires_at,
            "revision": 0,
            "revoked_at": None,
            "purge_at": datetime.fromtimestamp(expires_at, tz=timezone.utc),
        }

    def _storage(self, callback, *args, **kwargs):
        try:
            return callback(*args, **kwargs)
        except (SessionStorageUnavailable, SessionConflict):
            raise ServiceUnavailable("Session storage is temporarily unavailable")
        except ServiceUnavailable:
            raise
        except Exception as exc:
            raise ServiceUnavailable("Session storage is temporarily unavailable") from exc

    def open_session(self, app, request):
        cookie_name = app.config.get("SESSION_COOKIE_NAME", self.get_cookie_name(app))
        sid = request.cookies.get(cookie_name)
        if sid is None:
            return MongoServerSideSession(new=True)
        if not isinstance(sid, str) or _COOKIE_ID_RE.fullmatch(sid) is None:
            return MongoServerSideSession(new=True, invalid_cookie=True)

        session_hash = self._hash_sid(sid)
        now = self._timestamp()
        try:
            document = self._storage(self.store.find_active, session_hash, now=now)
            if document is None:
                return MongoServerSideSession(new=True, invalid_cookie=True)
            payload = self._decrypt(document)
        except ServiceUnavailable:
            # Do not raise while Flask is pushing the request context: Flask
            # would have no session object to save while finalizing the 503.
            return MongoServerSideSession(new=True, storage_error=True)
        return MongoServerSideSession(
            payload,
            sid=sid,
            revision=document["revision"],
            created_at=document["created_at"],
            expires_at=document["expires_at"],
            idle_expires_at=document["idle_expires_at"],
            new=False,
        )

    def _persist_new(self, session, now):
        sid = session.sid or self._new_sid()
        _session_hash, document = self._make_document(sid, session, now)
        self._storage(self.store.insert, document)
        session.sid = sid
        session.revision = 0
        session.created_at = document["created_at"]
        session.expires_at = document["expires_at"]
        session.idle_expires_at = document["idle_expires_at"]
        session.new = False
        session.invalid_cookie = False
        session.modified = False

    def _refresh_existing(self, session, now):
        session_hash = self._hash_sid(session.sid)
        idle_expires_at = min(now + self.idle_timeout, session.expires_at)
        ciphertext, nonce, version = self._encrypt(
            session, session_hash, session.expires_at
        )
        next_revision = self._storage(
            self.store.compare_and_swap,
            session_hash,
            expected_revision=session.revision,
            expected_idle_expires_at=session.idle_expires_at,
            updates={
                "ciphertext": ciphertext,
                "nonce": nonce,
                "key_version": version,
                "idle_expires_at": idle_expires_at,
                "purge_at": datetime.fromtimestamp(session.expires_at, tz=timezone.utc),
            },
            now=now,
        )
        if next_revision is None:
            raise ServiceUnavailable("Session changed concurrently; please sign in again")
        session.revision = next_revision
        session.idle_expires_at = idle_expires_at
        session.modified = False

    def save_session(self, app, session, response):
        # Flask may call save_session after open_session raised an HTTP error.
        # In that case the request context has no session object to persist.
        if session is None:
            return

        cookie_name = app.config.get("SESSION_COOKIE_NAME", self.get_cookie_name(app))
        domain = self.get_cookie_domain(app)
        path = self.get_cookie_path(app)
        secure = self.get_cookie_secure(app)
        httponly = self.get_cookie_httponly(app)
        samesite = self.get_cookie_samesite(app)

        if session.storage_error:
            response.status_code = 503
            response.set_data("Session storage is temporarily unavailable")
            response.content_type = "text/plain; charset=utf-8"
            return

        if session.suppress_save:
            # A competing OAuth callback may already have consumed this state.
            # Do not let the losing response revoke or overwrite the winner's ID.
            return

        if not session:
            if session.sid:
                self._storage(
                    self.store.revoke,
                    self._hash_sid(session.sid),
                    now=self._timestamp(),
                )
            if session.sid or session.invalid_cookie:
                response.delete_cookie(
                    cookie_name,
                    domain=domain,
                    path=path,
                    secure=secure,
                    httponly=httponly,
                    samesite=samesite,
                )
            return

        now = self._timestamp()
        if session.sid is None or session.new:
            self._persist_new(session, now)
        else:
            # Permanent sessions are refreshed on every response, giving the
            # idle timeout sliding semantics while preserving absolute expiry.
            self._refresh_existing(session, now)

        max_age = max(0, min(session.idle_expires_at, session.expires_at) - now)
        response.set_cookie(
            cookie_name,
            session.sid,
            max_age=max_age,
            expires=datetime.fromtimestamp(now + max_age, tz=timezone.utc),
            httponly=httponly,
            secure=secure,
            samesite=samesite,
            domain=domain,
            path=path,
        )

    def consume_oauth_state(self, session, expected_state: str) -> bool:
        """Atomically consume OAuth state and PKCE verifier using revision CAS."""
        if not session.sid or not isinstance(expected_state, str):
            return False
        current_state = session.get("oauth_state")
        if not isinstance(current_state, str) or not secrets.compare_digest(
            current_state, expected_state
        ):
            return False

        session.pop("oauth_state", None)
        session.pop("oauth_state_created_at", None)
        session.pop("oauth_code_verifier", None)
        now = self._timestamp()
        session_hash = self._hash_sid(session.sid)
        idle_expires_at = min(now + self.idle_timeout, session.expires_at)
        ciphertext, nonce, version = self._encrypt(
            session, session_hash, session.expires_at
        )
        next_revision = self._storage(
            self.store.compare_and_swap,
            session_hash,
            expected_revision=session.revision,
            expected_idle_expires_at=session.idle_expires_at,
            updates={
                "ciphertext": ciphertext,
                "nonce": nonce,
                "key_version": version,
                "idle_expires_at": idle_expires_at,
                "purge_at": datetime.fromtimestamp(session.expires_at, tz=timezone.utc),
            },
            now=now,
        )
        if next_revision is None:
            session.suppress_save = True
            session.modified = False
            return False
        session.revision = next_revision
        session.idle_expires_at = idle_expires_at
        session.modified = False
        return True

    def rotate_session(self, session):
        """Revoke the old opaque ID before inserting a fresh authenticated ID."""
        now = self._timestamp()
        old_sid = session.sid
        payload = dict(session)
        if old_sid:
            revoked = self._storage(
                self.store.revoke,
                self._hash_sid(old_sid),
                now=now,
                expected_revision=session.revision,
            )
            if not revoked:
                raise SessionConflict("session changed before rotation")
        new_sid = self._new_sid()
        session.sid = new_sid
        session.new = True
        session.revision = 0
        session.created_at = None
        session.expires_at = None
        session.idle_expires_at = None
        session.clear()
        session.update(payload)
        session.modified = True
        self._persist_new(session, now)

    def revoke_session(self, session):
        """Invalidate the current opaque ID at the storage layer."""
        if not session.sid:
            return False
        return self._storage(
            self.store.revoke,
            self._hash_sid(session.sid),
            now=self._timestamp(),
        )
