"""Key-version migration tests for the isolated Cloudflare D1 session adapter."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Stub Worker-only imports so the orchestration tests run on CPython.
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

from flask import Flask
from d1_session_interface import D1SessionInterface


class _Statement:
    def __init__(self, database, sql):
        self.database = database
        self.sql = sql
        self.params = ()

    def bind(self, *params):
        self.params = params
        return self

    def first(self):
        if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
            return dict(self.database.row)
        if "RETURNING revision" in self.sql:
            self.database.update_params = self.params
            if self.database.conflict_update:
                return None
            return {"revision": 8}
        raise AssertionError(f"Unexpected D1 query: {self.sql}")

    def run(self):
        raise AssertionError("Unexpected D1 write")


class _Database:
    def __init__(self, row):
        self.row = row
        self.update_params = None
        self.conflict_update = False

    def prepare(self, sql):
        return _Statement(self, sql)


class SessionKeyRotationTests(unittest.TestCase):
    def setUp(self):
        self.sid = "S" * 43
        self.row = {
            "ciphertext_hex": "aa" * 18,
            "nonce_hex": "bb" * 12,
            "key_version": 1,
            "created_at": 900,
            "expires_at": 5000,
            "idle_expires_at": 1500,
            "revision": 7,
        }
        self.database = _Database(self.row)
        self.app = Flask(__name__)
        self.app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        self.request = types.SimpleNamespace(
            cookies={"__Host-nexus_session": self.sid}
        )

    def test_validate_active_key_checks_configured_version(self):
        requested_versions = []
        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=lambda version: (
                requested_versions.append(version) or b"k" * 32
            ),
            active_key_version=3,
        )

        interface.validate_active_key()

        self.assertEqual(requested_versions, [3])

    def test_validate_active_key_rejects_missing_or_malformed_key(self):
        for key_getter in (
            lambda _version: None,
            lambda _version: b"k" * 31,
            lambda _version: "k" * 32,
        ):
            interface = D1SessionInterface(
                db_getter=lambda: self.database,
                awaiter=lambda value: value,
                key_getter=key_getter,
                active_key_version=3,
            )
            with self.subTest(key_getter=key_getter):
                with self.assertRaises(ValueError):
                    interface.validate_active_key()

    def test_old_key_session_is_reencrypted_with_active_key_version(self):
        requested_versions = []

        def key_getter(version):
            requested_versions.append(version)
            return {1: b"o" * 32, 3: b"n" * 32}[version]

        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=3,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                return_value=b'{"user_id":"123"}',
            ) as decrypt:
                with patch(
                    "d1_session_interface.aes_gcm_encrypt",
                    return_value=b"ciphertext-for-new-key",
                ) as encrypt:
                    opened = interface.open_session(self.app, self.request)

        self.assertFalse(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertEqual(opened.get("user_id"), "123")
        self.assertEqual(decrypt.call_args.args[0], b"o" * 32)
        self.assertEqual(encrypt.call_args.args[0], b"n" * 32)
        self.assertEqual(requested_versions, [1, 3])
        self.assertIsNotNone(self.database.update_params)
        # UPDATE binds ciphertext, nonce, key_version, idle expiry, digest,
        # revision, previous idle expiry, and current time values in that order.
        self.assertEqual(self.database.update_params[2], 3)
        self.assertEqual(self.database.update_params[5], 7)
        self.assertEqual(self.database.update_params[6], 1500)
        self.assertEqual(opened.revision, 8)

    def test_unavailable_retired_key_fails_closed_without_rewriting_session(self):
        def key_getter(version):
            if version == 1:
                raise RuntimeError("retired key is unavailable")
            return b"n" * 32

        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=3,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            opened = interface.open_session(self.app, self.request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)
        self.assertIsNone(self.database.update_params)

    def test_missing_active_key_fails_closed_without_rewriting_old_key_session(self):
        requested_versions = []

        def key_getter(version):
            requested_versions.append(version)
            if version == 1:
                return b"o" * 32
            raise RuntimeError("active key is unavailable")

        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=3,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                return_value=b'{"user_id":"123"}',
            ):
                opened = interface.open_session(self.app, self.request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)
        self.assertEqual(requested_versions, [1, 3])
        self.assertIsNone(self.database.update_params)

    def test_key_rotation_compare_and_swap_conflict_fails_closed(self):
        self.row["key_version"] = 3
        self.database.conflict_update = True
        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"n" * 32,
            active_key_version=3,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                return_value=b'{"user_id":"123"}',
            ):
                with patch(
                    "d1_session_interface.aes_gcm_encrypt",
                    return_value=b"ciphertext-for-new-key",
                ):
                    opened = interface.open_session(self.app, self.request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)
        self.assertIsNotNone(self.database.update_params)
        self.assertEqual(self.database.update_params[5], 7)

    def test_active_key_encryption_failure_does_not_rewrite_old_session(self):
        requested_versions = []

        def key_getter(version):
            requested_versions.append(version)
            return {1: b"o" * 32, 3: b"n" * 32}[version]

        interface = D1SessionInterface(
            db_getter=lambda: self.database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=3,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                return_value=b'{"user_id":"123"}',
            ):
                with patch(
                    "d1_session_interface.aes_gcm_encrypt",
                    side_effect=RuntimeError("Web Crypto encryption failed"),
                ):
                    opened = interface.open_session(self.app, self.request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)
        self.assertEqual(requested_versions, [1, 3])
        self.assertIsNone(self.database.update_params)


if __name__ == "__main__":
    unittest.main()
