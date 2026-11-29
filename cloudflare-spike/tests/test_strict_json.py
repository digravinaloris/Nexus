"""Tests for strict JSON parsing in the local Worker dispatch fixture."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from strict_json import strict_json_loads


class StrictJsonTests(unittest.TestCase):
    def test_accepts_regular_json_objects(self):
        self.assertEqual(strict_json_loads(b'{"method":"health_snapshot","args":[],"kwargs":{}}'), {
            "method": "health_snapshot", "args": [], "kwargs": {}
        })

    def test_rejects_duplicate_keys_at_any_object_depth(self):
        for raw in (
            b'{"method":"health_snapshot","method":"public_status_snapshot","args":[],"kwargs":{}}',
            b'{"outer":{"value":1,"value":2}}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    strict_json_loads(raw)

    def test_rejects_nonstandard_numeric_constants(self):
        for raw in (b'{"value":NaN}', b'{"value":Infinity}', b'{"value":-Infinity}'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    strict_json_loads(raw)

    def test_rejects_malformed_json(self):
        with self.assertRaises(ValueError):
            strict_json_loads(b'{"method":')


if __name__ == "__main__":
    unittest.main()
