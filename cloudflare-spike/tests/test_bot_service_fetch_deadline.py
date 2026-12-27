"""Deadline and cancellation tests for the Worker BotService Fetch client."""
from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import types

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))


class _Headers:
    def get(self, name):
        return {"content-type": "application/json"}.get(name.lower())


class _Reader:
    def __init__(self, chunks, on_read=None):
        self.chunks = list(chunks)
        self.on_read = on_read
        self.cancelled = False

    async def read(self):
        if self.on_read:
            self.on_read()
        if not self.chunks:
            return types.SimpleNamespace(done=True, value=None)
        return types.SimpleNamespace(done=False, value=self.chunks.pop(0))

    async def cancel(self):
        self.cancelled = True


class _Body:
    def __init__(self, chunks, on_read=None):
        self.reader = _Reader(chunks, on_read)

    def getReader(self):
        return self.reader


class _Response:
    status = 200
    headers = _Headers()

    def __init__(self, chunks, on_read=None):
        self.body = _Body(chunks, on_read)


class _Uint8Array:
    @staticmethod
    def new(value):
        return types.SimpleNamespace(to_bytes=lambda: bytes(value))


def _load_client(monkeypatch, fetch_impl):
    timers = []
    cleared = []
    controllers = []

    class _Controller:
        def __init__(self):
            self.signal = object()
            self.aborted = False
            controllers.append(self)

        def abort(self):
            self.aborted = True

    fake_js = types.ModuleType("js")
    fake_js.Uint8Array = _Uint8Array
    fake_js.AbortController = types.SimpleNamespace(new=_Controller)
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "timer"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fetch_impl
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    spec = importlib.util.spec_from_file_location(
        "_nexus_bot_service_client_deadline_test", SRC / "bot_service_client.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run_sync = lambda promise: asyncio.run(promise)
    return module, timers, cleared, controllers


def _dispatch(client):
    return client._dispatch("health_snapshot", [], dict)


def test_bot_service_fetch_has_ten_second_deadline_and_manual_redirect(monkeypatch):
    async def fetch_impl(url, **options):
        fetch_impl.options = options
        return _Response([
            b'{"ok":true,"result":{"status":"alive","discord_gateway":"connected",'
            b'"mongodb":"connected","guild_count":1}}'
        ])

    module, timers, cleared, controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    result = _dispatch(client)

    assert result["status"] == "alive"
    assert timers[0][1] == 10_000
    assert fetch_impl.options["signal"] is controllers[0].signal
    assert fetch_impl.options["redirect"] == "manual"
    assert fetch_impl.options["cache"] == "no-store"
    assert cleared == ["timer"]
    assert not controllers[0].aborted


def test_bot_service_fetch_deadline_aborts_and_fails_closed(monkeypatch):
    async def fetch_impl(_url, **options):
        assert options["signal"] is controllers[0].signal
        timers[0][0]()
        raise RuntimeError("fetch aborted")

    module, timers, cleared, controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )

    try:
        _dispatch(client)
    except module.CloudflareBotServiceError:
        pass
    else:
        raise AssertionError("an aborted BotService request must fail closed")

    assert controllers[0].aborted
    assert cleared == ["timer"]


def test_bot_service_deadline_covers_response_stream_and_cancels_reader(monkeypatch):
    readers = []

    async def fetch_impl(_url, **_options):
        response = _Response([b'{"ok":true,"result":{"status":"alive"}}'])
        readers.append(response.body.reader)
        return response

    module, timers, cleared, controllers = _load_client(monkeypatch, fetch_impl)
    # The stream callback simulates the deadline expiring after headers arrive.
    async def timed_read():
        timers[0][0]()
        raise RuntimeError("stream aborted")
    original_reader = _Reader([b'{"ok":true}'])
    original_reader.read = timed_read
    async def cancel_reader():
        original_reader.cancelled = True
    original_reader.cancel = cancel_reader

    # Replace the response factory so the timed reader is used.
    async def stream_fetch(_url, **_options):
        response = _Response([])
        response.body.reader = original_reader
        return response

    # Reload against the stream-specific fake transport.
    module, timers, cleared, controllers = _load_client(monkeypatch, stream_fetch)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    try:
        _dispatch(client)
    except module.CloudflareBotServiceError:
        pass
    else:
        raise AssertionError("a response stream exceeding its deadline must fail")
    assert controllers[0].aborted
    assert original_reader.cancelled
    assert cleared == ["timer"]



