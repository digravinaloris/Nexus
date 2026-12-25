"""Failure-path tests for atomic D1 session rotation."""

import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# These tests exercise SQL/session orchestration, not Worker Web Crypto.
js_stub = types.ModuleType("js")
js_stub.Uint8Array = object()
js_stub.crypto = object()
sys.modules.setdefault("js", js_stub)

pyodide_stub = types.ModuleType("pyodide")
ffi_stub = types.ModuleType("pyodide.ffi")
ffi_stub.run_sync = lambda value: value
ffi_stub.to_js = lambda value: value
pyodide_stub.ffi = ffi_stub
sys.modules.setdefault("pyodide", pyodide_stub)
sys.modules.setdefault("pyodide.ffi", ffi_stub)

workers_stub = types.ModuleType("workers")
workers_stub.fetch = object()
sys.modules.setdefault("workers", workers_stub)

from d1_session_interface import (  # noqa: E402
    D1ServerSession,
    D1SessionInterface,
    SessionStorageUnavailable,
)


class SQLiteStatement:
    def __init__(self, sql):
        self.sql = sql
        self.params = ()

    def bind(self, *params):
        self.params = params
        return self


class SQLiteD1:
    """D1-shaped adapter that gives batch() real transaction semantics."""

    def __init__(self, connection):
        self.connection = connection

    def prepare(self, sql):
        return SQLiteStatement(sql)

    def batch(self, statements):
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                self.connection.execute(statement.sql, statement.params)
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def select_session(self, session_hash, now):
        row = self.connection.execute(
            """
            SELECT session_hash FROM spike_flask_sessions
            WHERE session_hash = ? AND revoked_at IS NULL AND expires_at > ?
            LIMIT 1
            """,
            (session_hash, now),
        ).fetchone()
        return None if row is None else {"session_hash": row[0]}


class SessionRotationRollbackTests(unittest.TestCase):
    def test_failed_replacement_insert_rolls_back_old_session_revocation(self):
        import sqlite3

        old_sid = "S" * 43
        replacement_sid = "N" * 43
        old_hash = D1SessionInterface._digest(old_sid)
        replacement_hash = D1SessionInterface._digest(replacement_sid)

        connection = sqlite3.connect(":memory:")
        connection.execute(
            """
            CREATE TABLE spike_flask_sessions (
                session_hash TEXT PRIMARY KEY,
                ciphertext_hex TEXT NOT NULL,
                nonce_hex TEXT NOT NULL,
                key_version INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                idle_expires_at INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0,
                revoked_at INTEGER,
                rotated_to TEXT
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revision)
            VALUES (?, ?, ?, 1, 100, 5000, 4000, 7)
            """,
            [
                (old_hash, "aa" * 18, "bb" * 12),
                # Force the replacement INSERT to violate the primary key
                # after the old-row UPDATE has run inside the same batch.
                (replacement_hash, "ee" * 18, "ff" * 12),
            ],
        )
        connection.commit()

        database = SQLiteD1(connection)
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
            active_key_version=2,
            idle_timeout=900,
            absolute_timeout=4000,
        )
        session = D1ServerSession(
            {"user_id": "123", "role": "member"},
            sid=old_sid,
            revision=7,
            created_at=100,
            expires_at=5000,
            idle_expires_at=4000,
        )

        def encrypt(
            new_sid, _payload, *, created_at, expires_at, idle_expires_at, revoked_at=None
        ):
            return (
                D1SessionInterface._digest(new_sid),
                "cc" * 18,
                "dd" * 12,
                2,
            )

        try:
            with patch("d1_session_interface.time.time", return_value=1000):
                with patch("d1_session_interface.secrets.token_urlsafe", return_value=replacement_sid):
                    with patch.object(interface, "_encrypt", side_effect=encrypt):
                        with self.assertRaisesRegex(
                            SessionStorageUnavailable, "D1 session rotation failed"
                        ):
                            interface.rotate_session(session)

            # The first UPDATE must be rolled back when the second statement
            # fails; otherwise the user's original session would be stranded.
            old_row = connection.execute(
                """
                SELECT revoked_at, rotated_to, revision
                FROM spike_flask_sessions WHERE session_hash = ?
                """,
                (old_hash,),
            ).fetchone()
            self.assertEqual(old_row, (None, None, 7))

            collision_row = connection.execute(
                """
                SELECT ciphertext_hex, nonce_hex, key_version, revision
                FROM spike_flask_sessions WHERE session_hash = ?
                """,
                (replacement_hash,),
            ).fetchone()
            self.assertEqual(collision_row, ("ee" * 18, "ff" * 12, 1, 7))

            # A failed rotation must not mutate the in-memory cookie identity.
            self.assertEqual(session.sid, old_sid)
            self.assertEqual(session.revision, 7)
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM spike_flask_sessions"
                ).fetchone()[0],
                2,
            )
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
