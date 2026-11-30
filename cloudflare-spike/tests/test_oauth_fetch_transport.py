"""Contract and unit tests for the Workers OAuth Fetch transport."""
import pathlib
import sys
from unittest.mock import patch

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from oauth_fetch_transport import (  # noqa: E402
    CloudflareFetchOAuthTransport, OAuthFetchTransportError, OAuthFetchResponse,
    _encode_form, _validate_timeout,
)

def test_form_encoding_and_timeout_bounds():
    encoded = _encode_form({"client_id": "id", "code": "a+b", "redirect_uri": "https://site/callback"})
    assert "code=a%2Bb" in encoded
    assert _validate_timeout(10) == 10.0
    for value in (0, 10.1, True, "10"):
        try:
            _validate_timeout(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"timeout {value!r} should be rejected")

def test_oauth_form_rejects_unknown_fields_and_non_string_values():
    for payload in ({"evil": "x"}, {"code": 42}, []):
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
        response = client.post("https://discord.com/api/oauth2/token", data={"code": "abc"})
        assert isinstance(response, OAuthFetchResponse)
        call.assert_called_once()
    for bad_url in ("https://discord.com/api/oauth2/token?redirect=evil", "https://example.org/token"):
        try:
            client.post(bad_url, data={"code": "abc"})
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
