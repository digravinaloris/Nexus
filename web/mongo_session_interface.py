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
_COOKIE_NAME = "__Host-nexus_session"
_SESSION_SERIALIZER = TaggedJSONSerializer()
_NONCE_SIZE = 12
_MAX_SESSION_PAYLOAD_BYTES = 16 * 1024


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

    def _ensure_available(self):
        if getattr(self, "storage_error", False):
            raise ServiceUnavailable("Session storage is temporarily unavailable")

    def __getitem__(self, key):
        self._ensure_available()
        return super().__getitem__(key)

    def __setitem__(self, key, value):
        self._ensure_available()
        return super().__setitem__(key, value)

    def __delitem__(self, key):
        self._ensure_available()
        return super().__delitem__(key)

    def __contains__(self, key):
        self._ensure_available()
        return super().__contains__(key)

    def __iter__(self):
        self._ensure_available()
        return super().__iter__()

    def __len__(self):
        self._ensure_available()
        return super().__len__()

    def get(self, key, default=None):
        self._ensure_available()
        return super().get(key, default)

    def pop(self, key, *default):
        self._ensure_available()
        return super().pop(key, *default)

    def popitem(self):
        self._ensure_available()
        return super().popitem()

    def clear(self):
        self._ensure_available()
        return super().clear()

    def update(self, *args, **kwargs):
        self._ensure_available()
        return super().update(*args, **kwargs)

    def setdefault(self, key, default=None):
        self._ensure_available()
        return super().setdefault(key, default)

    def keys(self):
        self._ensure_available()
        return super().keys()

    def values(self):
        self._ensure_available()
        return super().values()

    def items(self):
        self._ensure_available()
        return super().items()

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
        max_payload_bytes: int = _MAX_SESSION_PAYLOAD_BYTES,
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
        if type(max_payload_bytes) is not int or not 1024 <= max_payload_bytes <= 1024 * 1024:
            raise ValueError("max_payload_bytes must be between 1024 and 1048576")
        if not callable(clock):
            raise TypeError("clock must be callable")

        self.store = store
        self.keyring = normalized
        self.active_key_version = active_key_version
        self.idle_timeout = idle_timeout
        self.absolute_timeout = absolute_timeout
        self.max_payload_bytes = max_payload_bytes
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
    def _legacy_aad(session_hash: str, key_version: int, expires_at: int) -> bytes:
        """Authenticate the original v1 record format during staged migration."""
        return (
            b"nexus-web-session:v1:"
            + bytes.fromhex(session_hash)
            + b":"
            + str(key_version).encode("ascii")
            + b":"
            + str(expires_at).encode("ascii")
        )

    @staticmethod
    def _aad(
        session_hash: str,
        key_version: int,
        created_at: int,
        expires_at: int,
        idle_expires_at: int,
    ) -> bytes:
        """Bind all security-relevant session lifetime metadata to the payload."""
        return (
            b"nexus-web-session:v2:"
            + bytes.fromhex(session_hash)
            + b":"
            + str(key_version).encode("ascii")
            + b":"
            + str(created_at).encode("ascii")
            + b":"
            + str(expires_at).encode("ascii")
            + b":"
            + str(idle_expires_at).encode("ascii")
        )

    @staticmethod
    def _revocation_aad(
        session_hash: str,
        key_version: int,
        created_at: int,
        expires_at: int,
        idle_expires_at: int,
        revoked_at: int | None,
    ) -> bytes:
        """Authenticate the exact active/revoked state in AAD v3."""
        state = b"active" if revoked_at is None else str(revoked_at).encode("ascii")
        return (
            b"nexus-web-session:v3:"
            + bytes.fromhex(session_hash)
            + b":" + str(key_version).encode("ascii")
            + b":" + str(created_at).encode("ascii")
            + b":" + str(expires_at).encode("ascii")
            + b":" + str(idle_expires_at).encode("ascii")
            + b":" + state
        )

    def _encrypt(
        self,
        payload: Mapping,
        session_hash: str,
        created_at: int,
        expires_at: int,
        idle_expires_at: int,
        revoked_at: int | None = None,
    ):
        version = self.active_key_version
        nonce = os.urandom(_NONCE_SIZE)
        try:
            plaintext = _SESSION_SERIALIZER.dumps(dict(payload)).encode("utf-8")
            if len(plaintext) > self.max_payload_bytes:
                raise ValueError("session payload exceeds configured size limit")
            ciphertext = AESGCM(self.keyring[version]).encrypt(
                nonce,
                plaintext,
                self._revocation_aad(
                    session_hash, version, created_at, expires_at, idle_expires_at, revoked_at
                ),
            )
        except Exception as exc:
            raise ServiceUnavailable("Session payload could not be encrypted") from exc
        return ciphertext, nonce, version

    def _decrypt(self, document: Mapping) -> dict:
        try:
            ciphertext = document["ciphertext"]
            if not isinstance(ciphertext, bytes) or len(ciphertext) > self.max_payload_bytes + 16:
                raise ValueError("stored session ciphertext exceeds configured size limit")
            version = document["key_version"]
            key = self.keyring.get(version)
            if key is None:
                raise ValueError("unknown encryption key version")
            aad_version = document.get("aad_version", 1)
            if aad_version == 1:
                aad = self._legacy_aad(document["session_hash"], version, document["expires_at"])
            elif aad_version == 2:
                aad = self._aad(
                    document["session_hash"],
                    version,
                    document["created_at"],
                    document["expires_at"],
                    document["idle_expires_at"],
                )
            elif aad_version == 3:
                aad = self._revocation_aad(
                    document["session_hash"], version, document["created_at"],
                    document["expires_at"], document["idle_expires_at"],
                    document["revoked_at"],
                )
            else:
                raise ValueError("unknown session AAD version")
            plaintext = AESGCM(key).decrypt(document["nonce"], ciphertext, aad)
            if len(plaintext) > self.max_payload_bytes:
                raise ValueError("decrypted session payload exceeds configured size limit")
            payload = _SESSION_SERIALIZER.loads(plaintext.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("session payload is not an object")
            return payload
        except Exception as exc:
            raise ServiceUnavailable("Stored session payload is invalid") from exc

    def _make_document(self, sid: str, payload: Mapping, now: int):
        session_hash = self._hash_sid(sid)
        expires_at = now + self.absolute_timeout
        idle_expires_at = min(now + self.idle_timeout, expires_at)
        ciphertext, nonce, version = self._encrypt(
            payload, session_hash, now, expires_at, idle_expires_at
        )
        return session_hash, {
            "session_hash": session_hash,
            "ciphertext": ciphertext,
            "nonce": nonce,
            "key_version": version,
            "aad_version": 3,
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
        sid = request.cookies.get(_COOKIE_NAME)
        if sid is None:
            return MongoServerSideSession(new=True)
        if not isinstance(sid, str) or _COOKIE_ID_RE.fullmatch(sid) is None:
            return MongoServerSideSession(new=True, invalid_cookie=True)

        session_hash = self._hash_sid(sid)
        try:
            now = self._timestamp()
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
            session,
            session_hash,
            session.created_at,
            session.expires_at,
            idle_expires_at,
        )
        try:
            next_revision = self._storage(
                self.store.compare_and_swap,
                session_hash,
                expected_revision=session.revision,
                expected_idle_expires_at=session.idle_expires_at,
                updates={
                    "ciphertext": ciphertext,
                    "nonce": nonce,
                    "key_version": version,
                    "aad_version": 3,
                    "idle_expires_at": idle_expires_at,
                },
                now=now,
            )
        except ServiceUnavailable:
            session.suppress_save = True
            session.modified = False
            raise
        if next_revision is None:
            raise ServiceUnavailable("Session changed concurrently; please sign in again")
        session.revision = next_revision
        session.idle_expires_at = idle_expires_at
        session.modified = False

    def _revoke_record(self, sid: str, *, now: int, expected_revision: int | None = None) -> bool:
        """Re-encrypt the payload with its revocation timestamp before atomic revoke."""
        session_hash = self._hash_sid(sid)
        document = self._storage(self.store.find_active, session_hash, now=now)
        if document is None:
            return False
        if expected_revision is not None and document["revision"] != expected_revision:
            return False
        payload = self._decrypt(document)
        ciphertext, nonce, version = self._encrypt(
            payload,
            session_hash,
            document["created_at"],
            document["expires_at"],
            document["idle_expires_at"],
            revoked_at=now,
        )
        return self._storage(
            self.store.revoke,
            session_hash,
            now=now,
            expected_revision=document["revision"],
            updates={"ciphertext": ciphertext, "nonce": nonce,
                     "key_version": version, "aad_version": 3},
        )

    def save_session(self, app, session, response):
        # Flask may call save_session after open_session raised an HTTP error.
        # In that case the request context has no session object to persist.
        if session is None:
            return

        cookie_name = _COOKIE_NAME
        domain = None
        path = "/"
        secure = True
        httponly = True
        samesite = "Lax"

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
                try:
                    self._storage(
                        self._revoke_record,
                        session.sid,
                        now=self._timestamp(),
                        expected_revision=session.revision,
                    )
                except ServiceUnavailable:
                    response.status_code = 503
                    response.set_data("Session storage is temporarily unavailable")
                    response.content_type = "text/plain; charset=utf-8"
                    return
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

        try:
            now = self._timestamp()
            if session.sid is None or session.new:
                self._persist_new(session, now)
            else:
                # Permanent sessions are refreshed on every response, giving the
                # idle timeout sliding semantics while preserving absolute expiry.
                self._refresh_existing(session, now)
        except ServiceUnavailable:
            response.status_code = 503
            response.set_data("Session storage is temporarily unavailable")
            response.content_type = "text/plain; charset=utf-8"
            return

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
            session,
            session_hash,
            session.created_at,
            session.expires_at,
            idle_expires_at,
        )
        try:
            next_revision = self._storage(
                self.store.compare_and_swap,
                session_hash,
                expected_revision=session.revision,
                expected_idle_expires_at=session.idle_expires_at,
                updates={
                    "ciphertext": ciphertext,
                    "nonce": nonce,
                    "key_version": version,
                    "aad_version": 3,
                    "idle_expires_at": idle_expires_at,
                },
                now=now,
            )
        except ServiceUnavailable:
            session.suppress_save = True
            session.modified = False
            raise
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
        session.suppress_save = True
        try:
            now = self._timestamp()
            old_sid = session.sid
            payload = dict(session)
            if old_sid:
                revoked = self._storage(
                    self._revoke_record,
                    old_sid,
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
        except Exception:
            session.suppress_save = True
            raise
        session.suppress_save = False

    def revoke_session(self, session):
        """Invalidate the current opaque ID at the storage layer."""
        if not session.sid:
            return False
        try:
            return self._storage(
                self._revoke_record,
                session.sid,
                now=self._timestamp(),
                expected_revision=session.revision,
            )
        except ServiceUnavailable:
            session.suppress_save = True
            raise
