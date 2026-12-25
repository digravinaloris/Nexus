"""SQLite-backed concurrency tests for atomic D1 session rotation."""

import sys
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Import-time stubs: this test exercises SQL/session orchestration, not Web Crypto.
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


class SQLiteD1Statement:
    def __init__(self, database, sql):
        self.database = database
        self.sql = sql
        self.params = ()

    def bind(self, *params):
        self.params = params
        return self

    def first(self):
        with self.database.lock:
            row = self.database.connection.execute(
                self.sql, self.params
            ).fetchone()
        return None if row is None else {"session_hash": row[0]}


class SQLiteD1Database:
    """Small D1-shaped adapter backed by a real SQLite transaction."""

    def __init__(self, connection, batch_barrier):
        self.connection = connection
        self.lock = threading.Lock()
        self.batch_barrier = batch_barrier

    def prepare(self, sql):
        return SQLiteD1Statement(self, sql)

    def batch(self, statements):
        # Both requests reach the transaction boundary with the same old
        # session revision before either is allowed to commit.
        self.batch_barrier.wait(timeout=5)
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                for statement in statements:
                    self.connection.execute(statement.sql, statement.params)
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise
        return []


class SessionRotationConcurrencyTests(unittest.TestCase):
    def test_only_one_of_two_concurrent_rotations_can_replace_the_same_session(self):
        import sqlite3

        old_sid = "S" * 43
        old_hash = D1SessionInterface._digest(old_sid)
        connection = sqlite3.connect(":memory:", check_same_thread=False)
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
        connection.execute(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revision)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (old_hash, "aa" * 18, "bb" * 12, 1, 100, 5000, 4000, 7),
        )
        connection.commit()

        database = SQLiteD1Database(connection, threading.Barrier(2))
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
            active_key_version=2,
            idle_timeout=900,
            absolute_timeout=4000,
        )
        sessions = [
            D1ServerSession(
                {"user_id": "123", "role": "member"},
                sid=old_sid,
                revision=7,
                created_at=100,
                expires_at=5000,
                idle_expires_at=4000,
            )
            for _ in range(2)
        ]

        def encrypt(
            new_sid, _payload, *, created_at, expires_at, idle_expires_at, revoked_at=None
        ):
            return (
                D1SessionInterface._digest(new_sid),
                "cc" * 18,
                "dd" * 12,
                2,
            )

        def rotate(session):
            try:
                interface.rotate_session(session)
                return "success"
            except SessionStorageUnavailable:
                return "conflict"

        try:
            with patch("d1_session_interface.time.time", return_value=1000):
                with patch.object(interface, "_encrypt", side_effect=encrypt):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        results = list(pool.map(rotate, sessions))

            self.assertEqual(sorted(results), ["conflict", "success"])
            winner = sessions[results.index("success")]
            loser = sessions[results.index("conflict")]
            self.assertNotEqual(winner.sid, old_sid)
            self.assertEqual(loser.sid, old_sid)
            self.assertEqual(winner.revision, 0)
            self.assertEqual(loser.revision, 7)

            old_row = connection.execute(
                "SELECT revoked_at, rotated_to, revision "
                "FROM spike_flask_sessions WHERE session_hash = ?",
                (old_hash,),
            ).fetchone()
            self.assertEqual(old_row, (1000, D1SessionInterface._digest(winner.sid), 8))

            rows = connection.execute(
                "SELECT session_hash, key_version, revision "
                "FROM spike_flask_sessions ORDER BY session_hash"
            ).fetchall()
            self.assertEqual(len(rows), 2)
            replacement = [row for row in rows if row[0] != old_hash]
            self.assertEqual(
                replacement,
                [(D1SessionInterface._digest(winner.sid), 2, 0)],
            )
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
