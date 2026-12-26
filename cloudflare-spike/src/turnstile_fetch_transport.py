"""Strict Cloudflare Workers Fetch transport for Turnstile Siteverify.

The adapter exposes only the requests-compatible POST surface used by
security.turnstile.check_turnstile and only permits Cloudflare's fixed endpoint.
"""
from __future__ import annotations

import ipaddress
import math
import re
from urllib.parse import urlencode

from strict_json import strict_json_loads

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_RESPONSE_BYTES = 16_384
MAX_TIMEOUT_SECONDS = 10
MAX_RESPONSE_TOKEN_LENGTH = 2048


class TurnstileFetchTransportError(ValueError):
    """Raised when a Turnstile Fetch request violates its transport contract."""


class TurnstileFetchResponse:
    """Small requests-compatible response wrapper containing validated JSON."""

    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _validate_timeout(timeout):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("Turnstile timeout must be a positive number")
    if not 0 < timeout <= MAX_TIMEOUT_SECONDS or not math.isfinite(timeout):
        raise ValueError("Turnstile timeout exceeds the Worker transport limit")
    return float(timeout)


def _encode_form(data):
    if (
        not isinstance(data, dict)
        or not {"secret", "response"}.issubset(data)
        or set(data) - {"secret", "response", "remoteip"}
        or any(not isinstance(key, str) or not isinstance(value, str) for key, value in data.items())
    ):
        raise ValueError("Invalid Turnstile form fields")
    if not 1 <= len(data["secret"]) <= 512 or not 1 <= len(data["response"]) <= MAX_RESPONSE_TOKEN_LENGTH:
        raise ValueError("Invalid Turnstile form values")
    if "remoteip" in data:
        try:
            ipaddress.ip_address(data["remoteip"])
        except ValueError as exc:
            raise ValueError("Invalid Turnstile remote IP") from exc
    return urlencode(data)


def _run_sync(promise):
    from pyodide.ffi import run_sync
    return run_sync(promise)


def _response_json(response):
    status = response.status
    if isinstance(status, bool) or not isinstance(status, (int, float)) or not math.isfinite(status):
        raise TurnstileFetchTransportError("Turnstile returned an invalid HTTP status")
    if isinstance(status, float) and not status.is_integer():
        raise TurnstileFetchTransportError("Turnstile returned an invalid HTTP status")
    if status != 200:
        raise TurnstileFetchTransportError("Turnstile returned an unexpected HTTP status")

    content_type = response.headers.get("content-type")
    if not isinstance(content_type, str) or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise TurnstileFetchTransportError("Turnstile returned a non-JSON content type")
    content_length = response.headers.get("content-length")
    if content_length is not None:
        if not isinstance(content_length, str) or re.fullmatch(r"[0-9]{1,10}", content_length) is None:
            raise TurnstileFetchTransportError("Turnstile returned an invalid content length")
        if int(content_length) > MAX_RESPONSE_BYTES:
            raise TurnstileFetchTransportError("Turnstile response exceeded the size limit")

    body = response.body
    if body is None:
        raise TurnstileFetchTransportError("Turnstile returned an empty response")
    reader = body.getReader()
    chunks = []
    total = 0
    try:
        while True:
            part = _run_sync(reader.read())
            if bool(part.done):
                break
            from js import Uint8Array
            chunk = part.value if isinstance(part.value, bytes) else Uint8Array.new(part.value).to_bytes()
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                _run_sync(reader.cancel())
                raise TurnstileFetchTransportError("Turnstile response exceeded the size limit")
            chunks.append(chunk)
    except Exception:
        try:
            _run_sync(reader.cancel())
        except Exception:
            pass
        raise

    try:
        payload = strict_json_loads(b"".join(chunks))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TurnstileFetchTransportError("Turnstile returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise TurnstileFetchTransportError("Turnstile returned an invalid JSON object")
    return TurnstileFetchResponse(status, payload)


def _fetch_api(url, *, body, timeout=10):
    _validate_timeout(timeout)
    try:
        from js import AbortController, clearTimeout, setTimeout
        from workers import fetch

        controller = AbortController.new()
        timer = setTimeout(lambda: controller.abort(), max(1, math.ceil(timeout * 1000)))
        try:
            response = _run_sync(fetch(
                url,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=body,
                redirect="manual",
                cache="no-store",
                signal=controller.signal,
            ))
            return _response_json(response)
        finally:
            clearTimeout(timer)
    except TurnstileFetchTransportError:
        raise
    except Exception as exc:
        raise TurnstileFetchTransportError("Turnstile Fetch request failed") from exc


class CloudflareFetchTurnstileTransport:
    """Worker Fetch transport with the narrow POST API expected by check_turnstile."""

    def post(self, url, *, data, headers=None, timeout=10, allow_redirects=False):
        if allow_redirects is not False:
            raise TurnstileFetchTransportError("Turnstile redirects are not allowed")
        if url != TURNSTILE_VERIFY_URL:
            raise TurnstileFetchTransportError("Turnstile endpoint is not allowed")
        expected_headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if headers is not None and headers != expected_headers:
            raise TurnstileFetchTransportError("Unsupported Turnstile request headers")
        return _fetch_api(url, body=_encode_form(data), timeout=timeout)
