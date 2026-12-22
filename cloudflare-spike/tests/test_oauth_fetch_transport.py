"""Contract and unit tests for the Workers OAuth Fetch transport."""
import pathlib
import sys
import types
from unittest.mock import patch

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from oauth_fetch_transport import (  # noqa: E402
    CloudflareFetchOAuthTransport, OAuthFetchTransportError, OAuthFetchResponse,
    _encode_form, _validate_timeout,
)

def test_form_encoding_and_timeout_bounds():
    encoded = _encode_form({"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code", "code": "a+b", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43})
    assert "code=a%2Bb" in encoded
    assert _validate_timeout(10) == 10.0
    for value in (0, 10.1, True, "10", float("nan")):
        try:
            _validate_timeout(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"timeout {value!r} should be rejected")

def test_oauth_form_rejects_unknown_fields_and_non_string_values():
    for payload in ({"evil": "x"}, {"code": 42}, [], {"code": "only"}):
        try:
            _encode_form(payload)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid OAuth payload accepted")

def test_adapter_endpoint_and_header_allowlist():
    client = CloudflareFetchOAuthTransport()
    with patch("oauth_fetch_transport._fetch_api") as call:
        call.return_value = OAuthFetchResponse(200, {"ok": True})
        response = client.post("https://discord.com/api/oauth2/token", data={"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code", "code": "abc", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43})
        assert isinstance(response, OAuthFetchResponse)
        call.assert_called_once()
    for bad_url in ("https://discord.com/api/oauth2/token?redirect=evil", "https://example.org/token"):
        try:
            client.post(bad_url, data={"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code", "code": "abc", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43})
        except OAuthFetchTransportError:
            pass
        else:
            raise AssertionError("unexpected OAuth endpoint accepted")
    try:
        client.get("https://discord.com/api/users/@me", headers={"Authorization": "Basic x"})
    except OAuthFetchTransportError:
        pass
    else:
        raise AssertionError("invalid bearer header accepted")

def test_worker_entrypoint_injects_fetch_transport_and_keeps_non_worker_default():
    worker = (SRC / "flask_app_worker.py").read_text(encoding="utf-8")
    auth = (SRC.parent.parent / "web" / "auth.py").read_text(encoding="utf-8")
    assert "CloudflareFetchOAuthTransport" in worker
    assert 'app.config["DISCORD_HTTP_CLIENT"]' in worker
    assert "_LazyRequestsTransport" in auth and "_oauth_http_client" in auth

def test_response_adapter_json_is_requests_compatible():
    response = OAuthFetchResponse(200, {"ok": True})
    assert response.status_code == 200
    assert response.json() == {"ok": True}

class _FakeHeaders:
    def __init__(self, values):
        self._values = values
    def get(self, name):
        return self._values.get(name.lower())

class _FakeReader:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.cancelled = False
    async def read(self):
        if not self.chunks:
            return types.SimpleNamespace(done=True, value=None)
        return types.SimpleNamespace(done=False, value=self.chunks.pop(0))
    async def cancel(self):
        self.cancelled = True

class _FakeBody:
    def __init__(self, chunks):
        self.reader = _FakeReader(chunks)
    def getReader(self):
        return self.reader

class _FakeFetchResponse:
    def __init__(self, status=200, content_type="application/json", chunks=None, content_length=None):
        self.status = status
        values = {"content-type": content_type}
        if content_length is not None:
            values["content-length"] = content_length
        self.headers = _FakeHeaders(values)
        self.body = _FakeBody(chunks or [])

def _native_run_sync(promise):
    import asyncio
    return asyncio.run(promise)

def test_response_reader_accepts_json_and_keeps_non_200_for_auth_logic(monkeypatch):
    import oauth_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _native_run_sync)
    response = _FakeFetchResponse(chunks=[b'{"error":"invalid_grant"}'])
    parsed = transport._response_json(response)
    assert parsed.status_code == 200 and parsed.json()["error"] == "invalid_grant"
    bad_status = _FakeFetchResponse(status=400, chunks=[b'{"error":"invalid_grant"}'])
    assert transport._response_json(bad_status).status_code == 400
    js_numeric_status = _FakeFetchResponse(status=200.0, chunks=[b'{"ok":true}'])
    assert transport._response_json(js_numeric_status).status_code == 200