def test_admin_appeal_resolution_dispatches_with_validated_arguments(monkeypatch):
    async def fetch_impl(_url, **options):
        import json
        payload = json.loads(options["body"])
        assert payload["method"] == "api_resolve_appeal_by_case"
        assert payload["args"] == ["123456789012345678", 42, "accepted"]
        return _Response([b'{"ok":true,"result":true}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    assert client.api_resolve_appeal_by_case(
        "123456789012345678", 42, "accepted"
    ) is True


def test_admin_appeal_resolution_rejects_invalid_arguments_before_fetch(monkeypatch):
    calls = []

    async def fetch_impl(*_args, **_kwargs):
        calls.append(True)
        return _Response([b'{"ok":true,"result":true}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    for args in (
        ("0", 1, "accepted"),
        ("123", True, "accepted"),
        ("123", 0, "accepted"),
        ("123", 1, "processing"),
        ("123", 1, None),
    ):
        try:
            client.api_resolve_appeal_by_case(*args)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid appeal resolution arguments accepted: {args!r}")
    assert calls == []



def test_admin_appeal_acceptance_dispatches_case_id_only(monkeypatch):
    async def fetch_impl(_url, **options):
        import json
        payload = json.loads(options["body"])
        assert payload["method"] == "api_accept_appeal_by_case"
        assert payload["args"] == ["123456789012345678", 42]
        return _Response([b'{"ok":true,"result":{"success":true,"message":"user unbanned"}}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    assert client.api_accept_appeal_by_case("123456789012345678", 42) == {
        "success": True, "message": "user unbanned"
    }


def test_admin_appeal_acceptance_rejects_invalid_arguments_before_fetch(monkeypatch):
    calls = []

    async def fetch_impl(*_args, **_kwargs):
        calls.append(True)
        return _Response([b'{"ok":true,"result":{"success":true,"message":"ok"}}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    for args in (("bad", 1), ("0", 1), ("123", True), ("123", 0), ("18446744073709551616", 1)):
        try:
            client.api_accept_appeal_by_case(*args)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid appeal acceptance arguments accepted: {args!r}")
    assert calls == []


def test_admin_appeal_claim_dispatches_with_validated_arguments(monkeypatch):
    async def fetch_impl(_url, **options):
        import json
        payload = json.loads(options["body"])
        assert payload["method"] == "api_claim_appeal_by_case"
        assert payload["args"] == ["123456789012345678", 42]
        return _Response([b'{"ok":true,"result":true}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    assert client.api_claim_appeal_by_case("123456789012345678", 42) is True


def test_admin_appeal_claim_rejects_invalid_arguments_before_fetch(monkeypatch):
    calls = []

    async def fetch_impl(*_args, **_kwargs):
        calls.append(True)
        return _Response([b'{"ok":true,"result":true}'])

    module, _timers, _cleared, _controllers = _load_client(monkeypatch, fetch_impl)
    client = module.CloudflareFetchBotService(
        base_url="https://bot-staging.example.test",
        key_id="staging-key",
        secret=b"s" * 32,
    )
    for args in (
        ("0", 1),
        ("123", True),
        ("123", 0),
        ("18446744073709551616", 1),
    ):
        try:
            client.api_claim_appeal_by_case(*args)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid appeal claim arguments accepted: {args!r}")
    assert calls == []
