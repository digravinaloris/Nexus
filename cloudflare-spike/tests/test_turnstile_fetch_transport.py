"""Contract and unit tests for the Workers Turnstile Fetch transport."""
import asyncio
import pathlib
import sys
import types
from unittest.mock import patch

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from turnstile_fetch_transport import (  # noqa: E402
    CloudflareFetchTurnstileTransport,
    TurnstileFetchTransportError,
    TurnstileFetchResponse,
    _encode_form,
    _response_json,
    _validate_timeout,
)

URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
FORM = {"secret": "turnstile-secret", "response": "response-token"}


def test_form_encoding_and_timeout_bounds():
    encoded = _encode_form(FORM)
    assert "secret=turnstile-secret" in encoded
    assert "response=response-token" in encoded
    assert _validate_timeout(10) == 10.0
    for value in (0, 10.1, True, "10", float("nan"), float("inf")):
        try:
            _validate_timeout(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"timeout {value!r} should be rejected")


def test_form_rejects_unknown_fields_invalid_values_and_invalid_ip():
    for payload in (
        {"secret": "x", "response": "y", "unexpected": "z"},
        {"secret": "x", "response": 42},
        {"secret": "", "response": "y"},
        {"secret": "x", "response": ""},
        {"secret": "x", "response": "y", "remoteip": "not-an-ip"},
        [],
    ):
        try:
            _encode_form(payload)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid Turnstile form accepted: {payload!r}")


def test_adapter_restricts_endpoint_redirects_and_headers():
    client = CloudflareFetchTurnstileTransport()
    with patch("turnstile_fetch_transport._fetch_api") as call:
        call.return_value = TurnstileFetchResponse(200, {"success": True})
        result = client.post(URL, data=FORM)
        assert result.json() == {"success": True}
        call.assert_called_once()
    for kwargs in (
        {"url": URL + "?next=evil", "data": FORM},
        {"url": "https://example.org/siteverify", "data": FORM},
        {"url": URL, "data": FORM, "allow_redirects": True},
        {"url": URL, "data": FORM, "headers": {"X-Evil": "1"}},
    ):
        try:
            client.post(**kwargs)
        except TurnstileFetchTransportError:
            pass
        else:
            raise AssertionError(f"invalid Turnstile request accepted: {kwargs!r}")


class _Headers:
    def __init__(self, values):
        self.values = values

    def get(self, name):
        return self.values.get(name.lower())


class _Reader:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.cancelled = False

    async def read(self):
        if not self.chunks:
            return types.SimpleNamespace(done=True, value=None)
        return types.SimpleNamespace(done=False, value=self.chunks.pop(0))

    async def cancel(self):
        self.cancelled = True


class _Body:
    def __init__(self, chunks):
        self.reader = _Reader(chunks)

    def getReader(self):
        return self.reader


class _FetchResponse:
    def __init__(self, status=200, content_type="application/json", chunks=None, content_length=None):
        self.status = status
        values = {"content-type": content_type}
        if content_length is not None:
            values["content-length"] = content_length
        self.headers = _Headers(values)
        self.body = _Body(chunks or [])


def _run_sync(promise):
    return asyncio.run(promise)


def test_response_reader_accepts_valid_siteverify_payload(monkeypatch):
    import turnstile_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _run_sync)
    response = _FetchResponse(chunks=[b'{"success":true,"hostname":"example.org"}'])
    parsed = _response_json(response)
    assert parsed.status_code == 200
    assert parsed.json() == {"success": True, "hostname": "example.org"}


def test_response_reader_rejects_bad_status_content_type_json_and_size(monkeypatch):
    import turnstile_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _run_sync)
    cases = [
        _FetchResponse(status=403, chunks=[b'{"success":false}']),
        _FetchResponse(status=302, chunks=[b'{"success":false}']),
        _FetchResponse(content_type="text/html", chunks=[b"oops"]),
        _FetchResponse(chunks=[b"{not-json"]),
        _FetchResponse(chunks=[b"[]"]),
        _FetchResponse(chunks=[b'{"success":true,"success":false}']),
        _FetchResponse(chunks=[b'{"value":NaN}']),
        _FetchResponse(content_length="16385", chunks=[b"{}"]),
    ]
    for response in cases:
        try:
            _response_json(response)
        except TurnstileFetchTransportError:
            pass
        else:
            raise AssertionError("invalid Turnstile response accepted")
    oversized = _FetchResponse(chunks=[b"x" * 16385])
    try:
        _response_json(oversized)
    except TurnstileFetchTransportError:
        pass
    else:
        raise AssertionError("oversized Turnstile response accepted")
    assert oversized.body.reader.cancelled


def test_fetch_uses_manual_redirect_no_store_and_deadline(monkeypatch):
    timers = []
    cleared = []

    class Controller:
        signal = "fake-abort-signal"

        def abort(self):
            self.aborted = True

    class AbortFactory:
        @staticmethod
        def new():
            return Controller()

    fake_js = types.ModuleType("js")
    fake_js.AbortController = AbortFactory
    class Uint8Array:
        @staticmethod
        def new(value):
            class _Bytes:
                def to_bytes(self):
                    return bytes(value)
            return _Bytes()
    fake_js.Uint8Array = Uint8Array
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "timer-id"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")

    async def fake_fetch(url, **options):
        fake_workers.last_url = url
        fake_workers.last_options = options
        return _FetchResponse(chunks=[b'{"success":true}'])

    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)
    import turnstile_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _run_sync)

    result = CloudflareFetchTurnstileTransport().post(URL, data=FORM, timeout=0.0001)
    assert result.json() == {"success": True}
    assert fake_workers.last_url == URL
    assert fake_workers.last_options["method"] == "POST"
    assert fake_workers.last_options["redirect"] == "manual"
    assert fake_workers.last_options["cache"] == "no-store"
    assert fake_workers.last_options["signal"] == "fake-abort-signal"
    assert "secret=turnstile-secret" in fake_workers.last_options["body"]
    assert timers[0][1] == 1
    assert cleared == ["timer-id"]


def test_worker_entrypoint_injects_fetch_transport_without_enabling_verify_routes():
    worker = (SRC / "flask_app_worker.py").read_text(encoding="utf-8")
    routes = (SRC / "worker_routes.py").read_text(encoding="utf-8")
    assert "CloudflareFetchTurnstileTransport" in worker
    assert 'app.config["TURNSTILE_HTTP_CLIENT"]' in worker
    from worker_routes import (
        WORKER_ENABLED_FLASK_ENDPOINTS,
        WORKER_OPTIONAL_PUBLIC_ENDPOINTS,
        WORKER_ROUTE_CONTRACTS,
    )
    for endpoint in ("verify_page", "verify_submit"):
        assert endpoint in WORKER_ROUTE_CONTRACTS
        assert endpoint not in WORKER_ENABLED_FLASK_ENDPOINTS
        assert endpoint not in WORKER_OPTIONAL_PUBLIC_ENDPOINTS
        assert WORKER_ROUTE_CONTRACTS[endpoint]["enabled_by_default"] is False