def test_response_reader_rejects_redirect_non_json_invalid_json_and_oversize(monkeypatch):
    import oauth_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _native_run_sync)
    cases = [
        _FakeFetchResponse(status=302, chunks=[b'{"ok":false}']),
        _FakeFetchResponse(content_type="text/html", chunks=[b"oops"]),
        _FakeFetchResponse(chunks=[b"{not-json"]),
        _FakeFetchResponse(chunks=[b'{"ok":true,"ok":false}']),
        _FakeFetchResponse(chunks=[b'{"value":NaN}']),
        _FakeFetchResponse(status=101, chunks=[b'{"ok":false}']),
        _FakeFetchResponse(content_length="65537", chunks=[b"{}"]),
    ]
    for response in cases:
        try:
            transport._response_json(response)
        except OAuthFetchTransportError:
            pass
        else:
            raise AssertionError("invalid Fetch response accepted")
    oversized = _FakeFetchResponse(chunks=[b"x" * 65537])
    try:
        transport._response_json(oversized)
    except OAuthFetchTransportError:
        pass
    else:
        raise AssertionError("oversized response accepted")
    assert oversized.body.reader.cancelled

def test_fetch_transport_uses_manual_redirect_no_store_and_deadline(monkeypatch):
    import asyncio
    import oauth_fetch_transport as transport
    import sys

    timers = []
    cleared = []
    class _Controller:
        def __init__(self):
            self.signal = "fake-abort-signal"
            self.aborted = False
        def abort(self):
            self.aborted = True
    class _AbortFactory:
        @staticmethod
        def new():
            return _Controller()
    fake_js = types.ModuleType("js")
    fake_js.AbortController = _AbortFactory
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "timer-id"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")
    async def fake_fetch(url, **options):
        fake_workers.last_url = url
        fake_workers.last_options = options
        return _FakeFetchResponse(chunks=[b'{"access_token":"token","expires_in":3600}'])
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)
    monkeypatch.setattr(transport, "_run_sync", lambda promise: asyncio.run(promise))
    client = CloudflareFetchOAuthTransport()
    response = client.post(
        "https://discord.com/api/oauth2/token",
        data={"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code",
              "code": "code", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43},
        timeout=0.0001,
    )
    assert response.status_code == 200 and response.json()["access_token"] == "token"
    assert fake_workers.last_url == "https://discord.com/api/oauth2/token"
    assert fake_workers.last_options["redirect"] == "manual"
    assert fake_workers.last_options["cache"] == "no-store"
    assert fake_workers.last_options["method"] == "POST"
    assert "code=code" in fake_workers.last_options["body"]
    assert fake_workers.last_options["signal"] == "fake-abort-signal"
    assert timers[0][1] == 1 and cleared == ["timer-id"]



def test_fetch_timeout_abort_clears_timer_and_fails_closed(monkeypatch):
    import asyncio
    import oauth_fetch_transport as transport
    import sys

    timers = []
    cleared = []
    controllers = []

    class _Controller:
        def __init__(self):
            self.signal = "abort-signal"
            self.aborted = False
            controllers.append(self)

        def abort(self):
            self.aborted = True

    class _AbortFactory:
        @staticmethod
        def new():
            return _Controller()

    fake_js = types.ModuleType("js")
    fake_js.AbortController = _AbortFactory
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "timeout-id"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")

    async def timed_out_fetch(_url, **options):
        assert options["signal"] == "abort-signal"
        timers[0][0]()
        raise RuntimeError("Fetch aborted by deadline")

    fake_workers.fetch = timed_out_fetch
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)
    monkeypatch.setattr(transport, "_run_sync", lambda promise: asyncio.run(promise))

    try:
        transport._fetch_api(
            "https://discord.com/api/users/@me",
            method="GET",
            headers={"Authorization": "Bearer token"},
            timeout=0.0001,
        )
    except OAuthFetchTransportError:
        pass
    else:
        raise AssertionError("aborted Fetch request did not fail closed")

    assert timers[0][1] == 1
    assert controllers[0].aborted
    assert cleared == ["timeout-id"]


