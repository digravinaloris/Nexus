"""Strict Discord OAuth HTTP transport backed by Cloudflare Workers Fetch.

The adapter intentionally exposes the small requests-like surface used by web.auth,
but only permits the exact Discord OAuth/profile endpoints.
"""
from __future__ import annotations

import math
import re
from urllib.parse import urlencode

from strict_json import strict_json_loads

MAX_RESPONSE_BYTES = 65_536
MAX_TIMEOUT_SECONDS = 10
_ALLOWED_POST = "https://discord.com/api/oauth2/token"
_ALLOWED_GET = {
    "https://discord.com/api/users/@me",
    "https://discord.com/api/users/@me/guilds",
}
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class OAuthFetchTransportError(ValueError):
    """Raised for network, response, and transport-contract failures."""


class OAuthFetchResponse:
    """Small requests-compatible response object backed by validated JSON."""

    def __init__(self, status_code: int, payload: object):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _validate_timeout(timeout):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("OAuth timeout must be a positive number")
    if not 0 < timeout <= MAX_TIMEOUT_SECONDS or not math.isfinite(timeout):
        raise ValueError("OAuth timeout exceeds the Worker transport limit")
    return float(timeout)


def _encode_form(data):
    allowed = {"client_id", "client_secret", "grant_type", "code", "redirect_uri", "code_verifier"}
    if not isinstance(data, dict) or set(data) - allowed or set(data) != allowed:
        raise ValueError("Invalid OAuth form fields")
    if data.get("grant_type") != "authorization_code":
        raise ValueError("Unsupported OAuth grant type")
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in data.items()):
        raise ValueError("OAuth form values must be strings")
    return urlencode(data)


def _response_json(response):
    status = response.status
    if isinstance(status, bool) or not isinstance(status, (int, float)) or not 200 <= status <= 599 or not math.isfinite(status):
        raise OAuthFetchTransportError("Discord returned an invalid HTTP status")
    if isinstance(status, float) and not status.is_integer():
        raise OAuthFetchTransportError("Discord returned an invalid HTTP status")
    if 300 <= status < 400:
        raise OAuthFetchTransportError("Discord redirects are not accepted")

    headers = response.headers
    content_type = headers.get("content-type")
    if not isinstance(content_type, str) or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise OAuthFetchTransportError("Discord returned a non-JSON content type")
    content_length = headers.get("content-length")
    if content_length is not None:
        if not isinstance(content_length, str) or re.fullmatch(r"[0-9]{1,10}", content_length) is None:
            raise OAuthFetchTransportError("Discord returned an invalid content length")
        if int(content_length) > MAX_RESPONSE_BYTES:
            raise OAuthFetchTransportError("Discord response exceeded the size limit")

    body = response.body
    if body is None:
        raise OAuthFetchTransportError("Discord returned an empty response")
    reader = body.getReader()
    chunks = []
    total = 0
    try:
        while True:
            part = _run_sync(reader.read())
            if bool(part.done):
                break
            chunk_value = part.value
            if isinstance(chunk_value, bytes):
                chunk = chunk_value
            else:
                from js import Uint8Array
                chunk = Uint8Array.new(chunk_value).to_bytes()
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                _run_sync(reader.cancel())
                raise OAuthFetchTransportError("Discord response exceeded the size limit")
            chunks.append(chunk)
    except Exception:
        # A failed/aborted stream may still hold its reader lock. Best-effort
        # cancellation releases the body; preserve the original failure.
        try:
            _run_sync(reader.cancel())
        except Exception:
            pass
        raise
    try:
        payload = strict_json_loads(b"".join(chunks))
    except (UnicodeDecodeError, ValueError) as exc:
        raise OAuthFetchTransportError("Discord returned invalid JSON") from exc
    return OAuthFetchResponse(status, payload)


def _run_sync(promise):
    from pyodide.ffi import run_sync
    return run_sync(promise)


def _fetch_api(url, *, method, headers, body=None, timeout=10):
    _validate_timeout(timeout)
    # Fetch has no timeout request-init option; use AbortController to bound it.
    try:
        from js import AbortController, clearTimeout, setTimeout
        from workers import fetch
        controller = AbortController.new()
        # JavaScript timers take integer milliseconds; round up so a valid
        # sub-millisecond timeout never becomes an immediate zero-ms abort.
        timer = setTimeout(lambda: controller.abort(), max(1, math.ceil(timeout * 1000)))
        options = {
            "method": method,
            "headers": headers,
            "redirect": "manual",
            "cache": "no-store",
            "signal": controller.signal,
        }
        if body is not None:
            options["body"] = body
        try:
            response = _run_sync(fetch(url, **options))
            return _response_json(response)
        finally:
            clearTimeout(timer)
    except OAuthFetchTransportError:
        raise
    except Exception as exc:
        raise OAuthFetchTransportError("Discord OAuth Fetch request failed") from exc


class CloudflareFetchOAuthTransport:
    """Worker Fetch transport with a requests-like get/post API."""

    def post(self, url, *, data, headers=None, timeout=10, allow_redirects=False):
        # Match the requests-style interface used by web.auth while keeping
        # redirects unconditionally disabled in the underlying Fetch request.
        if allow_redirects is not False:
            raise OAuthFetchTransportError("OAuth redirects are not allowed")
        if url != _ALLOWED_POST:
            raise OAuthFetchTransportError("OAuth POST endpoint is not allowed")
        form = _encode_form(data)
        request_headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if headers and headers != request_headers:
            raise OAuthFetchTransportError("Unsupported OAuth request headers")
        return _fetch_api(url, method="POST", headers=request_headers, body=form, timeout=timeout)

    def get(self, url, *, headers=None, timeout=10, allow_redirects=False):
        if allow_redirects is not False:
            raise OAuthFetchTransportError("OAuth redirects are not allowed")
        if url not in _ALLOWED_GET:
            raise OAuthFetchTransportError("OAuth GET endpoint is not allowed")
        if not isinstance(headers, dict) or set(headers) != {"Authorization"}:
            raise OAuthFetchTransportError("Invalid OAuth GET headers")
        authorization = headers["Authorization"]
        if not isinstance(authorization, str) or re.fullmatch(r"Bearer [A-Za-z0-9._~+/=-]{1,4096}", authorization) is None:
            raise OAuthFetchTransportError("Invalid OAuth bearer token")
        return _fetch_api(url, method="GET", headers={"Authorization": authorization}, timeout=timeout)
