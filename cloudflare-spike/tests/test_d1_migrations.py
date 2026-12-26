"""SQLite contract tests for the D1 Flask-session migration."""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path


MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "0001_create_flask_sessions.sql"


class D1SessionMigrationTests(unittest.TestCase):
    def setUp(self):
        self.database = sqlite3.connect(":memory:")
        self.sql = MIGRATION.read_text(encoding="utf-8")
        self.database.executescript(self.sql)

    def tearDown(self):
        self.database.close()

    def insert_valid(self, **overrides):
        values = {
            "session_hash": "a" * 64,
            "ciphertext_hex": "b" * 64,
            "nonce_hex": "c" * 24,
            "key_version": 2,
            "created_at": 100,
            "expires_at": 4600,
            "idle_expires_at": 1900,
            "revision": 0,
            "revoked_at": None,
            "rotated_to": None,
        }
        values.update(overrides)
        self.database.execute(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revision,
                 revoked_at, rotated_to)
            VALUES
                (:session_hash, :ciphertext_hex, :nonce_hex, :key_version,
                 :created_at, :expires_at, :idle_expires_at, :revision,
                 :revoked_at, :rotated_to)
            """,
            values,
        )

    def test_migration_creates_the_columns_used_by_session_adapter(self):
        columns = {
            row[1] for row in self.database.execute(
                "PRAGMA table_info(spike_flask_sessions)"
            )
        }
        self.assertEqual(
            columns,
            {
                "session_hash", "ciphertext_hex", "nonce_hex", "key_version",
                "created_at", "expires_at", "idle_expires_at", "revision",
                "revoked_at", "rotated_to",
            },
        )

    def test_valid_session_row_can_be_inserted_and_updated(self):
        self.insert_valid()
        self.database.execute(
            """
            UPDATE spike_flask_sessions
            SET ciphertext_hex = ?, revision = revision + 1
            WHERE session_hash = ? AND revision = ?
            """,
            ("d" * 64, "a" * 64, 0),
        )
        row = self.database.execute(
            "SELECT revision, ciphertext_hex FROM spike_flask_sessions"
        ).fetchone()
        self.assertEqual(row, (1, "d" * 64))

    def test_migration_rejects_malformed_hash_ciphertext_and_nonce(self):
        invalid_rows = (
            {"session_hash": "z" * 64},
            {"ciphertext_hex": "not-hex"},
            {"ciphertext_hex": "d" * 34},
            {"nonce_hex": "g" * 24},
        )
        for overrides in invalid_rows:
            with self.subTest(overrides=overrides):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.insert_valid(**overrides)

    def test_migration_rejects_self_referential_session_rotation(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_valid(rotated_to="a" * 64)

    def test_migration_rejects_rotation_without_revocation(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_valid(rotated_to="d" * 64)

    def test_migration_accepts_a_revoked_session_with_rotation_target(self):
        self.insert_valid(revoked_at=200, rotated_to="d" * 64)

    def test_migration_rejects_invalid_lifetimes_and_revision(self):
        invalid_rows = (
            {"expires_at": 100},
            {"idle_expires_at": 4601},
            {"revision": -1},
            {"key_version": 0},
        )
        for overrides in invalid_rows:
            with self.subTest(overrides=overrides):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.insert_valid(**overrides)

    def test_migration_is_idempotent(self):
        self.database.executescript(self.sql)
        indexes = {
            row[1] for row in self.database.execute(
                "PRAGMA index_list(spike_flask_sessions)"
            )
        }
        self.assertIn("idx_spike_flask_sessions_expiry", indexes)
        self.assertIn("idx_spike_flask_sessions_revoked", indexes)


if __name__ == "__main__":
    unittest.main()
