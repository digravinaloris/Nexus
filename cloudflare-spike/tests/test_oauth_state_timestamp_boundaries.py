"""Boundary tests for D1 OAuth state timestamp freshness."""

import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Stub Worker-only imports so the validator can run on CPython.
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

from d1_session_interface import D1SessionInterface  # noqa: E402


class OAuthStateTimestampBoundaryTests(unittest.TestCase):
    def test_exact_maximum_age_and_future_skew_are_accepted(self):
        now = 1000.0
        self.assertTrue(
            D1SessionInterface._fresh_oauth_state_timestamp(now - 600, now=now)
        )
        self.assertTrue(
            D1SessionInterface._fresh_oauth_state_timestamp(now + 30, now=now)
        )

    def test_values_one_fractional_second_outside_boundaries_are_rejected(self):
        now = 1000.0
        self.assertFalse(
            D1SessionInterface._fresh_oauth_state_timestamp(now - 600.001, now=now)
        )
        self.assertFalse(
            D1SessionInterface._fresh_oauth_state_timestamp(now + 30.001, now=now)
        )


if __name__ == "__main__":
    unittest.main()
