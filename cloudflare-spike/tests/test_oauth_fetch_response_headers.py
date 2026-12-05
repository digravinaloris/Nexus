"""Worker-compatible tests for OAuth Fetch response header validation."""
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import oauth_fetch_transport as transport  # noqa: E402


class _Headers:
    def __init__(self, values):
        self.values = values

    def get(self, name):
        return self.values.get(name.lower())


class _Reader:
    def __init__(self):
        self.chunks = [b'{"ok":true}']
        self.cancelled = False

    async def read(self):
        if not self.chunks:
            return types.SimpleNamespace(done=True, value=None)
        return types.SimpleNamespace(done=False, value=self.chunks.pop(0))

    async def cancel(self):
        self.cancelled = True


class _Response:
    def __init__(self, headers):
        self.status = 200
        self.headers = _Headers(headers)
        self.body = types.SimpleNamespace(getReader=lambda: self.reader)
        self.reader = _Reader()


class OAuthFetchResponseHeaderTests(unittest.TestCase):
    def setUp(self):
        self.run_sync = patch.object(transport, "_run_sync", self._run_sync)
        self.run_sync.start()
        self.addCleanup(self.run_sync.stop)

    @staticmethod
    def _run_sync(promise):
        import asyncio
        return asyncio.run(promise)

    def test_missing_or_invalid_content_type_fails_closed(self):
        for headers in (
            {},
            {"content-type": ""},
            {"content-type": "text/html"},
            {"content-type": "application/jsonp"},
            {"content-type": "application/json; charset=utf-8;"},
        ):
            with self.subTest(headers=headers):
                response = _Response(headers)
                with self.assertRaises(transport.OAuthFetchTransportError):
                    transport._response_json(response)

    def test_malformed_content_length_fails_closed(self):
        invalid_lengths = ("", "-1", "+1", "1.5", " 1", "1 ", "1e2", "x" * 11)
        for length in invalid_lengths:
            with self.subTest(length=length):
                response = _Response({
                    "content-type": "application/json",
                    "content-length": length,
                })
                with self.assertRaises(transport.OAuthFetchTransportError):
                    transport._response_json(response)

    def test_content_length_over_limit_fails_closed(self):
        response = _Response({
            "content-type": "application/json",
            "content-length": str(transport.MAX_RESPONSE_BYTES + 1),
        })
        with self.assertRaisesRegex(
            transport.OAuthFetchTransportError, "size limit"
        ):
            transport._response_json(response)

    def test_content_length_at_limit_is_accepted(self):
        response = _Response({
            "content-type": "application/json; charset=utf-8",
            "content-length": str(transport.MAX_RESPONSE_BYTES),
        })
        parsed = transport._response_json(response)
        self.assertEqual(parsed.status_code, 200)
        self.assertEqual(parsed.json(), {"ok": True})


if __name__ == "__main__":
    unittest.main()
