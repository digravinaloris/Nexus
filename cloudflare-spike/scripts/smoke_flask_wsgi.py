"""HTTP smoke test for the real Nexus Flask app behind Workers WSGI."""

from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.cookies import SimpleCookie


BASE_URL = os.environ.get("NEXUS_FLASK_SPIKE_URL", "http://127.0.0.1:8788")


def call(path: str):
    request = Request(f"{BASE_URL}{path}")
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def require(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


def main():
    deadline = time.monotonic() + 60
    last_error = None
    while time.monotonic() < deadline:
        try:
            status, headers, body = call("/")
            if status == 200:
                break
        except Exception as exc:
            last_error = exc
            time.sleep(1)
    else:
        raise AssertionError(f"Flask WSGI Worker did not become ready: {last_error}")

    require(headers.get("Content-Type", "").startswith("application/json"),
            "Nexus Flask root did not preserve its JSON health contract")
    health = json.loads(body.decode("utf-8"))
    require(
        health == {
            "status": "alive",
            "discord_gateway": "connected",
            "mongodb": "connected",
            "guild_count": 12,
        },
        f"Nexus Flask root returned an unexpected BotService health DTO: {health}",
    )
    require(
        headers.get("X-Content-Type-Options") == "nosniff"
        and headers.get("X-Frame-Options") == "DENY"
        and headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        and headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
        and headers.get("Content-Security-Policy")
        == "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        f"Nexus Flask root is missing security headers: {dict(headers)}",
    )

    status, headers, body = call("/status")
    html = body.decode("utf-8")
    require(
        status == 200
        and headers.get("Content-Type", "").startswith("text/html")
        and "All systems operational" in html
        and "12 servers" in html
        and "31ms latency" in html
        and "Up 3h 12m" in html,
        "Real Nexus Flask /status page did not render the signed BotService snapshot",
    )

    status, headers, body = call("/favicon.ico")
    require(
        status == 200
        and headers.get("Content-Type", "").startswith("image/png")
        and body.startswith(b"\x89PNG\r\n\x1a\n"),
        "Real Nexus Flask favicon route did not serve the staged PNG asset",
    )


    # Persist encrypted session state in D1, then recover it on a separate request.
    write_request = Request(f"{BASE_URL}/__spike/wsgi-session/write", method="POST")
    try:
        with urlopen(write_request, timeout=15) as response:
            write_status, write_headers, write_body = response.status, response.headers, response.read()
    except HTTPError as error:
        write_status, write_headers, write_body = error.code, error.headers, error.read()
    require(write_status == 200 and json.loads(write_body.decode("utf-8")) == {"written": True},
            "Real Flask WSGI session write did not succeed")
    cookie = SimpleCookie()
    cookie.load(write_headers.get("Set-Cookie", ""))
    require(len(cookie) == 1, "Real Flask WSGI did not issue exactly one session cookie")
    morsel = next(iter(cookie.values()))
    require(bool(morsel.value) and len(morsel.value) == 43,
            "Real Flask WSGI session cookie is not an opaque 32-byte URL-safe token")
    require(morsel["secure"] and morsel["httponly"] and morsel["samesite"].lower() == "lax",
            "Real Flask WSGI session cookie security attributes changed")
    require("persisted-in-d1" not in write_headers.get("Set-Cookie", ""),
            "Session payload leaked into the browser cookie")

    read_request = Request(
        f"{BASE_URL}/__spike/wsgi-session/read",
        headers={"Cookie": f"{morsel.key}={morsel.value}"},
    )
    try:
        with urlopen(read_request, timeout=15) as response:
            read_status, read_body = response.status, response.read()
    except HTTPError as error:
        read_status, read_body = error.code, error.read()
    require(read_status == 200 and json.loads(read_body.decode("utf-8")) ==
            {"value": "persisted-in-d1", "persisted": True},
            "Real Flask WSGI did not recover session state from D1 on a subsequent request")

    # Verify both D1 expiry gates against the real Flask WSGI adapter.
    for expiry_path in (
        "/__spike/wsgi-session/expire-idle",
        "/__spike/wsgi-session/expire-absolute",
    ):
        write_request = Request(f"{BASE_URL}/__spike/wsgi-session/write", method="POST")
        try:
            with urlopen(write_request, timeout=15) as response:
                expiry_write_status, expiry_write_headers = response.status, response.headers
        except HTTPError as error:
            expiry_write_status, expiry_write_headers = error.code, error.headers
        require(expiry_write_status == 200, f"Could not create session for {expiry_path}")
        expiry_cookie = SimpleCookie()
        expiry_cookie.load(expiry_write_headers.get("Set-Cookie", ""))
        require(len(expiry_cookie) == 1, f"No opaque cookie issued for {expiry_path}")
        expiry_morsel = next(iter(expiry_cookie.values()))
        cookie_header = f"{expiry_morsel.key}={expiry_morsel.value}"

        expire_request = Request(
            f"{BASE_URL}{expiry_path}",
            headers={"Cookie": cookie_header},
            method="POST",
        )
        try:
            with urlopen(expire_request, timeout=15) as response:
                expire_status, expire_body = response.status, response.read()
        except HTTPError as error:
            expire_status, expire_body = error.code, error.read()
        require(
            expire_status == 200 and json.loads(expire_body.decode("utf-8")) == {"expired": True},
            f"Could not expire D1 session through {expiry_path}",
        )

        expired_read = Request(
            f"{BASE_URL}/__spike/wsgi-session/read",
            headers={"Cookie": cookie_header},
        )
        try:
            with urlopen(expired_read, timeout=15) as response:
                expired_status, expired_body = response.status, response.read()
        except HTTPError as error:
            expired_status, expired_body = error.code, error.read()
        require(
            expired_status == 200
            and json.loads(expired_body.decode("utf-8")) == {"value": None, "persisted": False},
            f"Expired D1 session was still accepted after {expiry_path}",
        )

    status, headers, _ = call("/__wsgi_missing_route_probe__")
    require(
        status == 404
        and headers.get("X-Content-Type-Options") == "nosniff"
        and headers.get("X-Frame-Options") == "DENY",
        f"Flask WSGI 404 response is missing security headers: {dict(headers)}",
    )


if __name__ == "__main__":
    main()
    print("Real Nexus Flask WSGI smoke test passed")
