"""Strict JSON parsing helpers for the isolated Cloudflare Worker spike."""

import json


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value):
    raise ValueError(f"non-standard JSON numeric constant: {value}")


def strict_json_loads(value):
    """Parse UTF-8 JSON while rejecting duplicate keys and non-standard constants."""
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    elif not isinstance(value, str):
        raise TypeError("JSON input must be UTF-8 bytes or text")

    return json.loads(
        value,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_nonstandard_json_constant,
    )
