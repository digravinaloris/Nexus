"""Failure-path tests for malformed D1 OAuth state CAS results."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Stub Worker-only imports so SQL orchestration can run on CPython.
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


class MalformedRevisionStatement:
    def __init__(self, row=None):
        self.sql = None
        self.params = None
        self.row = {"revision": "8"} if row is None else row

    def bind(self, *params):
        self.params = params
        return self

    def first(self):
        # D1 returned a row, but its revision violates the integer contract.
        return self.row


class MalformedRevisionDatabase:
    def __init__(self, row=None):
        self.statement = MalformedRevisionStatement(row)

    def prepare(self, sql):
        self.statement.sql = sql
        return self.statement


class OAuthStateInvalidRevisionTests(unittest.TestCase):
    def _make_session(self):
        state = "O" * 43
        verifier = "v" * 86
        session = D1ServerSession(
            {
                "oauth_state": state,
                "oauth_state_created_at": 950.0,
                "oauth_code_verifier": verifier,
                "user_id": "123",
            },
            sid="S" * 43,
            revision=7,
            created_at=100,
            expires_at=5000,
            idle_expires_at=4000,
        )
        return state, verifier, session

    def _make_interface(self, database):
        return D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
            active_key_version=2,
        )

    def _assert_invalid_revision_fails_closed(self, row):
        state, verifier, session = self._make_session()
        database = MalformedRevisionDatabase(row)
        interface = self._make_interface(database)

        with patch("d1_session_interface.time.time", return_value=1000.0):
            with patch.object(
                interface,
                "_encrypt",
                return_value=("aa" * 32, "bb" * 32, "cc" * 12, 2),
            ) as encrypt:
                with self.assertRaises(SessionStorageUnavailable):
                    interface.consume_oauth_state(session, state)

        encrypt.assert_called_once()
        self.assertIn("revision = ?", database.statement.sql)
        self.assertEqual(
            database.statement.params,
            ("bb" * 32, "cc" * 12, 2, "aa" * 32, 7, 1000, 1000, 4000),
        )
        self.assertEqual(session.get("oauth_state"), state)
        self.assertEqual(session.get("oauth_state_created_at"), 950.0)
        self.assertEqual(session.get("oauth_code_verifier"), verifier)
        self.assertEqual(session.get("user_id"), "123")
        self.assertEqual(session.revision, 7)
        self.assertFalse(session.modified)

    def test_malformed_cas_revision_fails_closed_without_mutating_session(self):
        self._assert_invalid_revision_fails_closed({"revision": "8"})

    def test_missing_null_boolean_float_and_negative_revisions_fail_closed(self):
        invalid_rows = (
            {},
            {"revision": None},
            {"revision": True},
            {"revision": 8.0},
            {"revision": -1},
        )
        for row in invalid_rows:
            with self.subTest(row=row):
                self._assert_invalid_revision_fails_closed(row)


if __name__ == "__main__":
    unittest.main()