def test_fetch_response_validation_failure_clears_timeout(monkeypatch):
    import asyncio
    import oauth_fetch_transport as transport
    import sys

    timers = []
    cleared = []

    class _Controller:
        signal = "response-signal"

        def abort(self):
            raise AssertionError("successful Fetch should not be aborted")

    class _AbortFactory:
        @staticmethod
        def new():
            return _Controller()

    fake_js = types.ModuleType("js")
    fake_js.AbortController = _AbortFactory
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "response-timer"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")

    async def invalid_json_fetch(_url, **options):
        assert options["signal"] == "response-signal"
        return _FakeFetchResponse(chunks=[b"{invalid-json"])

    fake_workers.fetch = invalid_json_fetch
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)
    monkeypatch.setattr(transport, "_run_sync", lambda promise: asyncio.run(promise))

    try:
        transport._fetch_api(
            "https://discord.com/api/users/@me",
            method="GET",
            headers={"Authorization": "Bearer token"},
            timeout=0.01,
        )
    except OAuthFetchTransportError:
        pass
    else:
        raise AssertionError("invalid Fetch response did not fail closed")

    assert timers[0][1] == 10
    assert cleared == ["response-timer"]

def test_fetch_stream_abort_cancels_reader_and_clears_timeout(monkeypatch):
    import asyncio
    import oauth_fetch_transport as transport
    import sys

    timers = []
    cleared = []
    controllers = []

    class _Controller:
        def __init__(self):
            self.signal = "stream-signal"
            self.aborted = False
            controllers.append(self)

        def abort(self):
            self.aborted = True

    class _AbortFactory:
        @staticmethod
        def new():
            return _Controller()

    fake_js = types.ModuleType("js")
    fake_js.AbortController = _AbortFactory
    fake_js.setTimeout = lambda callback, ms: timers.append((callback, ms)) or "stream-timer"
    fake_js.clearTimeout = lambda timer: cleared.append(timer)
    fake_workers = types.ModuleType("workers")

    response = _FakeFetchResponse(chunks=[b'{"ok":true}'])

    async def aborted_read():
        timers[0][0]()
        raise RuntimeError("response body stream aborted")

    response.body.reader.read = aborted_read

    async def response_fetch(_url, **options):
        assert options["signal"] == "stream-signal"
        return response

    fake_workers.fetch = response_fetch
    monkeypatch.setitem(sys.modules, "js", fake_js)
    monkeypatch.setitem(sys.modules, "workers", fake_workers)
    monkeypatch.setattr(transport, "_run_sync", lambda promise: asyncio.run(promise))

    try:
        transport._fetch_api(
            "https://discord.com/api/users/@me",
            method="GET",
            headers={"Authorization": "Bearer token"},
            timeout=0.01,
        )
    except OAuthFetchTransportError:
        pass
    else:
        raise AssertionError("aborted response body did not fail closed")

    assert timers[0][1] == 10
    assert controllers[0].aborted
    assert response.body.reader.cancelled
    assert cleared == ["stream-timer"]




def test_timeout_validation_rejects_extremely_large_integers_without_overflow():
    for value in (10**1000, -(10**1000)):
        try:
            _validate_timeout(value)
        except ValueError:
            pass
        else:
            raise AssertionError("out-of-range timeout accepted")


def test_response_reader_rejects_extremely_large_integer_status_without_overflow(monkeypatch):
    import oauth_fetch_transport as transport
    monkeypatch.setattr(transport, "_run_sync", _native_run_sync)
    for status in (10**1000, -(10**1000)):
        response = _FakeFetchResponse(status=status, chunks=[b'{"ok":true}'])
        try:
            transport._response_json(response)
        except OAuthFetchTransportError:
            pass
        else:
            raise AssertionError("out-of-range integer HTTP status accepted")



def test_transport_accepts_only_explicitly_disabled_redirects():
    client = CloudflareFetchOAuthTransport()
    with patch("oauth_fetch_transport._fetch_api") as call:
        call.return_value = OAuthFetchResponse(200, {"ok": True})
        client.post(
            "https://discord.com/api/oauth2/token",
            data={"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code",
                  "code": "abc", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43},
            allow_redirects=False,
        )
        client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": "Bearer token"},
            allow_redirects=False,
        )
        assert call.call_count == 2

    for method, url, kwargs in (
        ("post", "https://discord.com/api/oauth2/token", {
            "data": {"client_id": "id", "client_secret": "secret", "grant_type": "authorization_code",
                     "code": "abc", "redirect_uri": "https://site/callback", "code_verifier": "v" * 43},
            "allow_redirects": True,
        }),
        ("get", "https://discord.com/api/users/@me", {
            "headers": {"Authorization": "Bearer token"}, "allow_redirects": True,
        }),
    ):
        try:
            getattr(client, method)(url, **kwargs)
        except OAuthFetchTransportError:
            pass
        else:
            raise AssertionError("OAuth transport accepted enabled redirects")
