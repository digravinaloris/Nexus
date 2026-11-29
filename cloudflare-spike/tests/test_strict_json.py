"""Tests for strict JSON parsing in the local Worker dispatch fixture."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from strict_json import strict_json_loads


class StrictJsonTests(unittest.TestCase):
    def test_accepts_regular_json_objects(self):
        expected = {"method": "health_snapshot", "args": [], "kwargs": {}}
        self.assertEqual(
            strict_json_loads(b'{"method":"health_snapshot","args":[],"kwargs":{}}'),
            expected,
        )
        self.assertEqual(
            strict_json_loads('{"method":"health_snapshot","args":[],"kwargs":{}}'),
            expected,
        )

    def test_rejects_non_utf8_byte_encodings(self):
        payload = '{"method":"health_snapshot","args":[],"kwargs":{}}'
        for encoding in ("utf-16", "utf-32"):
            with self.subTest(encoding=encoding):
                with self.assertRaises(UnicodeDecodeError):
                    strict_json_loads(payload.encode(encoding))

    def test_rejects_malformed_utf8_byte_sequences(self):
        for raw in (
            b'{"value":"\xff"}',
            b'{"value":"\xc3("}',
            b'{"value":"\xe2\x82"}',
            b'{"value":"\xc0\xaf"}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(UnicodeDecodeError):
                    strict_json_loads(raw)

    def test_rejects_non_bytes_and_non_text_inputs(self):
        with self.assertRaises(TypeError):
            strict_json_loads(bytearray(b'{"ok":true}'))
        with self.assertRaises(TypeError):
            strict_json_loads(123)

    def test_rejects_duplicate_keys_at_any_object_depth(self):
        for raw in (
            b'{"method":"health_snapshot","method":"public_status_snapshot","args":[],"kwargs":{}}',
            b'{"outer":{"value":1,"value":2}}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    strict_json_loads(raw)

    def test_rejects_duplicate_keys_after_escape_decoding(self):
        for raw in (
            b'{"value":1,"\\u0076alue":2}',
            b'{"outer":{"\\u0061":1,"a":2}}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "duplicate JSON object key"):
                    strict_json_loads(raw)

    def test_accepts_distinct_unicode_normalization_forms_as_keys(self):
        raw = '{"é":1,"e\\u0301":2}'
        self.assertEqual(strict_json_loads(raw), {"é": 1, "e\u0301": 2})

    def test_rejects_nonstandard_numeric_constants(self):
        for raw in (b'{"value":NaN}', b'{"value":Infinity}', b'{"value":-Infinity}'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    strict_json_loads(raw)

    def test_rejects_floating_point_overflow(self):
        for raw in (
            b'{"value":1e999}',
            b'{"value":-1e999}',
            b'{"outer":[{"value":1.0e999}]}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "supported floating-point range"):
                    strict_json_loads(raw)

    def test_rejects_floating_point_underflow(self):
        for raw in (
            b'{"value":1e-4000}',
            b'{"value":-1e-4000}',
            b'{"outer":[{"value":0.1e-9999}]}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "supported floating-point range"):
                    strict_json_loads(raw)

    def test_accepts_finite_floating_point_values(self):
        self.assertEqual(
            strict_json_loads('{"small":1e-300,"regular":-12.5,"exponent":2.5e20,"subnormal":5e-324,"zero":0e-9999}'),
            {"small": 1e-300, "regular": -12.5, "exponent": 2.5e20, "subnormal": 5e-324, "zero": 0.0},
        )

    def test_rejects_unpaired_surrogates_in_values_and_keys(self):
        for raw in (
            b'{"value":"\\ud800"}',
            b'{"\\udfff":"value"}',
            b'{"outer":[{"value":"\\ud800"}]}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "unpaired Unicode surrogates"):
                    strict_json_loads(raw)

    def test_accepts_valid_escaped_surrogate_pairs(self):
        raw = b'{"value":"\\ud83d\\ude00","\\ud83d\\ude80":"ok"}'
        self.assertEqual(
            strict_json_loads(raw),
            {"value": "😀", "🚀": "ok"},
        )

    def test_rejects_excessive_json_nesting_as_value_error(self):
        raw_arrays = b"[" * 1500 + b"0" + b"]" * 1500
        raw_objects = b'{"a":' * 1500 + b"0" + b"}" * 1500
        for raw in (raw_arrays, raw_objects):
            with self.subTest(container=raw[:5]):
                with self.assertRaisesRegex(ValueError, "JSON nesting exceeds the supported depth"):
                    strict_json_loads(raw)

    def test_accepts_valid_unicode_text(self):
        self.assertEqual(strict_json_loads('{"value":"café 😀"}'), {"value": "café 😀"})

    def test_rejects_malformed_json(self):
        with self.assertRaises(ValueError):
            strict_json_loads(b'{"method":')


if __name__ == "__main__":
    unittest.main()
