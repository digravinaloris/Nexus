"""Logout-versus-refresh race tests for the isolated Cloudflare D1 session adapter."""

import sqlite3
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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
workers_stub.fetch = Mock()
sys.modules.setdefault("workers", workers_stub)

from d1_session_interface import D1ServerSession, D1SessionInterface  # noqa: E402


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
        return None if row is None else {"revision": row[0]}

    def run(self):
        with self.database.lock:
            self.database.connection.execute(self.sql, self.params)
            self.database.connection.commit()
        return None


class SQLiteD1Database:
    """Small D1-shaped adapter backed by SQLite for conditional SQL behavior."""

    def __init__(self, connection):
        import threading

        self.connection = connection
        self.lock = threading.Lock()

    def prepare(self, sql):
        return SQLiteD1Statement(self, sql)


class SessionLogoutRefreshRaceTests(unittest.TestCase):
    def test_logout_revocation_prevents_a_stale_request_from_refreshing_session(self):
        sid = "S" * 43
        session_hash = D1SessionInterface._digest(sid)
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
                revision INTEGER NOT NULL,
                revoked_at INTEGER
            )
            """
        )
        original_ciphertext = "aa" * 32
        connection.execute(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revision, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (session_hash, original_ciphertext, "bb" * 12, 2, 1000, 5000, 2500, 7),
        )
        connection.commit()

        database = SQLiteD1Database(connection)
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        stale_request_session = D1ServerSession(
            {"user_id": "123", "role": "member"},
            sid=sid,
            new=False,
            created_at=1000,
            expires_at=5000,
            revision=7,
            idle_expires_at=2500,
        )
        stale_request_session.modified = True

        app = __import__("flask").Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        response = app.response_class()

        # Model the interleaving: the logout commits after another request has
        # loaded revision 7, but before that request attempts its refresh CAS.
        with patch("d1_session_interface.time.time", return_value=1500):
            with patch(
                "d1_session_interface.aes_gcm_encrypt",
                return_value=b"revoked-session-ciphertext",
            ):
                interface.revoke_session(stale_request_session)

        with patch("d1_session_interface.time.time", return_value=1501):
            with patch(
                "d1_session_interface.aes_gcm_encrypt",
                return_value=b"replacement-ciphertext",
            ):
                interface.save_session(app, stale_request_session, response)

        row = connection.execute(
            """
            SELECT ciphertext_hex, revision, revoked_at
            FROM spike_flask_sessions WHERE session_hash = ?
            """,
            (session_hash,),
        ).fetchone()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"error": "session storage unavailable"})
        self.assertIn("__Host-nexus_session=", response.headers.get("Set-Cookie", ""))
        self.assertIn("Max-Age=0", response.headers.get("Set-Cookie", ""))
        self.assertEqual(
            row, (b"revoked-session-ciphertext".hex(), 8, 1500)
        )


if __name__ == "__main__":
    unittest.main()
