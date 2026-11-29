"""HTTP smoke test for the real Nexus Flask app behind Workers WSGI."""

from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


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
