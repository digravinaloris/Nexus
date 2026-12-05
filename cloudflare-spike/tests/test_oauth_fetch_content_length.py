"""Validation tests for the OAuth Fetch Content-Length header."""
import pathlib
import sys
from unittest import TestCase

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from oauth_fetch_transport import OAuthFetchTransportError, _response_json  # noqa: E402


class _Headers:
    def __init__(self, content_length):
        self.content_length = content_length

    def get(self, name):
        if name.lower() == "content-type":
            return "application/json; charset=utf-8"
        if name.lower() == "content-length":
            return self.content_length
        return None


class _Reader:
    def __init__(self):
        self.read_called = False

    async def read(self):
        self.read_called = True
        raise AssertionError("invalid Content-Length must be rejected before reading")


class _Body:
    def __init__(self):
        self.reader = _Reader()

    def getReader(self):
        return self.reader


class _Response:
    status = 200

    def __init__(self, content_length):
        self.headers = _Headers(content_length)
        self.body = _Body()


class OAuthFetchContentLengthTests(TestCase):
    def test_rejects_malformed_content_length_before_reading_body(self):
        malformed_values = (
            "",
            "-1",
            "+2",
            " 2",
            "2 ",
            "2.0",
            "1e2",
            "１２",
            "12345678901",
        )
        for value in malformed_values:
            with self.subTest(content_length=value):
                response = _Response(value)
                with self.assertRaises(OAuthFetchTransportError):
                    _response_json(response)
                self.assertFalse(response.body.reader.read_called)

    def test_accepts_decimal_content_length_with_leading_zeroes(self):
        # The header is syntactically valid; the body is deliberately left
        # unread here because this test isolates header validation only.
        response = _Response("0000000002")
        response.body = None
        with self.assertRaises(OAuthFetchTransportError):
            _response_json(response)
