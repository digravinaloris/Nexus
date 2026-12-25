"""Unit tests for strict D1 session metadata validation."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# The metadata helpers do not execute Web Crypto, but the module imports the
# Worker-only JS bridge. Provide import-time stubs for this host-side unit test.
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
workers_stub.fetch = Mock()
sys.modules.setdefault("workers", workers_stub)

from bot_service_client import CloudflareBotServiceError, CloudflareFetchBotService, _read_bounded_response
from d1_session_interface import (
    D1ServerSession,
    D1SessionInterface,
    SessionStorageUnavailable,
    _decode_session_payload,
)


class SessionMetadataTests(unittest.TestCase):
    def test_worker_client_dispatches_token_bound_verification_completion(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value={"granted": True, "error": None}) as dispatch:
            self.assertEqual(client.verify_complete("unguessable-token"), {"granted": True, "error": None})
        dispatch.assert_called_once_with("verify_complete", ["unguessable-token"], (dict, type(None)))

    def test_worker_client_dispatches_failed_verification_attempt(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=1) as dispatch:
            self.assertEqual(client.verify_record_failed_attempt("unguessable-token"), 1)
        dispatch.assert_called_once_with("verify_record_failed_attempt", ["unguessable-token"], int)

    def test_worker_client_rejects_invalid_verification_tokens(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        for token in ("", "contains space", "bad\nvalue", "x" * 257, 123):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    client.verify_complete(token)
                with self.assertRaises(ValueError):
                    client.verify_record_failed_attempt(token)

    def test_worker_client_dispatches_bounded_global_audit_event(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(
                client.api_record_audit(
                    "global", "42", "Loris", "Dashboard login", "Discord OAuth"
                )
            )
        dispatch.assert_called_once_with(
            "api_record_audit",
            ["global", "42", "Loris", "Dashboard login", "Discord OAuth"],
            type(None),
        )

    def test_worker_client_dispatches_dashboard_audit_without_actor_identity(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_record_audit("123", "999", "Spoofed", "Changed settings", "welcome=true"))
        dispatch.assert_called_once_with(
            "dashboard_record_audit", ["123", "Changed settings", "welcome=true"], type(None)
        )

    def test_worker_client_dispatches_logs_channel_mutation(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_logs_channel("123", 456))
        dispatch.assert_called_once_with("dashboard_set_logs_channel", ["123", 456], type(None))

    def test_worker_client_rejects_invalid_logs_channel_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        for args in (["bad", 456], ["123", "456"], ["123", True], ["123", 0], ["123", 2**64]):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard logs channel arguments"):
                    client._dispatch("dashboard_set_logs_channel", args, type(None))

    def test_worker_client_dispatches_moderation_list_mutation(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        words, domains = ["badword", "spam"], ["example.com"]
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_moderation_lists("123", words, domains))
        dispatch.assert_called_once_with(
            "dashboard_set_moderation_lists", ["123", words, domains], type(None)
        )

    def test_worker_client_rejects_invalid_moderation_list_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            ["bad", ["spam"], None],
            ["123", None, None],
            ["123", ["spam", "spam"], None],
            ["123", ["x" * 101], None],
            ["123", None, ["x" * 254]],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard moderation-list arguments"):
                    client._dispatch("dashboard_set_moderation_lists", args, type(None))

    def test_worker_client_dispatches_owner_language_mutation(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_language("123", "fr"))
        dispatch.assert_called_once_with("dashboard_set_language", ["123", "fr"], type(None))

    def test_worker_client_rejects_invalid_language_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        for args in (["bad", "fr"], ["123", "fr_FR"], ["123", "fr "], ["123", 123]):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard language arguments"):
                    client._dispatch("dashboard_set_language", args, type(None))

    def test_worker_client_dispatches_autorole_set_and_clear(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_autorole("123", 456))
        dispatch.assert_called_once_with("dashboard_set_autorole", ["123", 456], type(None))
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_autorole("123", None))
        dispatch.assert_called_once_with("dashboard_set_autorole", ["123", None], type(None))

    def test_worker_client_rejects_invalid_autorole_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        for args in (["bad", 456], ["123", "456"], ["123", True], ["123", 0], ["123", 2**64]):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard autorole arguments"):
                    client._dispatch("dashboard_set_autorole", args, type(None))

    def test_worker_client_dispatches_feature_toggle_mutation(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        updates = {"antinuke_enabled": True, "remindme_enabled": False}
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_feature_toggles("123", updates))
        dispatch.assert_called_once_with(
            "dashboard_set_feature_toggles", ["123", updates], type(None)
        )

    def test_worker_client_rejects_invalid_feature_toggle_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            ["bad", {"antinuke_enabled": True}],
            ["123", {}],
            ["123", {"unknown_toggle": True}],
            ["123", {"antinuke_enabled": 1}],
            ["123", {"antinuke_enabled": True, "unknown": False}],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard feature toggle arguments"):
                    client._dispatch("dashboard_set_feature_toggles", args, type(None))

    def test_worker_client_dispatches_automod_exempt_role_mutation(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        with patch.object(client, "_dispatch", return_value=None) as dispatch:
            self.assertIsNone(client.dashboard_set_automod_exempt_roles("123", [123, 456]))
        dispatch.assert_called_once_with(
            "dashboard_set_automod_exempt_roles", ["123", [123, 456]], type(None)
        )

    def test_worker_client_rejects_invalid_automod_exempt_role_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            ["bad", [123]],
            ["123", "456"],
            ["123", [True]],
            ["123", [0]],
            ["123", [456, 456]],
            ["123", [2**64]],
            ["123", [456] * 501],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid AutoMod exemption role arguments"):
                    client._dispatch("dashboard_set_automod_exempt_roles", args, type(None))

    def test_worker_client_rejects_invalid_dashboard_audit_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        for args in (( "bad", "Action", ""), ("123", "", ""), ("123", "x" * 201, ""), ("123", "Action", "x" * 501)):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard audit record arguments"):
                    client._dispatch("dashboard_record_audit", list(args), type(None))

    def test_worker_client_rejects_invalid_audit_record_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            ["invalid", None, "Loris", "Login", ""],
            ["123", "invalid", "Loris", "Login", ""],
            ["123", None, "", "Login", ""],
            ["123", None, "Loris", "", ""],
            ["123", None, "Loris", "Login", "x" * 501],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid audit record arguments"):
                    client._dispatch("api_record_audit", args, type(None))

    def test_worker_client_accepts_valid_dns_and_ip_origins(self):
        for base_url in (
            "https://bot.example.com",
            "https://bot.example.com.",
            "https://127.0.0.1:8443",
            "https://[::1]:8443",
            "http://localhost:8787",
        ):
            with self.subTest(base_url=base_url):
                options = {"base_url": base_url, "key_id": "test-key", "secret": b"k" * 32}
                if base_url.startswith("http:"):
                    options["allow_local_http"] = True
                client = CloudflareFetchBotService(**options)
                self.assertTrue(client._base_url.startswith(base_url.split("://", 1)[0] + "://"))

    def test_worker_client_rejects_ambiguous_or_malformed_origin_hosts(self):
        invalid_urls = (
            "https://bad..example.com",
            "https://-bad.example.com",
            "https://bad-.example.com",
            "https://127.1",
            "https://999.999.999.999",
            "https://%65xample.com",
            "https://bad host.example.com",
            "https://example.com:0",
            "https://example.com\\evil.test",
            "https://example.com\r\n.evil.test",
        )
        for base_url in invalid_urls:
            with self.subTest(base_url=base_url):
                with self.assertRaisesRegex(ValueError, "HTTPS origin"):
                    CloudflareFetchBotService(
                        base_url=base_url,
                        key_id="test-key",
                        secret=b"k" * 32,
                    )

    def test_response_requires_json_content_type_before_reading_body(self):
        class UnreadableBody:
            def getReader(self):
                raise AssertionError("response body must not be read")

        for content_type in (None, "text/plain", "application/problem+json", "application/jsonp"):
            with self.subTest(content_type=content_type):
                headers = {} if content_type is None else {"content-type": content_type}
                response = type(
                    "Response",
                    (),
                    {"headers": headers, "body": UnreadableBody()},
                )()
                with self.assertRaisesRegex(
                    CloudflareBotServiceError, "non-JSON content type"
                ):
                    _read_bounded_response(response)

    def test_response_accepts_json_content_type_with_parameters_and_case(self):
        class Reader:
            def __init__(self):
                self.read_done = False

            def read(self):
                if self.read_done:
                    return types.SimpleNamespace(done=True, value=None)
                self.read_done = True
                return types.SimpleNamespace(done=False, value=b'{"ok":true}')

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        reader = Reader()
        response = type(
            "Response",
            (),
            {
                "headers": {"content-type": "Application/JSON; charset=utf-8"},
                "body": type("Body", (), {"getReader": lambda _self: reader})(),
            },
        )()
        with patch("bot_service_client.Uint8Array", ByteArray):
            self.assertEqual(_read_bounded_response(response), b'{"ok":true}')


    def test_rejects_malformed_content_length_before_reading_body(self):
        class UnreadableBody:
            def getReader(self):
                raise AssertionError("response body must not be read")

        class Response:
            def __init__(self, value):
                self.headers = {"content-type": "application/json", "content-length": value}
                self.body = UnreadableBody()

        for value in ("-1", "+1", "1.5", " 12", "12 ", "not-a-number", "9" * 11):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    CloudflareBotServiceError, "invalid content length"
                ):
                    _read_bounded_response(Response(value))

    def test_rejects_oversized_content_length_before_reading_body(self):
        class UnreadableBody:
            def getReader(self):
                raise AssertionError("response body must not be read")

        response = type(
            "Response",
            (),
            {
                "headers": {"content-type": "application/json", "content-length": "65537"},
                "body": UnreadableBody(),
            },
        )()
        with self.assertRaisesRegex(
            CloudflareBotServiceError, "exceeded the size limit"
        ):
            _read_bounded_response(response)

    def test_rejects_missing_response_body(self):
        response = type("Response", (), {"headers": {"content-type": "application/json", }, "body": None})()
        with self.assertRaisesRegex(
            CloudflareBotServiceError, "empty response"
        ):
            _read_bounded_response(response)

    def test_streaming_response_limit_cancels_oversized_body(self):
        class Reader:
            def __init__(self):
                self.parts = iter(
                    (
                        types.SimpleNamespace(done=False, value=b"a" * 65536),
                        types.SimpleNamespace(done=False, value=b"b"),
                    )
                )
                self.cancelled = False

            def read(self):
                return next(self.parts)

            def cancel(self):
                self.cancelled = True

        reader = Reader()
        response = type(
            "Response",
            (),
            {
                "headers": {"content-type": "application/json", },
                "body": type("Body", (), {"getReader": lambda _self: reader})(),
            },
        )()

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        with patch("bot_service_client.Uint8Array", ByteArray):
            with self.assertRaisesRegex(
                CloudflareBotServiceError, "exceeded the size limit"
            ):
                _read_bounded_response(response)
        self.assertTrue(reader.cancelled)


    def test_streaming_limit_is_enforced_when_content_length_underreports(self):
        class Reader:
            def __init__(self):
                self.parts = iter(
                    (
                        types.SimpleNamespace(done=False, value=b"a" * 65536),
                        types.SimpleNamespace(done=False, value=b"b"),
                    )
                )
                self.cancelled = False

            def read(self):
                return next(self.parts)

            def cancel(self):
                self.cancelled = True

        reader = Reader()
        response = type(
            "Response",
            (),
            {
                "headers": {"content-type": "application/json", "content-length": "1"},
                "body": type("Body", (), {"getReader": lambda _self: reader})(),
            },
        )()

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        with patch("bot_service_client.Uint8Array", ByteArray):
            with self.assertRaisesRegex(
                CloudflareBotServiceError, "exceeded the size limit"
            ):
                _read_bounded_response(response)
        self.assertTrue(reader.cancelled)

    def test_streaming_response_accepts_body_at_exact_limit(self):
        class Reader:
            def __init__(self):
                self.parts = iter(
                    (
                        types.SimpleNamespace(done=False, value=b"a" * 32768),
                        types.SimpleNamespace(done=False, value=b"b" * 32768),
                        types.SimpleNamespace(done=True, value=None),
                    )
                )

            def read(self):
                return next(self.parts)

        reader = Reader()
        response = type(
            "Response",
            (),
            {
                "headers": {"content-type": "application/json", "content-length": "65536"},
                "body": type("Body", (), {"getReader": lambda _self: reader})(),
            },
        )()

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        with patch("bot_service_client.Uint8Array", ByteArray):
            result = _read_bounded_response(response)
        self.assertEqual(len(result), 65536)
        self.assertEqual(result, b"a" * 32768 + b"b" * 32768)


    def test_worker_client_rejects_malformed_response_payloads(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class Reader:
            def __init__(self, value):
                self.value = value
                self.read_done = False

            def read(self):
                if self.read_done:
                    return types.SimpleNamespace(done=True, value=None)
                self.read_done = True
                return types.SimpleNamespace(done=False, value=self.value)

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        for raw_payload in (b"{not-json", bytes((255,))):
            with self.subTest(raw_payload=raw_payload):
                reader = Reader(raw_payload)
                response = type(
                    "Response",
                    (),
                    {
                        "status": 200,
                        "headers": {"content-type": "application/json", "content-length": str(len(raw_payload))},
                        "body": type("Body", (), {"getReader": lambda _self: reader})(),
                    },
                )()
                with patch("bot_service_client.fetch", return_value=response):
                    with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                        with patch("bot_service_client.Uint8Array", ByteArray):
                            with self.assertRaisesRegex(
                                CloudflareBotServiceError, "request failed"
                            ):
                                client._dispatch("health_snapshot", [], dict)


    def test_worker_client_rejects_duplicate_json_object_keys(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class Reader:
            def __init__(self, value):
                self.value = value
                self.read_done = False

            def read(self):
                if self.read_done:
                    return types.SimpleNamespace(done=True, value=None)
                self.read_done = True
                return types.SimpleNamespace(done=False, value=self.value)

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        payloads = (
            b'{"ok":false,"ok":true,"result":{}}',
            b'{"ok":true,"result":{"status":"alive","status":"dead"}}',
            b'{"ok":true,"result":{"value":NaN}}',
            b'{"ok":true,"result":{"value":Infinity}}',
            b'{"ok":true,"result":{"value":-Infinity}}',
        )
        for raw_payload in payloads:
            with self.subTest(raw_payload=raw_payload):
                reader = Reader(raw_payload)
                response = type(
                    "Response",
                    (),
                    {
                        "status": 200,
                        "headers": {"content-type": "application/json", "content-length": str(len(raw_payload))},
                        "body": type("Body", (), {"getReader": lambda _self: reader})(),
                    },
                )()
                with patch("bot_service_client.fetch", return_value=response):
                    with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                        with patch("bot_service_client.Uint8Array", ByteArray):
                            with self.assertRaisesRegex(
                                CloudflareBotServiceError, "request failed"
                            ):
                                client._dispatch("health_snapshot", [], dict)

    def test_worker_client_rejects_boolean_member_warning_count(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        raw_payload = b'{"ok":true,"result":true}'

        class Reader:
            def __init__(self):
                self.read_done = False

            def read(self):
                if self.read_done:
                    return types.SimpleNamespace(done=True, value=None)
                self.read_done = True
                return types.SimpleNamespace(done=False, value=raw_payload)

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        reader = Reader()
        response = type(
            "Response",
            (),
            {
                "status": 200,
                "headers": {"content-type": "application/json", "content-length": str(len(raw_payload))},
                "body": type("Body", (), {"getReader": lambda _self: reader})(),
            },
        )()
        with patch("bot_service_client.fetch", return_value=response):
            with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                with patch("bot_service_client.Uint8Array", ByteArray):
                    with self.assertRaisesRegex(
                        CloudflareBotServiceError, "invalid response"
                    ):
                        client._dispatch("api_member_warnings", ["123", "456"], int)

    def test_worker_client_requires_exact_response_envelope(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class Reader:
            def __init__(self, value):
                self.value = value
                self.read_done = False

            def read(self):
                if self.read_done:
                    return types.SimpleNamespace(done=True, value=None)
                self.read_done = True
                return types.SimpleNamespace(done=False, value=self.value)

        class ByteArray:
            @staticmethod
            def new(value):
                return type("Bytes", (), {"to_bytes": lambda _self: bytes(value)})()

        payloads = (
            b'{"ok":true,"result":{},"extra":false}',
            b'{"ok":true}',
            b'{"result":{}}',
        )
        for raw_payload in payloads:
            with self.subTest(raw_payload=raw_payload):
                reader = Reader(raw_payload)
                response = type(
                    "Response",
                    (),
                    {
                        "status": 200,
                        "headers": {"content-type": "application/json", "content-length": str(len(raw_payload))},
                        "body": type("Body", (), {"getReader": lambda _self: reader})(),
                    },
                )()
                with patch("bot_service_client.fetch", return_value=response):
                    with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                        with patch("bot_service_client.Uint8Array", ByteArray):
                            with self.assertRaisesRegex(
                                CloudflareBotServiceError, "invalid response"
                            ):
                                client._dispatch("health_snapshot", [], dict)

    def test_worker_client_rejects_non_ok_status_without_reading_body(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class UnreadableBody:
            def getReader(self):
                raise AssertionError("non-OK response body must not be read")

        for status in (204, 206, 400, 429, 500, 503):
            with self.subTest(status=status):
                response = type(
                    "Response",
                    (),
                    {"status": status, "body": UnreadableBody()},
                )()
                with patch("bot_service_client.fetch", return_value=response):
                    with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                        with self.assertRaisesRegex(
                            CloudflareBotServiceError, "returned an error"
                        ):
                            client._dispatch("health_snapshot", [], dict)


    def test_worker_client_rejects_noncanonical_http_status_values(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class UnreadableBody:
            def getReader(self):
                raise AssertionError("invalid status response body must not be read")

        for status in (200.5, "200", True, float("nan"), float("inf")):
            with self.subTest(status=status):
                response = type(
                    "Response",
                    (),
                    {"status": status, "body": UnreadableBody()},
                )()
                with patch("bot_service_client.fetch", return_value=response):
                    with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                        with self.assertRaisesRegex(
                            CloudflareBotServiceError, "returned an error"
                        ):
                            client._dispatch("health_snapshot", [], dict)


    def test_worker_client_disables_redirects_and_cache(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class UnreadableBody:
            def getReader(self):
                raise AssertionError("error response body must not be read")

        response = type(
            "Response",
            (),
            {"status": 503, "body": UnreadableBody()},
        )()
        with patch("bot_service_client.fetch", return_value=response) as fetch_mock:
            with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                with self.assertRaisesRegex(
                    CloudflareBotServiceError, "returned an error"
                ):
                    client._dispatch("health_snapshot", [], dict)

        fetch_mock.assert_called_once()
        request_url = fetch_mock.call_args.args[0]
        request_options = fetch_mock.call_args.kwargs
        self.assertEqual(
            request_url,
            "https://bot.example.com/internal/v1/dispatch",
        )
        self.assertEqual(request_options.get("method"), "POST")
        self.assertEqual(request_options.get("redirect"), "manual")
        self.assertEqual(request_options.get("cache"), "no-store")

    def test_worker_client_rejects_redirect_responses_without_reading_body(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        class UnreadableBody:
            def getReader(self):
                raise AssertionError("redirect response body must not be read")

        response = type(
            "Response",
            (),
            {"status": 302, "body": UnreadableBody()},
        )()

        with patch("bot_service_client.fetch", return_value=response):
            with patch("bot_service_client.run_sync", side_effect=lambda value: value):
                with self.assertRaisesRegex(
                    CloudflareBotServiceError, "returned an error"
                ):
                    client._dispatch("health_snapshot", [], dict)

    def test_worker_client_rejects_unreviewed_mutations_before_network(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        unreviewed_mutations = (
            "api_ban_member",
            "api_kick_member",
            "api_warn_member",
            "api_update_config",
            "public_set_global_lock",
            "verify_mark_used",
        )
        for method in unreviewed_mutations:
            with self.subTest(method=method):
                with self.assertRaisesRegex(ValueError, "Unsupported internal BotService operation"):
                    client._dispatch(method, [], bool)
        workers_stub.fetch.assert_not_called()

    def test_session_interface_advertises_cloudflare_factory_security_contract(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=Mock(),
            key_getter=lambda _version: b"k" * 32,
        )
        self.assertIs(interface.nexus_server_side_sessions, True)
        self.assertIs(interface.nexus_opaque_cookie_sessions, True)
        self.assertIs(interface.nexus_encrypted_session_payloads, True)
        for hook in ("open_session", "save_session", "consume_oauth_state", "rotate_session", "revoke_session"):
            self.assertTrue(callable(getattr(interface, hook)))

    def test_open_session_fails_closed_when_returned_revision_is_malformed(self):
        from flask import Flask
        from types import SimpleNamespace

        sid = "S" * 43
        row = {
            "ciphertext_hex": "aa" * 18,
            "nonce_hex": "bb" * 12,
            "key_version": 1,
            "created_at": 1000,
            "expires_at": 5000,
            "idle_expires_at": 2000,
            "revision": 4,
        }

        class Statement:
            def __init__(self, sql):
                self.sql = sql

            def bind(self, *params):
                return self

            def first(self):
                if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
                    return dict(row)
                return {"revision": "5"}

        class Database:
            def prepare(self, sql):
                return Statement(sql)

        interface = D1SessionInterface(
            db_getter=Database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        request = SimpleNamespace(cookies={"__Host-nexus_session": sid})
        with patch("d1_session_interface.time.time", return_value=1000):
            with patch("d1_session_interface.aes_gcm_decrypt", return_value=b'{"user_id":"123"}'):
                with patch.object(
                    interface, "_encrypt",
                    return_value=(interface._digest(sid), "cc" * 18, "dd" * 12, 2),
                ):
                    opened = interface.open_session(app, request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)


    def test_open_session_rejects_unexpected_but_integer_returned_revision(self):
        from flask import Flask
        from types import SimpleNamespace

        sid = "S" * 43
        row = {
            "ciphertext_hex": "aa" * 18,
            "nonce_hex": "bb" * 12,
            "key_version": 1,
            "created_at": 1000,
            "expires_at": 5000,
            "idle_expires_at": 2000,
            "revision": 4,
        }

        class Statement:
            def __init__(self, sql):
                self.sql = sql

            def bind(self, *params):
                return self

            def first(self):
                if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
                    return dict(row)
                return {"revision": 6}

        class Database:
            def prepare(self, sql):
                return Statement(sql)

        interface = D1SessionInterface(
            db_getter=Database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "__Host-nexus_session"
        request = SimpleNamespace(cookies={"__Host-nexus_session": sid})
        with patch("d1_session_interface.time.time", return_value=1000):
            with patch("d1_session_interface.aes_gcm_decrypt", return_value=b'{"user_id":"123"}'):
                with patch.object(
                    interface, "_encrypt",
                    return_value=(interface._digest(sid), "cc" * 18, "dd" * 12, 2),
                ):
                    opened = interface.open_session(app, request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertFalse(opened)


    def test_open_session_reencrypts_old_key_with_active_key(self):
        from flask import Flask, request

        keys = {1: b"a" * 32, 2: b"b" * 32}
        requested_versions = []

        def key_getter(version):
            requested_versions.append(version)
            if version not in keys:
                raise ValueError("session key version unavailable")
            return keys[version]

        # A deterministic authenticated-encryption stand-in keeps this test
        # host-runnable while proving that a ciphertext cannot be opened with
        # the wrong key version.
        def encrypt(raw_key, nonce, plaintext, additional_data):
            return raw_key[:1] + plaintext

        def decrypt(raw_key, nonce, ciphertext, additional_data):
            if not ciphertext or ciphertext[:1] != raw_key[:1]:
                raise ValueError("authentication failed")
            return ciphertext[1:]

        sid = "S" * 43
        session_hash = D1SessionInterface._digest(sid)

        class Statement:
            def __init__(self, database, sql):
                self.database = database
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
                    return dict(self.database.row)
                if "RETURNING revision" not in self.sql:
                    raise AssertionError(f"Unexpected D1 query: {self.sql}")
                (
                    ciphertext_hex, nonce_hex, key_version, idle_expires_at,
                    target_hash, expected_revision, expected_idle, now_a, now_b,
                ) = self.params
                row = self.database.row
                if (
                    target_hash != row["session_hash"]
                    or expected_revision != row["revision"]
                    or expected_idle != row["idle_expires_at"]
                    or row["expires_at"] <= now_a
                    or row["idle_expires_at"] <= now_b
                ):
                    return None
                row.update(
                    ciphertext_hex=ciphertext_hex,
                    nonce_hex=nonce_hex,
                    key_version=key_version,
                    idle_expires_at=idle_expires_at,
                    revision=row["revision"] + 1,
                )
                return {"revision": row["revision"]}

        class Database:
            def __init__(self):
                self.row = None

            def prepare(self, sql):
                return Statement(self, sql)

        database = Database()
        old_interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=1,
            idle_timeout=900,
            absolute_timeout=4000,
        )
        active_interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=key_getter,
            active_key_version=2,
            idle_timeout=900,
            absolute_timeout=4000,
        )

        with patch("d1_session_interface.aes_gcm_encrypt", side_effect=encrypt):
            with patch("d1_session_interface.aes_gcm_decrypt", side_effect=decrypt):
                with patch("d1_session_interface.time.time", return_value=1500):
                    (
                        stored_hash, ciphertext_hex, nonce_hex, stored_version
                    ) = old_interface._encrypt(
                        sid,
                        {"user_id": "123", "role": "member"},
                        created_at=1000,
                        expires_at=5000,
                        idle_expires_at=2000,
                    )
                    database.row = {
                        "session_hash": stored_hash,
                        "ciphertext_hex": ciphertext_hex,
                        "nonce_hex": nonce_hex,
                        "key_version": stored_version,
                        "created_at": 1000,
                        "expires_at": 5000,
                        "idle_expires_at": 2000,
                        "revision": 7,
                    }
                    self.assertEqual(stored_hash, session_hash)
                    self.assertEqual(database.row["key_version"], 1)

                    app = Flask(__name__)
                    app.config["SESSION_COOKIE_NAME"] = "nexus_session"
                    with app.test_request_context(
                        "/",
                        headers={"Cookie": f"nexus_session={sid}"},
                    ):
                        opened = active_interface.open_session(app, request)

                    self.assertEqual(dict(opened), {"user_id": "123", "role": "member"})
                    self.assertEqual(opened.revision, 8)
                    self.assertEqual(database.row["key_version"], 2)
                    self.assertEqual(
                        bytes.fromhex(database.row["ciphertext_hex"])[:1], b"b"
                    )

                    # Simulate retirement of key v1: a fresh adapter only has
                    # the active key and must still recover the migrated session.
                    active_only_versions = []

                    def active_only_key_getter(version):
                        active_only_versions.append(version)
                        if version != 2:
                            raise ValueError("retired key must not be used")
                        return keys[2]

                    active_only_interface = D1SessionInterface(
                        db_getter=lambda: database,
                        awaiter=lambda value: value,
                        key_getter=active_only_key_getter,
                        active_key_version=2,
                        idle_timeout=900,
                        absolute_timeout=4000,
                    )
                    with app.test_request_context(
                        "/",
                        headers={"Cookie": f"nexus_session={sid}"},
                    ):
                        reopened = active_only_interface.open_session(app, request)

        self.assertEqual(dict(reopened), {"user_id": "123", "role": "member"})
        self.assertEqual(active_only_versions, [2, 2])
        self.assertEqual(database.row["key_version"], 2)
        self.assertEqual(database.row["revision"], 9)

    def test_open_session_fails_closed_without_overwriting_concurrent_revision(self):
        from flask import Flask, request

        sid = "S" * 43
        concurrent_row = {
            "session_hash": D1SessionInterface._digest(sid),
            "ciphertext_hex": "aa" * 18,
            "nonce_hex": "bb" * 12,
            "key_version": 1,
            "created_at": 1000,
            "expires_at": 5000,
            "idle_expires_at": 2000,
            "revision": 4,
        }

        class Statement:
            def __init__(self, database, sql):
                self.database = database
                self.sql = sql

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                if self.sql.lstrip().startswith("SELECT ciphertext_hex"):
                    return dict(self.database.row)
                if "UPDATE spike_flask_sessions" not in self.sql:
                    raise AssertionError(f"Unexpected D1 query: {self.sql}")

                # Another request commits first after this request's SELECT.
                # The stale compare-and-swap must not replace its ciphertext.
                self.database.row.update(
                    ciphertext_hex="cc" * 18,
                    nonce_hex="dd" * 12,
                    key_version=2,
                    idle_expires_at=2500,
                    revision=5,
                )
                return None

        class Database:
            def __init__(self, row):
                self.row = dict(row)

            def prepare(self, sql):
                return Statement(self, sql)

        database = Database(concurrent_row)
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
            active_key_version=2,
            idle_timeout=900,
            absolute_timeout=4000,
        )
        app = Flask(__name__)
        app.config["SESSION_COOKIE_NAME"] = "nexus_session"

        with patch("d1_session_interface.time.time", return_value=1500):
            with patch(
                "d1_session_interface.aes_gcm_decrypt",
                return_value=b'{"user_id":"123","role":"member"}',
            ):
                with patch.object(
                    interface,
                    "_encrypt",
                    return_value=("a" * 64, "ee" * 18, "ff" * 12, 2),
                ) as encrypt:
                    with app.test_request_context(
                        "/",
                        headers={"Cookie": f"nexus_session={sid}"},
                    ):
                        opened = interface.open_session(app, request)

        self.assertTrue(opened.unavailable)
        self.assertFalse(opened.invalid)
        self.assertEqual(database.row["ciphertext_hex"], "cc" * 18)
        self.assertEqual(database.row["nonce_hex"], "dd" * 12)
        self.assertEqual(database.row["key_version"], 2)
        self.assertEqual(database.row["idle_expires_at"], 2500)
        self.assertEqual(database.row["revision"], 5)
        encrypt.assert_called_once()

    def test_session_aad_authenticates_absolute_lifetime_metadata(self):
        session_hash = "a" * 64
        original = D1SessionInterface._aad(session_hash, 2, 100, 200, 180)
        self.assertNotEqual(
            original, D1SessionInterface._aad(session_hash, 2, 101, 200, 180)
        )
        self.assertNotEqual(
            original, D1SessionInterface._aad(session_hash, 2, 100, 201, 180)
        )
        self.assertNotEqual(original, D1SessionInterface._aad(session_hash, 2, 100, 200, 181))

    def test_session_payload_rejects_duplicate_json_keys(self):
        payloads = (
            b'{"user_id":"123","user_id":"456"}',
            b'{"profile":{"name":"first","name":"second"}}',
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(ValueError, "duplicate session JSON key"):
                    _decode_session_payload(payload)

    def test_session_payload_rejects_nonfinite_json_constants(self):
        for payload in (b'{"value":NaN}', b'{"value":Infinity}', b'{"value":-Infinity}'):
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(ValueError, "non-finite session JSON constant"):
                    _decode_session_payload(payload)

    def test_session_encryption_rejects_nonfinite_values(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=Mock(),
            key_getter=lambda _version: b"k" * 32,
        )
        with self.assertRaisesRegex(ValueError, "Out of range float values"):
            interface._encrypt(
                "S" * 43,
                {"value": float("nan")},
                created_at=100,
                expires_at=200,
                idle_expires_at=180,
            )

    def test_session_encryption_rejects_future_creation_timestamp(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=Mock(),
            key_getter=lambda _version: b"k" * 32,
        )
        with patch("d1_session_interface.time.time", return_value=150):
            with self.assertRaisesRegex(ValueError, "creation timestamp is in the future"):
                interface._encrypt(
                    "S" * 43,
                    {"user_id": "123"},
                    created_at=151,
                    expires_at=300,
                    idle_expires_at=250,
                )

    def test_session_encryption_accepts_creation_timestamp_at_now(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=Mock(),
            key_getter=lambda _version: b"k" * 32,
        )
        with (
            patch("d1_session_interface.time.time", return_value=150),
            patch("d1_session_interface.aes_gcm_encrypt", return_value=b"ciphertext"),
        ):
            session_hash, ciphertext_hex, nonce_hex, key_version = interface._encrypt(
                "S" * 43,
                {"user_id": "123"},
                created_at=150,
                expires_at=300,
                idle_expires_at=250,
            )
        self.assertEqual(session_hash, interface._digest("S" * 43))
        self.assertTrue(ciphertext_hex)
        self.assertEqual(len(nonce_hex), 24)
        self.assertEqual(key_version, interface.active_key_version)

    def test_accepts_canonical_oauth_state(self):
        state = "A" * 43
        self.assertTrue(D1SessionInterface._valid_oauth_state(state))

    def test_rejects_malformed_oauth_state(self):
        invalid_values = (
            None,
            "",
            "A" * 42,
            "A" * 44,
            "é" * 43,
            "A" * 42 + "!",
            "A" * 21 + " " + "A" * 21,
            123,
            True,
        )
        for value in invalid_values:
            with self.subTest(value=value):
                self.assertFalse(D1SessionInterface._valid_oauth_state(value))

    def test_accepts_fresh_oauth_state_timestamps(self):
        self.assertTrue(
            D1SessionInterface._fresh_oauth_state_timestamp(950.0, now=1000.0)
        )
        self.assertTrue(
            D1SessionInterface._fresh_oauth_state_timestamp(1020.0, now=1000.0)
        )

    def test_rejects_stale_or_future_oauth_state_timestamps(self):
        for value in (399.0, 1031.0, True, False, float("nan"), float("inf"), "950"):
            with self.subTest(value=value):
                self.assertFalse(
                    D1SessionInterface._fresh_oauth_state_timestamp(
                        value, now=1000.0
                    )
                )

    def test_rejects_extremely_large_oauth_state_timestamps_without_overflow(self):
        for value in (10**1000, -(10**1000)):
            with self.subTest(value_sign="positive" if value > 0 else "negative"):
                self.assertFalse(
                    D1SessionInterface._fresh_oauth_state_timestamp(
                        value, now=1000.0
                    )
                )

    def test_consume_oauth_state_fails_closed_when_returned_revision_is_malformed(self):
        class Statement:
            def bind(self, *params):
                return self

            def first(self):
                return {"revision": "4"}

        class Database:
            def prepare(self, _sql):
                return Statement()

        interface = D1SessionInterface(
            db_getter=Database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        state = "A" * 43
        session = D1ServerSession(
            {
                "oauth_state": state,
                "oauth_state_created_at": 950.0,
                "oauth_code_verifier": "v" * 86,
                "user_id": "123",
            },
            sid="S" * 43,
            revision=3,
            created_at=100,
            expires_at=2000,
            idle_expires_at=1900,
        )
        with patch("d1_session_interface.time.time", return_value=1000.0):
            with patch.object(
                interface, "_encrypt",
                return_value=(interface._digest(session.sid), "aa" * 32, "bb" * 12, 2),
            ):
                with self.assertRaisesRegex(
                    SessionStorageUnavailable, "D1 OAuth state consumption failed"
                ):
                    interface.consume_oauth_state(session, state)

        self.assertEqual(session.get("oauth_state"), state)
        self.assertEqual(session.get("oauth_code_verifier"), "v" * 86)
        self.assertEqual(session.get("user_id"), "123")
        self.assertEqual(session.revision, 3)
        self.assertFalse(session.modified)


    def test_consume_oauth_state_rejects_invalid_values_before_d1_access(self):
        cases = (
            ("malformed state", "!" * 43, 950.0),
            ("expired timestamp", "A" * 43, 399.0),
            ("future timestamp", "A" * 43, 1031.0),
            ("boolean timestamp", "A" * 43, True),
        )
        for label, state, created_at in cases:
            with self.subTest(case=label):
                db_getter = Mock()
                awaiter = Mock()
                interface = D1SessionInterface(
                    db_getter=db_getter,
                    awaiter=awaiter,
                    key_getter=lambda _version: b"k" * 32,
                )
                session = D1ServerSession(
                    {
                        "oauth_state": state,
                        "oauth_state_created_at": created_at,
                        "oauth_code_verifier": "v" * 86,
                    },
                    sid="S" * 43,
                    revision=0,
                )
                with patch("d1_session_interface.time.time", return_value=1000.0):
                    with patch.object(interface, "_encrypt") as encrypt:
                        self.assertFalse(
                            interface.consume_oauth_state(session, "A" * 43)
                        )
                db_getter.assert_not_called()
                awaiter.assert_not_called()
                encrypt.assert_not_called()
                self.assertEqual(session.get("oauth_code_verifier"), "v" * 86)

    def test_consume_oauth_state_encryption_failure_is_storage_unavailable(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=Mock(),
            key_getter=lambda _version: b"k" * 32,
        )
        state = "A" * 43
        session = D1ServerSession(
            {
                "oauth_state": state,
                "oauth_state_created_at": 950.0,
                "oauth_code_verifier": "v" * 86,
                "user_id": "123",
            },
            sid="S" * 43,
            revision=3,
            created_at=100,
            expires_at=2000,
        )
        with patch("d1_session_interface.time.time", return_value=1000.0):
            with patch.object(interface, "_encrypt", side_effect=ValueError("key unavailable")):
                with self.assertRaisesRegex(
                    SessionStorageUnavailable, "D1 OAuth state consumption failed"
                ):
                    interface.consume_oauth_state(session, state)

        interface._db_getter.assert_not_called()
        interface._awaiter.assert_not_called()
        self.assertEqual(session.get("oauth_state"), state)
        self.assertEqual(session.get("oauth_code_verifier"), "v" * 86)
        self.assertEqual(session.get("user_id"), "123")
        self.assertEqual(session.revision, 3)
        self.assertFalse(session.modified)


    def test_rotate_session_atomically_replaces_the_session_id(self):
        class Statement:
            def __init__(self, sql):
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                return {"session_hash": new_hash}

        class Database:
            def __init__(self):
                self.statements = []
                self.batches = []

            def prepare(self, sql):
                statement = Statement(sql)
                self.statements.append(statement)
                return statement

            def batch(self, statements):
                self.batches.append(statements)
                return []

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        session = D1ServerSession(
            {"user_id": "123", "role": "member"},
            sid="S" * 43,
            revision=4,
            created_at=100,
            expires_at=2000,
            idle_expires_at=1800,
        )
        new_hash = "b" * 64
        with patch("d1_session_interface.secrets.token_urlsafe", return_value="N" * 43):
            with patch("d1_session_interface.time.time", return_value=1000):
                with patch.object(
                    interface, "_encrypt", return_value=(new_hash, "aa" * 18, "bb" * 12, 2)
                ):
                    interface.rotate_session(session)

        self.assertEqual(len(database.batches), 1)
        self.assertEqual(len(database.batches[0]), 2)
        revoke, insert = database.batches[0]
        self.assertIn("UPDATE spike_flask_sessions", revoke.sql)
        self.assertIn("rotated_to = ?", revoke.sql)
        self.assertIn("revision = ?", revoke.sql)
        self.assertIn("INSERT INTO spike_flask_sessions", insert.sql)
        self.assertIn("WHERE EXISTS", insert.sql)
        self.assertEqual(revoke.params[0], 1000)
        self.assertEqual(revoke.params[2], interface._digest("S" * 43))
        self.assertEqual(revoke.params[-1], 4)
        self.assertEqual(session.sid, "N" * 43)
        self.assertEqual(session.revision, 0)
        self.assertEqual(session.created_at, 1000)
        self.assertEqual(session.expires_at, 87400)
        self.assertTrue(session.modified)

    def test_rotate_session_fails_closed_when_replacement_is_not_committed(self):
        class Statement:
            def __init__(self, sql):
                self.sql = sql

            def bind(self, *params):
                return self

            def first(self):
                return None

        class Database:
            def prepare(self, sql):
                return Statement(sql)

            def batch(self, statements):
                self.statements = statements
                return []

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        session = D1ServerSession(
            {"user_id": "123"}, sid="S" * 43, revision=2,
            created_at=100, expires_at=5000, idle_expires_at=4000,
        )
        original_sid = session.sid
        with patch("d1_session_interface.secrets.token_urlsafe", return_value="N" * 43):
            with patch("d1_session_interface.time.time", return_value=1000):
                with patch.object(
                    interface, "_encrypt", return_value=("b" * 64, "aa" * 18, "bb" * 12, 2)
                ):
                    with self.assertRaisesRegex(
                        SessionStorageUnavailable, "D1 session rotation was not committed"
                    ):
                        interface.rotate_session(session)
        self.assertEqual(session.sid, original_sid)
        self.assertEqual(session.revision, 2)

    def test_revoke_session_uses_only_the_hashed_session_identifier(self):
        class Statement:
            def __init__(self, sql):
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                return {"revision": 3}

        class Database:
            def prepare(self, sql):
                self.statement = Statement(sql)
                return self.statement

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        session = D1ServerSession(
            {"user_id": "123"}, sid="S" * 43, revision=2,
            created_at=100, expires_at=5000, idle_expires_at=4000,
        )
        with patch("d1_session_interface.time.time", return_value=1234):
            with patch.object(
                interface, "_encrypt", return_value=(
                    interface._digest("S" * 43), "aa" * 18, "bb" * 12, 2
                )
            ):
                interface.revoke_session(session)

        self.assertIn("UPDATE spike_flask_sessions", database.statement.sql)
        self.assertIn("session_hash = ?", database.statement.sql)
        self.assertIn("ciphertext_hex = ?", database.statement.sql)
        self.assertIn("revoked_at = ?", database.statement.sql)
        self.assertNotIn("sid", database.statement.sql.lower())
        self.assertEqual(
            database.statement.params,
            ("aa" * 18, "bb" * 12, 2, 1234, interface._digest("S" * 43)),
        )

    def test_revocation_aad_binds_the_exact_timestamp_and_active_state(self):
        interface = D1SessionInterface(
            db_getter=lambda: None,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        captured = []

        def encrypt(_key, _nonce, _plaintext, additional_data):
            captured.append(additional_data)
            return b"c" * 32

        with patch("d1_session_interface.time.time", return_value=1234):
            with patch("d1_session_interface.aes_gcm_encrypt", side_effect=encrypt):
                interface._encrypt(
                    "S" * 43,
                    {"user_id": "123"},
                    created_at=100,
                    expires_at=5000,
                    idle_expires_at=4000,
                    revoked_at=1234,
                )

        session_hash = interface._digest("S" * 43)
        self.assertEqual(
            captured,
            [interface._revocation_aad(session_hash, 2, 100, 5000, 4000, 1234)],
        )
        self.assertNotEqual(
            captured[0], interface._aad(session_hash, 2, 100, 5000, 4000)
        )
        self.assertNotEqual(
            captured[0], interface._revocation_aad(session_hash, 2, 100, 5000, 4000, 1235)
        )

    def test_accepts_valid_metadata(self):
        row = {"created_at": 100, "expires_at": 200, "idle_expires_at": 180, "revision": 0}
        self.assertEqual(D1SessionInterface._session_metadata(row, now=150), (100, 200, 180, 0))

    def test_rejects_non_integer_metadata(self):
        for field in ("created_at", "expires_at", "idle_expires_at", "revision"):
            for value in ("100", 100.0, True):
                with self.subTest(field=field, value=value):
                    row = {"created_at": 100, "expires_at": 200, "idle_expires_at": 180, "revision": 0}
                    row[field] = value
                    with self.assertRaises(ValueError):
                        D1SessionInterface._session_metadata(row, now=150)

    def test_rejects_negative_revision(self):
        with self.assertRaises(ValueError):
            D1SessionInterface._session_metadata(
                {"created_at": 100, "expires_at": 200, "idle_expires_at": 180, "revision": -1}, now=150
            )

    def test_rejects_inconsistent_or_expired_timestamps(self):
        rows = (
            {"created_at": 151, "expires_at": 300, "idle_expires_at": 250, "revision": 0},
            {"created_at": 200, "expires_at": 200, "idle_expires_at": 180, "revision": 0},
            {"created_at": 201, "expires_at": 200, "idle_expires_at": 180, "revision": 0},
            {"created_at": 100, "expires_at": 150, "idle_expires_at": 140, "revision": 0},
            {"created_at": 100, "expires_at": 200, "idle_expires_at": 201, "revision": 0},
            {"created_at": 100, "expires_at": 200, "idle_expires_at": 150, "revision": 0},
        )
        for row in rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                D1SessionInterface._session_metadata(row, now=150)

    def test_accepts_canonical_hex_fields(self):
        row = {"ciphertext_hex": "ab" * 18, "nonce_hex": "cd" * 12}
        self.assertEqual(
            D1SessionInterface._row_hex(
                row, "ciphertext_hex", minimum_bytes=18, maximum_bytes=16400
            ),
            bytes.fromhex("ab" * 18),
        )
        self.assertEqual(
            D1SessionInterface._row_hex(
                row, "nonce_hex", minimum_bytes=12, maximum_bytes=12
            ),
            bytes.fromhex("cd" * 12),
        )

    def test_rejects_noncanonical_hex_fields(self):
        invalid_values = ("", "a", "AA" * 12, "aa bb" + "00" * 10, "zz" * 12, None)
        for value in invalid_values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                D1SessionInterface._row_hex(
                    {"nonce_hex": value},
                    "nonce_hex",
                    minimum_bytes=12,
                    maximum_bytes=12,
                )

    def test_rejects_hex_fields_outside_length_bounds(self):
        for value in ("ab" * 11, "ab" * 13):
            with self.subTest(length=len(value)), self.assertRaises(ValueError):
                D1SessionInterface._row_hex(
                    {"nonce_hex": value},
                    "nonce_hex",
                    minimum_bytes=12,
                    maximum_bytes=12,
                )


    def test_worker_client_rejects_invalid_api_key_auth_arguments_before_fetch(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )

        with patch("bot_service_client.fetch") as fetch_mock:
            self.assertIsNone(client.api_authenticate_key("é", "123"))
            for invalid_key in (
                "bad key",
                "bad\tkey",
                "bad\nkey",
                "bad\rkey",
                "bad\x00key",
                "bad\x1fkey",
                "bad\x7fkey",
            ):
                with self.subTest(api_key=repr(invalid_key)):
                    with self.assertRaisesRegex(ValueError, "Invalid API key authentication arguments"):
                        client.api_authenticate_key(invalid_key, "123")
            self.assertIsNone(client.api_authenticate_key("x" * 513, "123"))
            with self.assertRaisesRegex(ValueError, "Invalid API key guild ID"):
                client.api_authenticate_key("valid-key", "not-decimal")
            with self.assertRaisesRegex(ValueError, "Invalid API key authentication arguments"):
                client._dispatch(
                    "api_authenticate_key",
                    ["valid-key", "not-decimal"],
                    (str, type(None)),
                )

        fetch_mock.assert_not_called()


    def test_worker_client_rejects_unreviewed_operations_before_fetch(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        unreviewed_operations = (
            "api_ban_member",
            "api_kick_member",
            "api_mute_member",
            "api_warn_member",
            "api_update_config",
            "public_set_global_lock",
            "verify_mark_used",
            "api_get_appeal",
            "dashboard_calendar_insert_event",
            "api_handle_github_release",
        )

        with patch("bot_service_client.fetch") as fetch_mock:
            for method in unreviewed_operations:
                with self.subTest(method=method):
                    with self.assertRaisesRegex(
                        ValueError, "Unsupported internal BotService operation"
                    ):
                        client._dispatch(method, [], dict)

        fetch_mock.assert_not_called()


    def test_real_d1_session_interface_is_accepted_by_cloudflare_factory(self):
        # Exercise the actual adapter/factory contract, not a duck-typed fake.
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from web.app_factory import create_cloudflare_web_app

        interface = D1SessionInterface(
            db_getter=lambda: None,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = create_cloudflare_web_app(
            session_interface=interface,
            config={"SECRET_KEY": "cloudflare-factory-test-secret"},
            environ={},
        )

        self.assertIs(app.session_interface, interface)
        self.assertEqual(app.config["SESSION_COOKIE_NAME"], "__Host-nexus_session")
        self.assertIsNone(app.config["SESSION_COOKIE_DOMAIN"])
        self.assertEqual(app.config["SESSION_COOKIE_PATH"], "/")
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
        self.assertTrue(app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertFalse(app.config["SESSION_REFRESH_EACH_REQUEST"])


    def test_expired_session_cookie_deletion_preserves_configured_domain(self):
        from flask import Flask

        interface = D1SessionInterface(
            db_getter=lambda: None,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config.update(
            SESSION_COOKIE_NAME="nexus_session",
            SESSION_COOKIE_DOMAIN="example.com",
            SESSION_COOKIE_SECURE=True,
        )
        response = app.response_class()
        session = D1ServerSession(
            {"user_id": "123"},
            sid="S" * 43,
            new=False,
            created_at=100,
            expires_at=999,
            idle_expires_at=900,
        )
        session.modified = True

        with patch("d1_session_interface.time.time", return_value=1000):
            interface.save_session(app, session, response)

        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("nexus_session=", cookie)
        self.assertIn("Domain=example.com", cookie)
        self.assertIn("Max-Age=0", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_save_session_sets_secure_opaque_cookie_without_session_payload(self):
        from flask import Flask

        database = Mock()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)
        app.config.update(
            SESSION_COOKIE_NAME="__Host-nexus_session",
            SESSION_COOKIE_DOMAIN=None,
            SESSION_COOKIE_SECURE=True,
        )
        response = app.response_class()
        session = D1ServerSession(
            {"user_id": "123", "access_token": "do-not-put-this-in-cookie"},
            sid="S" * 43,
            new=True,
            created_at=1000,
            expires_at=4600,
            idle_expires_at=1900,
        )

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch.object(
                interface,
                "_encrypt",
                return_value=("a" * 64, "bb" * 32, "cc" * 12, 2),
            ) as encrypt:
                interface.save_session(app, session, response)

        encrypt.assert_called_once_with(
            "S" * 43,
            {"user_id": "123", "access_token": "do-not-put-this-in-cookie"},
            created_at=1000,
            expires_at=4600,
            idle_expires_at=1900,
        )
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("__Host-nexus_session=" + "S" * 43, cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Path=/", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Domain=", cookie)
        self.assertNotIn("access_token", cookie)
        self.assertNotIn("do-not-put-this-in-cookie", cookie)
        self.assertFalse(session.new)
        self.assertFalse(session.modified)


    def test_session_cookie_is_always_secure_even_in_local_http_smoke_tests(self):
        from flask import Flask, request

        interface = D1SessionInterface(
            db_getter=lambda: None,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        app = Flask(__name__)

        for scheme in ("http://localhost", "https://nexus.example"):
            for local_mode in ("true", "false"):
                with self.subTest(scheme=scheme, local_mode=local_mode):
                    with app.test_request_context("/", base_url=scheme):
                        request.environ["workers.env"] = types.SimpleNamespace(
                            SPIKE_LOCAL_TEST_MODE=local_mode
                        )
                        self.assertTrue(interface._cookie_secure(app))

        # A false app setting must never weaken session cookies.
        app.config["SESSION_COOKIE_SECURE"] = False
        with app.test_request_context("/", base_url="http://localhost"):
            request.environ["workers.env"] = types.SimpleNamespace(
                SPIKE_LOCAL_TEST_MODE="true"
            )
            self.assertTrue(interface._cookie_secure(app))


    def test_oauth_state_sqlite_cas_allows_only_one_concurrent_consumer(self):
        import sqlite3
        import threading
        from concurrent.futures import ThreadPoolExecutor

        sid = "S" * 43
        session_hash = D1SessionInterface._digest(sid)
        state = "O" * 43
        barrier = threading.Barrier(2)
        database_lock = threading.Lock()
        connection = sqlite3.connect(":memory:", check_same_thread=False)
        connection.execute(
            """
            CREATE TABLE spike_flask_sessions (
                session_hash TEXT PRIMARY KEY,
                ciphertext_hex TEXT NOT NULL,
                nonce_hex TEXT NOT NULL,
                key_version INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                idle_expires_at INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0,
                revoked_at INTEGER
            )
            """
        )
        connection.execute(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revision)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (session_hash, "aa" * 18, "bb" * 12, 2, 100, 2000, 1500, 3),
        )
        connection.commit()

        class Statement:
            def __init__(self, sql):
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def first(self):
                # Both callbacks have completed their local validation and
                # encryption. Hold them immediately before the real SQL CAS.
                barrier.wait(timeout=5)
                with database_lock:
                    cursor = connection.execute(self.sql, self.params)
                    row = cursor.fetchone()
                    connection.commit()
                return None if row is None else {"revision": row[0]}

        class Database:
            def prepare(self, sql):
                return Statement(sql)

        interface = D1SessionInterface(
            db_getter=Database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        sessions = [
            D1ServerSession(
                {
                    "oauth_state": state,
                    "oauth_state_created_at": 950,
                    "oauth_code_verifier": "v" * 86,
                    "user_id": "123",
                },
                sid=sid,
                created_at=100,
                expires_at=2000,
                idle_expires_at=1500,
                revision=3,
            )
            for _ in range(2)
        ]

        with patch("d1_session_interface.time.time", return_value=1000):
            with patch.object(
                interface,
                "_encrypt",
                return_value=(session_hash, "cc" * 18, "dd" * 12, 2),
            ):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(
                        pool.map(
                            lambda session: interface.consume_oauth_state(session, state),
                            sessions,
                        )
                    )

        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(
            [session.revision for session in sessions].count(4), 1
        )
        self.assertEqual(
            [session.revision for session in sessions].count(3), 1
        )
        winner = sessions[results.index(True)]
        loser = sessions[results.index(False)]
        self.assertNotIn("oauth_state", winner)
        self.assertNotIn("oauth_code_verifier", winner)
        self.assertEqual(loser.get("oauth_state"), state)
        self.assertEqual(loser.get("oauth_code_verifier"), "v" * 86)

        stored = connection.execute(
            """
            SELECT ciphertext_hex, nonce_hex, key_version, revision
            FROM spike_flask_sessions WHERE session_hash = ?
            """,
            (session_hash,),
        ).fetchone()
        self.assertEqual(stored, ("cc" * 18, "dd" * 12, 2, 4))
        connection.close()

    def test_oauth_state_concurrent_callbacks_only_one_consumes_revision(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        barrier = threading.Barrier(2)
        lock = threading.Lock()

        class Database:
            def __init__(self):
                self.revision = 3
                self.consumed = False

            def prepare(self, _sql):
                database = self

                class Statement:
                    def bind(self, *params):
                        self.params = params
                        return self

                    def first(self):
                        # Force both callbacks to reach the CAS with revision 3
                        # before either simulated database write can commit.
                        barrier.wait(timeout=5)
                        with lock:
                            if database.consumed or database.revision != self.params[4]:
                                return None
                            database.consumed = True
                            database.revision += 1
                            return {"revision": database.revision}

                return Statement()

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        state = "A" * 43
        verifier = "v" * 86
        payload = {
            "oauth_state": state,
            "oauth_state_created_at": 950.0,
            "oauth_code_verifier": verifier,
            "user_id": "123",
        }

        def callback_session():
            return D1ServerSession(
                dict(payload),
                sid="S" * 43,
                revision=3,
                created_at=100,
                expires_at=2000,
                idle_expires_at=1900,
            )

        first, second = callback_session(), callback_session()
        with patch("d1_session_interface.time.time", return_value=1000.0):
            with patch.object(
                interface,
                "_encrypt",
                return_value=(interface._digest(first.sid), "aa" * 32, "bb" * 12, 2),
            ):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    results = list(executor.map(
                        lambda session: interface.consume_oauth_state(session, state),
                        (first, second),
                    ))

        self.assertEqual(sorted(results), [False, True])
        winner = first if results[0] else second
        loser = second if results[0] else first
        self.assertEqual(database.revision, 4)
        self.assertTrue(database.consumed)
        self.assertNotIn("oauth_state", winner)
        self.assertNotIn("oauth_code_verifier", winner)
        # The losing stale callback retains its local copy, but did not
        # commit it and cannot claim that server-side state was consumed.
        self.assertEqual(loser.get("oauth_state"), state)
        self.assertEqual(loser.get("oauth_code_verifier"), verifier)
        self.assertEqual(loser.revision, 3)


    def test_session_cleanup_rejects_malformed_d1_result_sets(self):
        missing = object()

        class Statement:
            def __init__(self, results):
                self.results = results

            def bind(self, *_params):
                return self

            def all(self):
                return {} if self.results is missing else {"results": self.results}

        for results in (missing, None, (), [{"session_hash": "a"}] * 3):
            with self.subTest(results=results):
                interface = D1SessionInterface(
                    db_getter=lambda: type(
                        "Database",
                        (),
                        {"prepare": lambda _self, _sql: Statement(results)},
                    )(),
                    awaiter=lambda value: value,
                    key_getter=lambda _version: b"k" * 32,
                )
                with self.assertRaisesRegex(SessionStorageUnavailable, "cleanup failed"):
                    interface.cleanup_expired_sessions(now=1000, limit=2)


    def test_bounded_session_cleanup_deletes_only_expired_or_revoked_rows(self):
        class Statement:
            def __init__(self, sql):
                self.sql = sql

            def bind(self, *params):
                self.params = params
                return self

            def all(self):
                self.database.sql = self.sql
                self.database.params = self.params
                return {"results": [{"session_hash": "a"}, {"session_hash": "b"}]}

        class Database:
            def prepare(self, sql):
                statement = Statement(sql)
                statement.database = self
                return statement

        database = Database()
        interface = D1SessionInterface(
            db_getter=lambda: database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )

        self.assertEqual(interface.cleanup_expired_sessions(now=1000, limit=25), 2)
        self.assertEqual(database.params, (1000, 1000, 25))
        self.assertIn("revoked_at IS NOT NULL", database.sql)
        self.assertIn("expires_at <= ?", database.sql)
        self.assertIn("idle_expires_at <= ?", database.sql)
        self.assertIn("LIMIT ?", database.sql)
        self.assertIn("RETURNING session_hash", database.sql)

    def test_session_cleanup_rejects_unbounded_or_noncanonical_limits(self):
        interface = D1SessionInterface(
            db_getter=Mock(),
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        for limit in (0, 501, True, 1.5, "10"):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "cleanup limit"):
                    interface.cleanup_expired_sessions(now=1000, limit=limit)
        with self.assertRaisesRegex(ValueError, "now must"):
            interface.cleanup_expired_sessions(now=True, limit=10)

    def test_session_cleanup_wraps_database_failures(self):
        class Statement:
            def bind(self, *_params):
                return self

            def all(self):
                raise RuntimeError("D1 unavailable")

        interface = D1SessionInterface(
            db_getter=lambda: type("Database", (), {"prepare": lambda _self, _sql: Statement()})(),
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )
        with self.assertRaisesRegex(SessionStorageUnavailable, "cleanup failed"):
            interface.cleanup_expired_sessions(now=1000, limit=10)


    def test_bounded_session_cleanup_sqlite_batches_are_idempotent(self):
        import sqlite3

        connection = sqlite3.connect(":memory:")
        connection.execute(
            """
            CREATE TABLE spike_flask_sessions (
                session_hash TEXT PRIMARY KEY,
                ciphertext_hex TEXT NOT NULL,
                nonce_hex TEXT NOT NULL,
                key_version INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                idle_expires_at INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0,
                revoked_at INTEGER
            )
            """
        )
        rows = (
            # Eligible rows are ordered by their earliest expiry/revocation,
            # then session_hash, so each bounded batch is deterministic.
            ("a-revoked", 100, 5000, 4000, 900),
            ("b-expired", 100, 800, 700, None),
            ("c-idle-expired", 100, 5000, 950, None),
            ("d-expired", 100, 900, 850, None),
            ("z-active", 100, 5000, 4000, None),
        )
        connection.executemany(
            """
            INSERT INTO spike_flask_sessions
                (session_hash, ciphertext_hex, nonce_hex, key_version,
                 created_at, expires_at, idle_expires_at, revoked_at)
            VALUES (?, ?, ?, 2, ?, ?, ?, ?)
            """,
            [(name, "aa" * 18, "bb" * 12, created, expires, idle, revoked)
             for name, created, expires, idle, revoked in rows],
        )
        connection.commit()

        class Statement:
            def __init__(self, sql):
                self.sql = sql
                self.params = ()

            def bind(self, *params):
                self.params = params
                return self

            def all(self):
                cursor = connection.execute(self.sql, self.params)
                deleted = [{"session_hash": row[0]} for row in cursor.fetchall()]
                connection.commit()
                return {"results": deleted}

        class Database:
            def prepare(self, sql):
                return Statement(sql)

        interface = D1SessionInterface(
            db_getter=Database,
            awaiter=lambda value: value,
            key_getter=lambda _version: b"k" * 32,
        )

        self.assertEqual(interface.cleanup_expired_sessions(now=1000, limit=2), 2)
        remaining_after_first_batch = {
            row[0] for row in connection.execute(
                "SELECT session_hash FROM spike_flask_sessions"
            )
        }
        self.assertEqual(
            remaining_after_first_batch,
            {"a-revoked", "c-idle-expired", "z-active"},
        )

        self.assertEqual(interface.cleanup_expired_sessions(now=1000, limit=2), 2)
        self.assertEqual(interface.cleanup_expired_sessions(now=1000, limit=2), 0)
        self.assertEqual(interface.cleanup_expired_sessions(now=1000, limit=2), 0)
        remaining = connection.execute(
            "SELECT session_hash FROM spike_flask_sessions"
        ).fetchall()
        self.assertEqual(remaining, [("z-active",)])
        connection.close()


if __name__ == "__main__":
    unittest.main()

class DashboardNumericSettingsContractTests(unittest.TestCase):
    def test_worker_client_rejects_unbounded_numeric_settings_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            [],
            ["bad", {"automod_spam_count": 10}],
            ["123", {}],
            ["123", {"api_key": "secret"}],
            ["123", {"automod_spam_count": True}],
            ["123", {"automod_spam_count": 1001}],
            ["123", {"automod_caps_ratio": float("nan")}],
            ["123", {"warn_escalation_enabled": 1}],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard numeric settings"):
                    client._dispatch("dashboard_update_numeric_settings", args, type(None))


class DashboardResourceSettingsContractTests(unittest.TestCase):
    def test_worker_client_rejects_unbounded_resource_settings_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
        )
        invalid = (
            [],
            ["bad", {"welcome_channel_id": 456}],
            ["123", {}],
            ["123", {"api_key": 456}],
            ["123", {"welcome_channel_id": True}],
            ["123", {"welcome_channel_id": 2**64}],
            ["123", {"verified_role_id": "789"}],
        )
        for args in invalid:
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, "Invalid dashboard resource settings"):
                    client._dispatch("dashboard_update_resource_settings", args, type(None))


class GoogleLinkStatusContractTests(unittest.TestCase):
    def test_worker_client_rejects_malformed_google_link_status_arguments(self):
        client = CloudflareFetchBotService(
            base_url="https://bot.example.com",
            key_id="test-key",
            secret=b"k" * 32,
            principal_getter=lambda: {"type": "discord_user", "user_id": "42"},
        )
        for user_id in ("not-decimal", "0", True, 2**64):
            with self.subTest(user_id=user_id):
                with self.assertRaisesRegex(ValueError, "Invalid Google link status"):
                    client.account_google_link_status(user_id)
