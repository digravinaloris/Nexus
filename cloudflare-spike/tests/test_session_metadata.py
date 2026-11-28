"""Unit tests for strict D1 session metadata validation."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from d1_session_interface import D1SessionInterface


class SessionMetadataTests(unittest.TestCase):
    def test_accepts_valid_metadata(self):
        row = {"created_at": 100, "expires_at": 200, "revision": 0}
        self.assertEqual(D1SessionInterface._session_metadata(row, now=150), (100, 200, 0))

    def test_rejects_non_integer_metadata(self):
        for field in ("created_at", "expires_at", "revision"):
            for value in ("100", 100.0, True):
                with self.subTest(field=field, value=value):
                    row = {"created_at": 100, "expires_at": 200, "revision": 0}
                    row[field] = value
                    with self.assertRaises(ValueError):
                        D1SessionInterface._session_metadata(row, now=150)

    def test_rejects_negative_revision(self):
        with self.assertRaises(ValueError):
            D1SessionInterface._session_metadata(
                {"created_at": 100, "expires_at": 200, "revision": -1}, now=150
            )

    def test_rejects_inconsistent_or_expired_timestamps(self):
        rows = (
            {"created_at": 200, "expires_at": 200, "revision": 0},
            {"created_at": 201, "expires_at": 200, "revision": 0},
            {"created_at": 100, "expires_at": 150, "revision": 0},
        )
        for row in rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                D1SessionInterface._session_metadata(row, now=150)


if __name__ == "__main__":
    unittest.main()
