"""Flask server-side sessions backed by D1 for the isolated Worker spike.

This adapter is deliberately Worker-only: D1 and Web Crypto are injected by the
Worker entry point, so importing this module never touches bot/runtime modules.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from flask.sessions import CallbackDict, SessionInterface, SessionMixin

from crypto import aes_gcm_decrypt, aes_gcm_encrypt
from strict_json import strict_json_loads


_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_OAUTH_STATE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_OAUTH_STATE_MAX_AGE = 600
_OAUTH_STATE_FUTURE_SKEW = 30
_MAX_SESSION_BYTES = 16_384


def _decode_session_payload(plaintext):
    try:
        payload = strict_json_loads(plaintext.decode("utf-8"))
    except ValueError as exc:
        # Keep the session adapter's established error contract while sharing
        # the strict parser implementation with the rest of the Worker spike.
        message = str(exc)
        if message == "duplicate JSON object key":
            raise ValueError("duplicate session JSON key") from exc
        if message.startswith("non-standard JSON numeric constant: "):
            constant = message.partition(": ")[2]
            raise ValueError(f"non-finite session JSON constant: {constant}") from exc
        raise
    if not isinstance(payload, dict):
        raise ValueError("stored session payload is not an object")
    return payload


class SessionStorageUnavailable(RuntimeError):
    """A durable session operation failed; callers must return HTTP 503."""


class D1ServerSession(CallbackDict, SessionMixin):
    """Mutable Flask session carrying only server-side metadata in Python."""

    def __init__(
        self,
        initial=None,
        *,
        sid,
        new=False,
        invalid=False,
        unavailable=False,
        created_at=None,
        expires_at=None,
        revision=0,
        idle_expires_at=None,
    ):
        def on_update(_self):
            _self.modified = True

        self.sid = sid
        self.new = new
        self.modified = False
        self.invalid = invalid
        self.unavailable = unavailable
        self.created_at = created_at
        self.expires_at = expires_at
        self.revision = revision
        self.idle_expires_at = idle_expires_at
        super().__init__(initial or {}, on_update)


class D1SessionInterface(SessionInterface):
    """Opaque-cookie Flask sessions stored as AES-GCM ciphertext in D1."""

    session_class = D1ServerSession

    # Contract consumed by web.app_factory.create_cloudflare_web_app.
    nexus_server_side_sessions = True
    nexus_opaque_cookie_sessions = True
    nexus_encrypted_session_payloads = True

    def __init__(
        self,
        *,
        db_getter,
        awaiter,
        key_getter,
        active_key_version=2,
        idle_timeout=900,
        absolute_timeout=86400,
    ):
        for name, dependency in (
            ("db_getter", db_getter),
            ("awaiter", awaiter),
            ("key_getter", key_getter),
        ):
            if not callable(dependency):
                raise TypeError(f"{name} must be callable")

        if type(active_key_version) is not int or not 1 <= active_key_version <= 2_147_483_647:
            raise ValueError("active_key_version must be a positive 32-bit integer")
        if type(idle_timeout) is not int or not 1 <= idle_timeout <= 2_147_483_647:
            raise ValueError("idle_timeout must be a positive 32-bit integer")
        if type(absolute_timeout) is not int or not 1 <= absolute_timeout <= 2_147_483_647:
            raise ValueError("absolute_timeout must be a positive 32-bit integer")
        if absolute_timeout <= idle_timeout:
            raise ValueError("absolute_timeout must be greater than idle_timeout")

        self._db_getter = db_getter
        self._awaiter = awaiter
        self._key_getter = key_getter
        self.active_key_version = active_key_version
        self.idle_timeout = idle_timeout
        self.absolute_timeout = absolute_timeout

    @staticmethod
    def _digest(sid):
        return hashlib.sha256(sid.encode("ascii")).hexdigest()

    @staticmethod
    def _aad(session_hash, key_version, created_at, expires_at, idle_expires_at):
        return (
            f"nexus-flask-session:v{key_version}:{session_hash}:"
            f"{created_at}:{expires_at}:{idle_expires_at}"
        ).encode("ascii")

    @staticmethod
    def _revocation_aad(
        session_hash, key_version, created_at, expires_at, idle_expires_at, revoked_at
    ):
        """Authenticate revocation separately from the active-session AAD."""
        return (
            f"nexus-flask-session:revoked:v2:{key_version}:{session_hash}:"
            f"{created_at}:{expires_at}:{idle_expires_at}:{revoked_at}"
        ).encode("ascii")

    @staticmethod
    def _valid_oauth_state(value):
        """Accept only the canonical token_urlsafe(32) OAuth state format."""
        return isinstance(value, str) and _OAUTH_STATE_RE.fullmatch(value) is not None

    @staticmethod
    def _fresh_oauth_state_timestamp(value, *, now):
        """Match the production OAuth helper's 10-minute state lifetime."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        # Compare against bounded endpoints instead of converting arbitrary
        # integers to float; math.isfinite(10**1000), for example, overflows.
        return now - _OAUTH_STATE_MAX_AGE <= value <= now + _OAUTH_STATE_FUTURE_SKEW

    @staticmethod
    def _row_value(row, name):
        try:
            return row[name]
        except (KeyError, TypeError):
            return getattr(row, name)

    @classmethod
    def _row_integer(cls, row, name, *, minimum):
        """Read a SQLite integer without accepting strings, floats, or booleans."""
        value = cls._row_value(row, name)
        if type(value) is not int or value < minimum:
            raise ValueError(f"stored session {name} must be an integer >= {minimum}")
        return value

    @classmethod
    def _session_metadata(cls, row, *, now):
        created_at = cls._row_integer(row, "created_at", minimum=1)
        expires_at = cls._row_integer(row, "expires_at", minimum=1)
        idle_expires_at = cls._row_integer(row, "idle_expires_at", minimum=1)
        revision = cls._row_integer(row, "revision", minimum=0)
        if (
            created_at > now
            or expires_at <= created_at
            or expires_at <= now
            or idle_expires_at <= now
            or idle_expires_at > expires_at
        ):
            raise ValueError("stored session timestamps are inconsistent or expired")
        return created_at, expires_at, idle_expires_at, revision

    @classmethod
    def _row_hex(cls, row, name, *, minimum_bytes, maximum_bytes):
        """Read canonical lowercase hexadecimal data within its byte bounds."""
        value = cls._row_value(row, name)
        if not isinstance(value, str) or len(value) % 2:
            raise ValueError(f"stored session {name} must be an even-length hex string")
        if value != value.lower() or re.fullmatch(r"[0-9a-f]*", value) is None:
            raise ValueError(f"stored session {name} must use lowercase hexadecimal")
        byte_length = len(value) // 2
        if not minimum_bytes <= byte_length <= maximum_bytes:
            raise ValueError(f"stored session {name} has an invalid length")
        return bytes.fromhex(value)

    def _new_session(self, *, invalid=False, unavailable=False):
        now = int(time.time())
        return self.session_class(
            sid=secrets.token_urlsafe(32),
            new=True,
            invalid=invalid,
            unavailable=unavailable,
            created_at=now,
            expires_at=now + self.absolute_timeout,
            idle_expires_at=min(now + self.absolute_timeout, now + self.idle_timeout),
        )

    def _key_for_version(self, key_version):
        if type(key_version) is not int or not 1 <= key_version <= 2_147_483_647:
            raise ValueError("key_version must be a positive 32-bit integer")
        raw_key = self._key_getter(key_version)
        if type(raw_key) is not bytes or len(raw_key) != 32:
            raise ValueError("session encryption key must be exactly 32 bytes")
        return raw_key

    def validate_active_key(self):
        """Fail fast when the configured active encryption key is unavailable or malformed."""
        self._key_for_version(self.active_key_version)

    def _encrypt(
        self, sid, payload, *, created_at, expires_at, idle_expires_at, revoked_at=None
    ):
        if (
            type(created_at) is not int
            or created_at < 1
            or type(expires_at) is not int
            or expires_at <= created_at
            or type(idle_expires_at) is not int
            or idle_expires_at <= created_at
            or idle_expires_at > expires_at
            or (
                revoked_at is not None
                and (type(revoked_at) is not int or revoked_at < 1)
            )
        ):
            raise ValueError("session lifetime metadata is invalid")
        if created_at > int(time.time()):
            raise ValueError("session creation timestamp is in the future")
        session_hash = self._digest(sid)
        key_version = self.active_key_version
        nonce = secrets.token_bytes(12)
        plaintext = json.dumps(
            payload, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("utf-8")
        if len(plaintext) > _MAX_SESSION_BYTES:
            raise ValueError("session payload exceeds the configured limit")
        aad = (
            self._aad(session_hash, key_version, created_at, expires_at, idle_expires_at)
            if revoked_at is None
            else self._revocation_aad(
                session_hash, key_version, created_at, expires_at, idle_expires_at, revoked_at
            )
        )
        ciphertext = aes_gcm_encrypt(
            self._key_for_version(key_version), nonce, plaintext, aad
        )
        return session_hash, ciphertext.hex(), nonce.hex(), key_version

    def open_session(self, app, request):
        cookie_name = app.config.get("SESSION_COOKIE_NAME", "__Host-nexus_session")
        sid = request.cookies.get(cookie_name)
        if not sid:
            return self._new_session()
        if not isinstance(sid, str) or not _SESSION_ID_RE.fullmatch(sid):
            return self._new_session(invalid=True)

        now = int(time.time())
        session_hash = self._digest(sid)
        try:
            row = self._awaiter(
                self._db_getter()
                .prepare(
                    """
                    SELECT ciphertext_hex, nonce_hex, key_version,
                           created_at, expires_at, idle_expires_at, revision
                    FROM spike_flask_sessions
                    WHERE session_hash = ? AND revoked_at IS NULL
                      AND expires_at > ? AND idle_expires_at > ?
                    LIMIT 1
                    """
                )
                .bind(session_hash, now, now)
                .first()
            )
        except Exception:
            return self._new_session(unavailable=True)

        if row is None:
            return self._new_session(invalid=True)

        try:
            key_version = self._row_value(row, "key_version")
            key = self._key_for_version(key_version)
        except Exception:
            return self._new_session(unavailable=True)

        revision = None
        try:
            # Capture a valid revision first so cleanup can never revoke a row
            # that another request has already replaced.
            revision = self._row_integer(row, "revision", minimum=0)
            created_at, expires_at, old_idle_expires_at, _ = self._session_metadata(row, now=now)
            ciphertext = self._row_hex(
                row,
                "ciphertext_hex",
                minimum_bytes=18,
                maximum_bytes=_MAX_SESSION_BYTES + 16,
            )
            nonce = self._row_hex(
                row, "nonce_hex", minimum_bytes=12, maximum_bytes=12
            )
            plaintext = aes_gcm_decrypt(
                key,
                nonce,
                ciphertext,
                self._aad(session_hash, key_version, created_at, expires_at, old_idle_expires_at),
            )
            if len(plaintext) > _MAX_SESSION_BYTES:
                raise ValueError("stored session payload exceeds the configured limit")
            payload = _decode_session_payload(plaintext)
        except Exception:
            # Corrupt or unauthenticated records are never treated as sessions.
            # Revoke only the exact revision we inspected; a concurrent valid
            # refresh must not be invalidated by this stale read.
            if revision is None:
                return self._new_session(invalid=True)
            try:
                self._awaiter(
                    self._db_getter()
                    .prepare(
                        """
                        UPDATE spike_flask_sessions SET revoked_at = ?
                        WHERE session_hash = ? AND revoked_at IS NULL AND revision = ?
                        """
                    )
                    .bind(now, session_hash, revision)
                    .run()
                )
            except Exception:
                return self._new_session(unavailable=True)
            return self._new_session(invalid=True)

        # Authenticate the stored idle deadline before extending it. Re-encrypt
        # with the new deadline, then compare-and-swap the exact row version.
        next_idle_expires_at = min(expires_at, now + self.idle_timeout)
        try:
            _, ciphertext_hex, nonce_hex, next_key_version = self._encrypt(
                sid, payload, created_at=created_at, expires_at=expires_at,
                idle_expires_at=next_idle_expires_at,
            )
            updated = self._awaiter(
                self._db_getter()
                .prepare(
                    """
                    UPDATE spike_flask_sessions
                    SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                        idle_expires_at = ?, revision = revision + 1
                    WHERE session_hash = ? AND revoked_at IS NULL
                      AND revision = ? AND idle_expires_at = ?
                      AND expires_at > ? AND idle_expires_at > ?
                    RETURNING revision
                    """
                )
                .bind(
                    ciphertext_hex, nonce_hex, next_key_version,
                    next_idle_expires_at, session_hash, revision,
                    old_idle_expires_at, now, now,
                )
                .first()
            )
            if updated is None:
                # A concurrent request may have refreshed or rotated this session.
                # Do not silently downgrade that valid cookie to an anonymous one.
                return self._new_session(unavailable=True)
            updated_revision = self._row_integer(updated, "revision", minimum=1)
            if updated_revision != revision + 1:
                raise ValueError("D1 session update returned an unexpected revision")
        except Exception:
            return self._new_session(unavailable=True)
        return self.session_class(
            payload, sid=sid, new=False, created_at=created_at,
            expires_at=expires_at, revision=updated_revision,
            idle_expires_at=next_idle_expires_at,
        )

    @staticmethod
    def _cookie_secure(app):
        """Always mark opaque session cookies Secure, including local smoke tests."""
        # Do not let request metadata or a false app setting weaken cookies.
        return True

    def save_session(self, app, session, response):
        cookie_name = app.config.get("SESSION_COOKIE_NAME", "__Host-nexus_session")
        cookie_secure = self._cookie_secure(app)

        if session.unavailable:
            response.status_code = 503
            response.set_data(b'{"error":"session storage unavailable"}')
            response.headers["Content-Type"] = "application/json"
            return

        if not session:
            if not session.new:
                try:
                    self.revoke_session(session)
                except SessionStorageUnavailable:
                    response.status_code = 503
                    response.set_data(b'{"error":"session storage unavailable"}')
                    response.headers["Content-Type"] = "application/json"
                    return
            if session.invalid or not session.new:
                response.delete_cookie(
                    cookie_name,
                    path="/",
                    domain=app.config.get("SESSION_COOKIE_DOMAIN"),
                    secure=cookie_secure,
                    httponly=True,
                    samesite="Lax",
                )
            return

        if not session.modified and not session.new:
            return

        now = int(time.time())
        created_at = session.created_at or now
        expires_at = session.expires_at or (now + self.absolute_timeout)
        if expires_at <= now:
            response.delete_cookie(
                cookie_name,
                path="/",
                domain=app.config.get("SESSION_COOKIE_DOMAIN"),
                secure=cookie_secure,
                httponly=True,
                samesite="Lax",
            )
            return

        try:
            idle_expires_at = min(expires_at, now + self.idle_timeout)
            session_hash, ciphertext_hex, nonce_hex, key_version = self._encrypt(
                session.sid,
                dict(session),
                created_at=created_at,
                expires_at=expires_at,
                idle_expires_at=idle_expires_at,
            )
            if session.new:
                self._awaiter(
                    self._db_getter()
                    .prepare(
                        """
                        INSERT INTO spike_flask_sessions
                            (session_hash, ciphertext_hex, nonce_hex, key_version,
                             created_at, expires_at, idle_expires_at, revision)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                        """
                    )
                    .bind(
                        session_hash,
                        ciphertext_hex,
                        nonce_hex,
                        key_version,
                        created_at,
                        expires_at,
                        idle_expires_at,
                    )
                    .run()
                )
            else:
                updated = self._awaiter(
                    self._db_getter()
                    .prepare(
                        """
                        UPDATE spike_flask_sessions
                        SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                            idle_expires_at = ?, revision = revision + 1
                        WHERE session_hash = ? AND revoked_at IS NULL
                          AND expires_at > ? AND idle_expires_at > ? AND revision = ?
                          AND idle_expires_at = ?
                        RETURNING revision
                        """
                    )
                    .bind(
                        ciphertext_hex,
                        nonce_hex,
                        key_version,
                        idle_expires_at,
                        session_hash,
                        now,
                        now,
                        session.revision,
                        session.idle_expires_at,
                    )
                    .first()
                )
                if updated is None:
                    response.status_code = 503
                    response.set_data(b'{"error":"session storage unavailable"}')
                    response.headers["Content-Type"] = "application/json"
                    response.delete_cookie(
                        cookie_name,
                        path="/",
                        domain=app.config.get("SESSION_COOKIE_DOMAIN"),
                        secure=cookie_secure,
                        httponly=True,
                        samesite="Lax",
                    )
                    return
                updated_revision = self._row_integer(updated, "revision", minimum=1)
                if updated_revision != session.revision + 1:
                    raise ValueError("D1 session save returned an unexpected revision")
                session.revision = updated_revision
        except Exception:
            response.status_code = 503
            response.set_data(b'{"error":"session storage unavailable"}')
            response.headers["Content-Type"] = "application/json"
            return

        session.new = False
        session.modified = False
        session.idle_expires_at = idle_expires_at
        response.set_cookie(
            cookie_name,
            session.sid,
            max_age=max(0, expires_at - now),
            httponly=True,
            secure=cookie_secure,
            samesite="Lax",
            path="/",
            domain=app.config.get("SESSION_COOKIE_DOMAIN"),
        )

    def consume_oauth_state(self, session, expected_state):
        """Atomically consume the one-time OAuth state using a revision CAS.

        Concurrent callbacks may both load the same cookie, but only the first
        request can replace the encrypted payload at the revision it observed.
        """
        state = session.get("oauth_state")
        state_created_at = session.get("oauth_state_created_at")
        now = time.time()
        if (
            not self._valid_oauth_state(expected_state)
            or not self._valid_oauth_state(state)
            or not self._fresh_oauth_state_timestamp(state_created_at, now=now)
            or not secrets.compare_digest(state, expected_state)
        ):
            return False

        payload = dict(session)
        payload.pop("oauth_state", None)
        payload.pop("oauth_state_created_at", None)
        payload.pop("oauth_code_verifier", None)
        now = int(now)
        try:
            session_hash, ciphertext_hex, nonce_hex, key_version = self._encrypt(
                session.sid,
                payload,
                created_at=session.created_at,
                expires_at=session.expires_at,
                idle_expires_at=session.idle_expires_at,
            )
            updated = self._awaiter(
                self._db_getter()
                .prepare(
                    """
                    UPDATE spike_flask_sessions
                    SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                        revision = revision + 1
                    WHERE session_hash = ? AND revision = ? AND revoked_at IS NULL
                      AND expires_at > ? AND idle_expires_at > ? AND idle_expires_at = ?
                    RETURNING revision
                    """
                )
                .bind(
                    ciphertext_hex,
                    nonce_hex,
                    key_version,
                    session_hash,
                    session.revision,
                    now,
                    now,
                    session.idle_expires_at,
                )
                .first()
            )
            updated_revision = (
                None if updated is None
                else self._row_integer(updated, "revision", minimum=1)
            )
            if updated_revision is not None and updated_revision != session.revision + 1:
                raise ValueError("D1 OAuth state update returned an unexpected revision")
        except Exception as exc:
            raise SessionStorageUnavailable("D1 OAuth state consumption failed") from exc

        if updated is None:
            return False

        session.pop("oauth_state", None)
        session.pop("oauth_state_created_at", None)
        session.pop("oauth_code_verifier", None)
        session.revision = updated_revision
        # The encrypted payload was already committed by the CAS above.
        session.modified = False
        return True

    def rotate_session(self, session):
        """Atomically revoke the pre-auth ID and create its replacement."""
        old_sid = session.sid
        old_hash = self._digest(old_sid)
        new_sid = secrets.token_urlsafe(32)
        new_hash = self._digest(new_sid)
        now = int(time.time())
        expires_at = now + self.absolute_timeout
        idle_expires_at = min(expires_at, now + self.idle_timeout)
        try:
            _, revoked_ciphertext_hex, revoked_nonce_hex, revoked_key_version = self._encrypt(
                old_sid,
                dict(session),
                created_at=session.created_at,
                expires_at=session.expires_at,
                idle_expires_at=session.idle_expires_at,
                revoked_at=now,
            )
            session_hash, ciphertext_hex, nonce_hex, key_version = self._encrypt(
                new_sid,
                dict(session),
                created_at=now,
                expires_at=expires_at,
                idle_expires_at=idle_expires_at,
            )
            db = self._db_getter()
            self._awaiter(
                db.batch(
                    [
                        db.prepare(
                            """
                            UPDATE spike_flask_sessions
                            SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                                revoked_at = ?, rotated_to = ?, revision = revision + 1
                            WHERE session_hash = ? AND revoked_at IS NULL
                              AND expires_at > ? AND idle_expires_at > ? AND revision = ?
                            """
                        ).bind(
                            revoked_ciphertext_hex, revoked_nonce_hex, revoked_key_version,
                            now, new_hash, old_hash, now, now, session.revision,
                        ),
                        db.prepare(
                            """
                            INSERT INTO spike_flask_sessions
                                (session_hash, ciphertext_hex, nonce_hex, key_version,
                                 created_at, expires_at, idle_expires_at)
                            SELECT ?, ?, ?, ?, ?, ?, ?
                            WHERE EXISTS (
                                SELECT 1 FROM spike_flask_sessions
                                WHERE session_hash = ? AND rotated_to = ? AND revision = ?
                            )
                            """
                        ).bind(
                            new_hash,
                            ciphertext_hex,
                            nonce_hex,
                            key_version,
                            now,
                            expires_at,
                            idle_expires_at,
                            old_hash,
                            new_hash,
                            session.revision + 1,
                        ),
                    ]
                )
            )
            created = self._awaiter(
                db.prepare(
                    """
                    SELECT session_hash FROM spike_flask_sessions
                    WHERE session_hash = ? AND revoked_at IS NULL AND expires_at > ?
                    LIMIT 1
                    """
                )
                .bind(new_hash, now)
                .first()
            )
        except Exception as exc:
            raise SessionStorageUnavailable("D1 session rotation failed") from exc
        if created is None:
            raise SessionStorageUnavailable("D1 session rotation was not committed")

        session.sid = new_sid
        session.new = False
        session.created_at = now
        session.expires_at = expires_at
        session.idle_expires_at = idle_expires_at
        session.revision = 0
        session.modified = True

    def cleanup_expired_sessions(self, *, now=None, limit=200):
        """Delete a bounded batch of expired or revoked records outside request handling.

        This primitive is intentionally not called by login or authenticated
        request paths. A scheduler/authorized maintenance entry point must
        invoke it separately and record its returned deletion count.
        """
        if now is None:
            now = int(time.time())
        if type(now) is not int or now < 0:
            raise ValueError("now must be a non-negative integer")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("cleanup limit must be an integer between 1 and 500")
        try:
            result = self._awaiter(
                self._db_getter()
                .prepare(
                    """
                    DELETE FROM spike_flask_sessions
                    WHERE session_hash IN (
                        SELECT session_hash
                        FROM spike_flask_sessions
                        WHERE revoked_at IS NOT NULL
                           OR expires_at <= ?
                           OR idle_expires_at <= ?
                        ORDER BY
                            CASE WHEN revoked_at IS NOT NULL THEN revoked_at
                                 ELSE MIN(expires_at, idle_expires_at) END,
                            session_hash
                        LIMIT ?
                    )
                    RETURNING session_hash
                    """
                )
                .bind(now, now, limit)
                .all()
            )
            deleted_rows = self._row_value(result, "results")
            if not isinstance(deleted_rows, list) or len(deleted_rows) > limit:
                raise ValueError("D1 cleanup returned an invalid result set")
            return len(deleted_rows)
        except Exception as exc:
            raise SessionStorageUnavailable("D1 session cleanup failed") from exc

    def revoke_session(self, session):
        """Atomically revoke the opaque ID with ciphertext bound to that state."""
        sid = getattr(session, "sid", None)
        if not isinstance(sid, str) or not _SESSION_ID_RE.fullmatch(sid):
            return
        now = int(time.time())
        try:
            _, ciphertext_hex, nonce_hex, key_version = self._encrypt(
                sid,
                dict(session),
                created_at=session.created_at,
                expires_at=session.expires_at,
                idle_expires_at=session.idle_expires_at,
                revoked_at=now,
            )
            updated = self._awaiter(
                self._db_getter()
                .prepare(
                    """
                    UPDATE spike_flask_sessions
                    SET ciphertext_hex = ?, nonce_hex = ?, key_version = ?,
                        revoked_at = ?, revision = revision + 1
                    WHERE session_hash = ? AND revoked_at IS NULL
                    RETURNING revision
                    """
                )
                .bind(
                    ciphertext_hex, nonce_hex, key_version, now, self._digest(sid)
                )
                .first()
            )
            if updated is not None:
                self._row_integer(updated, "revision", minimum=1)
        except Exception as exc:
            raise SessionStorageUnavailable("D1 session revocation failed") from exc
