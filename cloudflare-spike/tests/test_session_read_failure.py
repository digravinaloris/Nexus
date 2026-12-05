"""Fail-closed tests for D1 session lookup failures."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Stub Worker-only imports; this test covers Python-side session orchestration.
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
from d1_session_interface import D1SessionInterface


class FailingStatement:
    def bind(self, *params):
        self.params = params
        return self

    def first(self):
        raise RuntimeError("D1 unavailable during session lookup")


class FailingDatabase:
    def prepare(self, _sql):
        return FailingStatement()


class SessionReadFailureTests(unittest.TestCase):
    def test_d1_lookup_failure_returns_503_without_issuing_anonymous_session(self):
        sid = "S" * 43
        database = FailingDatabase()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        request = types.SimpleNamespace(
            cookies={"__Host-nexus_session": sid}
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            opened = interface.open_session(app, request)

        # A storage outage must not be mistaken for an invalid/anonymous session.
        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)

        response = app.response_class()
        interface.save_session(app, opened, response)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_data(as_text=True),
            '{"error":"session storage unavailable"}',
        )
        self.assertEqual(response.headers.get("Content-Type"), "application/json")
        self.assertNotIn("Set-Cookie", response.headers)


if __name__ == "__main__":
    unittest.main()
