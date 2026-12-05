"""Reject malformed HTTP status values from the Workers Fetch response."""
import pathlib
import sys
import types
import unittest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import oauth_fetch_transport as transport  # noqa: E402


class _Headers:
    def get(self, name):
        return "application/json" if name == "content-type" else None


class OAuthFetchStatusValidationTests(unittest.TestCase):
    def test_response_reader_rejects_invalid_http_status_values(self):
        invalid_statuses = (
            True,
            False,
            "200",
            float("nan"),
            float("inf"),
            float("-inf"),
            199,
            600,
            200.5,
        )
        for status in invalid_statuses:
            with self.subTest(status=status):
                response = types.SimpleNamespace(
                    status=status,
                    headers=_Headers(),
                    body=None,
                )
                with self.assertRaises(transport.OAuthFetchTransportError):
                    transport._response_json(response)

    def test_response_reader_rejects_missing_body_after_valid_status(self):
        response = types.SimpleNamespace(
            status=200,
            headers=_Headers(),
            body=None,
        )
        with self.assertRaisesRegex(
            transport.OAuthFetchTransportError, "empty response"
        ):
            transport._response_json(response)


if __name__ == "__main__":
    unittest.main()
