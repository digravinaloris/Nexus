"""HTTP smoke tests for the disposable local Python Worker."""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BASE_URL = os.environ.get("NEXUS_SPIKE_URL", "http://127.0.0.1:8787")


def call(path: str, method: str = "GET", payload: dict | None = None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(f"{BASE_URL}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))



def call_text(path: str):
    request = Request(f"{BASE_URL}{path}", method="GET")
    try:
        with urlopen(request, timeout=10) as response:
            return (
                response.status,
                response.headers.get("Content-Type", ""),
                response.read().decode("utf-8"),
                response.headers,
            )
    except HTTPError as error:
        return (
            error.code,
            error.headers.get("Content-Type", ""),
            error.read().decode("utf-8"),
            error.headers,
        )


def call_with_cookie(
    path: str,
    method: str = "GET",
    cookie: str | None = None,
    payload: dict | None = None,
):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Cookie": f"nexus_spike_session={cookie}"} if cookie else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{BASE_URL}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8")), response.headers.get("Set-Cookie")
    except HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8")), error.headers.get("Set-Cookie")


def extract_session_cookie(set_cookie: str | None) -> str:
    require(isinstance(set_cookie, str), "Flask did not issue an opaque session cookie")
    require("httponly" in set_cookie.lower(), "Session cookie is not HttpOnly")
    require("path=/" in set_cookie.lower(), "Session cookie path is not root")
    require("samesite=lax" in set_cookie.lower(), "Session cookie SameSite policy is not Lax")
    require("secure" not in set_cookie.lower(), "Local HTTP spike unexpectedly marked cookie Secure; local test transport is plain HTTP")
    require("domain=" not in set_cookie.lower(), "Session cookie is not host-only")
    require(set_cookie.split(";", 1)[0].startswith("nexus_spike_session="), "Unexpected session cookie name")
    value = set_cookie.split(";", 1)[0].split("=", 1)[1]
    require(bool(value), "Session cookie is empty")
    return value


def require(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


def main():
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            status, health = call("/health")
            if status == 200 and health.get("status") == "ok":
                break
        except Exception:
            time.sleep(0.5)
    else:
        raise AssertionError("Worker did not become healthy")

    # The Worker root and /health endpoints are deliberately minimal public
    # liveness probes. Keep their response contract identical and prevent
    # internal BotService diagnostics from leaking through either route.
    expected_liveness = {"status": "ok", "service": "nexus-cloudflare-spike"}
    root_status, root_health = call("/")
    health_status, health_body = call("/health")
    require(
        root_status == 200
        and health_status == 200
        and root_health == expected_liveness
        and health_body == expected_liveness
        and root_health == health_body,
        f"Public liveness response contract changed or exposed internal data: root={root_health}, health={health_body}",
    )

    status, status_content_type, status_html, status_headers = call_text("/status")
    require(
        status == 200
        and status_content_type.startswith("text/html")
        and "All systems operational" in status_html
        and "12 servers" in status_html
        and "31ms latency" in status_html
        and "Up 3h 12m" in status_html,
        "Opt-in public status page did not render the signed BotService snapshot",
    )
    require(
        status_headers.get("Cache-Control") == "no-store"
        and status_headers.get("Pragma") == "no-cache"
        and status_headers.get("Expires") == "0",
        f"Public status response can be cached: {dict(status_headers)}",
    )
    require(
        status_headers.get("X-Content-Type-Options") == "nosniff"
        and status_headers.get("X-Frame-Options") == "DENY"
        and status_headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        and status_headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
        and status_headers.get("Content-Security-Policy") == "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        f"Public status response is missing browser security headers: {dict(status_headers)}",
    )

    # Security headers must also cover Flask-generated error responses, not
    # only successful public pages.
    error_status, _, _, error_headers = call_text("/__missing_security_header_probe__")
    require(
        error_status == 404
        and error_headers.get("X-Content-Type-Options") == "nosniff"
        and error_headers.get("X-Frame-Options") == "DENY"
        and error_headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        and error_headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
        and error_headers.get("Content-Security-Policy") == "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        f"Worker error response is missing browser security headers: {dict(error_headers)}",
    )

    status, setup = call("/__spike/setup", "POST", {})
    require(status == 200 and setup.get("ready"), f"D1 schema setup failed: {setup}")

    status, session_config = call("/__spike/session-config-validation", "POST", {})
    require(
        status == 200 and session_config.get("all_passed") is True,
        f"D1 session constructor accepted invalid configuration: {session_config}",
    )
    require(
        len(session_config.get("checks", {})) == 21
        and all(session_config["checks"].values()),
        f"D1 session configuration validation coverage is incomplete: {session_config}",
    )


    status, crypto_validation = call("/__spike/crypto-input-validation", "POST", {})