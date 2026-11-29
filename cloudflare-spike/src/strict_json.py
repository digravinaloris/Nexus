"""Strict JSON parsing helpers for the isolated Cloudflare Worker spike."""

import json
import math


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value):
    raise ValueError(f"non-standard JSON numeric constant: {value}")


def _parse_finite_json_float(value):
    """Reject JSON floats that overflow or underflow Python's float range."""
    parsed = float(value)
    mantissa = value.lower().split("e", 1)[0]
    if not math.isfinite(parsed) or (
        parsed == 0.0 and any(digit in "123456789" for digit in mantissa)
    ):
        raise ValueError("JSON number is outside the supported floating-point range")
    return parsed


def _reject_unpaired_surrogates(value):
    """Reject strings that cannot be represented as valid Unicode scalar text."""
    if isinstance(value, str):
        if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
            raise ValueError("JSON strings must not contain unpaired Unicode surrogates")
    elif isinstance(value, list):
        for item in value:
            _reject_unpaired_surrogates(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _reject_unpaired_surrogates(key)
            _reject_unpaired_surrogates(item)


def strict_json_loads(value):
    """Parse UTF-8 JSON while rejecting ambiguous and non-standard values."""
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    elif not isinstance(value, str):
        raise TypeError("JSON input must be UTF-8 bytes or text")

    try:
        parsed = json.loads(
            value,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_nonstandard_json_constant,
            parse_float=_parse_finite_json_float,
        )
        _reject_unpaired_surrogates(parsed)
    except RecursionError as exc:
        raise ValueError("JSON nesting exceeds the supported depth") from exc
    return parsed
