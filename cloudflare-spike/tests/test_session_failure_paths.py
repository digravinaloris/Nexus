"""Failure-path tests for the isolated Cloudflare D1 session adapter."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Stub Worker-only imports so these storage orchestration tests run on CPython.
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

from flask import Flask
from d1_session_interface import D1ServerSession, D1SessionInterface


class SessionFailurePathTests(unittest.TestCase):
    def test_corrupt_session_is_unavailable_when_conditional_deletion_fails(self):
        sid = "S" * 43
        row = {
            "ciphertext_hex": "aa" * 18,
            "nonce_hex": "bb" * 12,
            "key_version": 2,
            "created_at": 100,
            "expires_at": 5000,
            "idle_expires_at": 4000,
            "revision": 7,
        }

        class Statement:
            def __init__(self, database, sql):
                self.database = database
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
                    return dict(row)
                raise AssertionError("corrupt payload must not be refreshed")

            def run(self):
                self.database.revocation_sql = self.sql
                self.database.revocation_params = self.params
                raise RuntimeError("D1 unavailable during revocation")

        class Database:
            def prepare(self, sql):
                return Statement(self, sql)

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        request = types.SimpleNamespace(cookies={"__Host-nexus_session": sid})

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                side_effect=ValueError("authentication failed"),
            ):
                opened = interface.open_session(app, request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)
        self.assertIn("DELETE FROM spike_flask_sessions", database.revocation_sql)
        self.assertIn("revision = ?", database.revocation_sql)
        self.assertEqual(
            database.revocation_params,
            (interface._digest(sid), 7),
        )

    def test_unavailable_session_storage_returns_503_without_database_access(self):
        database_getter = Mock(side_effect=AssertionError("D1 must not be accessed"))
        interface = D1SessionInterface(
            db_getter=database_getter,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        response = app.response_class()
        session = D1ServerSession({}, sid="S" * 43, unavailable=True)

        interface.save_session(app, session, response)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_data(as_text=True), '{"error":"session storage unavailable"}')
        self.assertEqual(response.headers.get("Content-Type"), "application/json")
        self.assertNotIn("Set-Cookie", response.headers)
        database_getter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
