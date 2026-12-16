"""Failure-path tests for D1-backed one-time OAuth state consumption."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# This test covers Python-side SQL orchestration, not Worker Web Crypto.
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


class FailingStatement:
    def bind(self, *params):
        self.params = params
        return self

    def first(self):
        raise RuntimeError("D1 unavailable during OAuth state CAS")


class FailingDatabase:
    def prepare(self, _sql):
        return FailingStatement()


class OAuthStateStorageFailureTests(unittest.TestCase):
    def test_d1_failure_does_not_consume_oauth_state_in_memory(self):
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
        interface = D1SessionInterface(
            db_getter=FailingDatabase,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
            active_key_version=2,
        )

        with patch("d1_session_interface.time.time", return_value=1000.0):
            with patch.object(
                interface,
                "_encrypt",
                return_value=(
                    D1SessionInterface._digest(session.sid),
                    "aa" * 32,
                    "bb" * 12,
                    2,
                ),
            ) as encrypt:
                with self.assertRaisesRegex(
                    SessionStorageUnavailable,
                    "D1 OAuth state consumption failed",
                ):
                    interface.consume_oauth_state(session, state)

        encrypt.assert_called_once()
        self.assertEqual(session.get("oauth_state"), state)
        self.assertEqual(session.get("oauth_state_created_at"), 950.0)
        self.assertEqual(session.get("oauth_code_verifier"), verifier)
        self.assertEqual(session.get("user_id"), "123")
        self.assertEqual(session.revision, 7)
        self.assertFalse(session.modified)


if __name__ == "__main__":
    unittest.main()
