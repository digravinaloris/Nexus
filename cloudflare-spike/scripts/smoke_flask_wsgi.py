"""HTTP smoke test for the real Nexus Flask app behind Workers WSGI."""

from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlencode, urlparse
from concurrent.futures import ThreadPoolExecutor


BASE_URL = os.environ.get("NEXUS_FLASK_SPIKE_URL", "http://127.0.0.1:8788")


class _NoRedirect(HTTPRedirectHandler):
    """Keep OAuth redirects visible to the smoke test instead of following them."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


_OPENER = build_opener(_NoRedirect)


def call(path: str, *, method: str = "GET", headers=None, data=None):
    request = Request(f"{BASE_URL}{path}", data=data, headers=headers or {}, method=method)
    try:
        with _OPENER.open(request, timeout=15) as response:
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
    # Inspect the actual Workers Python runtime after importing and serving
    # the production Flask factory. This catches accidental bot-host imports.
    status, _, import_body = call("/__spike/runtime/import-boundary")
    import_report = json.loads(import_body.decode("utf-8"))
    require(
        status == 200 and import_report == {"forbidden_modules_loaded": []},
        f"Worker runtime imported bot-host or CPython-only modules: {import_report}",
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
        and '<span>Servers</span><strong>12</strong>' in html
        and '<span>Latency</span><strong>31<small>ms</small></strong>' in html
        and '<span>Uptime</span><strong>3h 12m</strong>' in html,
        "Real Nexus Flask /status page did not render the signed BotService snapshot",
    )

    status, headers, body = call("/favicon.ico")
    require(
        status == 200
        and headers.get("Content-Type", "").startswith("image/png")
        and body.startswith(b"\x89PNG\r\n\x1a\n"),
        "Real Nexus Flask favicon route did not serve the staged PNG asset",
    )
    require(
        headers.get("X-Content-Type-Options") == "nosniff"
        and headers.get("X-Frame-Options") == "DENY"
        and headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        and headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
        and headers.get("Content-Security-Policy")
        == "base-uri 'self'; object-src 'none'; frame-ancestors 'none'",
        f"Worker ASSETS favicon response is missing security headers: {dict(headers)}",
    )


    status, headers, body = call("/static/nexus.css?v=20261213-2")
    require(
        status == 200
        and headers.get("Content-Type", "").startswith("text/css")
        and b":root" in body
        and headers.get("Cache-Control") == "public, max-age=31536000, immutable",
        "Real Nexus Flask Worker did not serve its versioned stylesheet with immutable caching",
    )
    require(
        headers.get("X-Content-Type-Options") == "nosniff"
        and headers.get("X-Frame-Options") == "DENY"
        and headers.get("Referrer-Policy") == "strict-origin-when-cross-origin",
        f"Worker stylesheet response is missing security headers: {dict(headers)}",
    )


    # Public read-only routes must not accidentally expose write methods.
    for public_path in ("/", "/status", "/favicon.ico", "/static/nexus.css"):
        method_status, _, _ = call(public_path, method="POST")
        require(
            method_status == 405,
            f"Public read-only Worker route accepted POST: {public_path} ({method_status})",
        )

    # Flask's dynamic public routes use automatic OPTIONS responses. They
    # must advertise only the supported read methods and never enable CORS.
    for public_path in ("/", "/status"):
        options_status, options_headers, options_body = call(public_path, method="OPTIONS")
        allowed_methods = {
            method.strip().upper()
            for method in options_headers.get("Allow", "").split(",")
        }
        require(
            options_status == 200
            and options_body == b""
            and {"GET", "HEAD", "OPTIONS"}.issubset(allowed_methods)
            and "POST" not in allowed_methods
            and "Access-Control-Allow-Origin" not in options_headers,
            f"Public Flask OPTIONS response exposed an unsafe method or CORS policy: "
            f"{public_path} ({options_status}, {dict(options_headers)}, {options_body!r})",
        )

    # The favicon is served by the Cloudflare ASSETS binding, not Flask.
    # Wrangler's local ASSETS handler returns the asset representation for
    # OPTIONS; assert that this path still carries no permissive CORS header
    # and retains its image content type and security headers.
    options_status, options_headers, options_body = call("/favicon.ico", method="OPTIONS")
    require(
        options_status == 200
        and options_headers.get("Content-Type", "").startswith("image/png")
        and options_body.startswith(b"\x89PNG\r\n\x1a\n")
        and "Access-Control-Allow-Origin" not in options_headers
        and options_headers.get("X-Content-Type-Options") == "nosniff"
        and options_headers.get("X-Frame-Options") == "DENY",
        f"ASSETS favicon OPTIONS response exposed unsafe headers: "
        f"({options_status}, {dict(options_headers)})",
    )

    # HEAD is part of the public-route allowlist. It must preserve the GET
    # representation metadata while returning no response body.
    expected_head_types = {
        "/": "application/json",
        "/status": "text/html",
        "/favicon.ico": "image/png",
    }
    for public_path, expected_type in expected_head_types.items():
        head_status, head_headers, head_body = call(public_path, method="HEAD")
        require(
            head_status == 200
            and head_body == b""
            and head_headers.get("Content-Type", "").startswith(expected_type)
            and head_headers.get("X-Content-Type-Options") == "nosniff"
            and head_headers.get("X-Frame-Options") == "DENY",
            f"Public HEAD route did not preserve safe empty-body semantics: "
            f"{public_path} ({head_status}, {dict(head_headers)}, {head_body!r})",
        )

    # This smoke test runs with SPIKE_LOCAL_TEST_MODE=true so it can exercise
    # the real OAuth lifecycle below. Default-deny behavior outside that exact
    # local-only mode is covered by the dedicated route-gate contract tests.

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

    # Seed a real V1-encrypted D1 record. The next session open must
    # decrypt with V1, re-encrypt with active V2, and CAS-update the stored row.
    legacy_seed = Request(
        f"{BASE_URL}/__spike/wsgi-session/seed-legacy-key", method="POST"
    )
    try:
        with urlopen(legacy_seed, timeout=15) as response:
            legacy_seed_status, legacy_seed_headers, legacy_seed_body = (
                response.status, response.headers, response.read()
            )
    except HTTPError as error:
        legacy_seed_status, legacy_seed_headers, legacy_seed_body = (
            error.code, error.headers, error.read()
        )
    require(
        legacy_seed_status == 200
        and json.loads(legacy_seed_body.decode("utf-8")) == {
            "seeded": True, "key_version": 1
        },
        "Could not seed a V1-encrypted D1 session for key migration",
    )
    legacy_cookie = SimpleCookie()
    legacy_cookie.load(legacy_seed_headers.get("Set-Cookie", ""))
    require(len(legacy_cookie) == 1, "Legacy-key seed did not issue one session cookie")
    legacy_morsel = next(iter(legacy_cookie.values()))
    legacy_cookie_header = f"{legacy_morsel.key}={legacy_morsel.value}"

    legacy_read = Request(
        f"{BASE_URL}/__spike/wsgi-session/read",
        headers={"Cookie": legacy_cookie_header},
    )
    try:
        with urlopen(legacy_read, timeout=15) as response:
            legacy_read_status, legacy_read_body = response.status, response.read()
    except HTTPError as error:
        legacy_read_status, legacy_read_body = error.code, error.read()
    require(
        legacy_read_status == 200
        and json.loads(legacy_read_body.decode("utf-8")) == {
            "value": "persisted-in-d1", "persisted": True
        },
        "Worker could not open a session encrypted with the previous key",
    )

    migrated_version = Request(
        f"{BASE_URL}/__spike/wsgi-session/key-version",
        headers={"Cookie": legacy_cookie_header},
    )
    try:
        with urlopen(migrated_version, timeout=15) as response:
            migrated_status, migrated_body = response.status, response.read()
    except HTTPError as error:
        migrated_status, migrated_body = error.code, error.read()
    require(
        migrated_status == 200
        and json.loads(migrated_body.decode("utf-8")) == {"key_version": 2},
        "Opening a V1 session did not re-encrypt its D1 record with active V2",
    )

    # Consume a persisted one-time OAuth state through the real D1-backed session adapter.
    oauth_write = Request(f"{BASE_URL}/__spike/wsgi-session/oauth-state/write", method="POST")
    try:
        with urlopen(oauth_write, timeout=15) as response:
            oauth_write_status, oauth_write_headers, oauth_write_body = (
                response.status, response.headers, response.read()
            )
    except HTTPError as error:
        oauth_write_status, oauth_write_headers, oauth_write_body = (
            error.code, error.headers, error.read()
        )
    require(oauth_write_status == 200, "Could not persist an OAuth state in D1")
    oauth_state = json.loads(oauth_write_body.decode("utf-8")).get("state")
    require(
        isinstance(oauth_state, str) and len(oauth_state) == 43,
        "OAuth state probe did not issue a canonical token",
    )
    oauth_cookie = SimpleCookie()
    oauth_cookie.load(oauth_write_headers.get("Set-Cookie", ""))
    require(len(oauth_cookie) == 1, "OAuth state probe did not issue one session cookie")
    oauth_morsel = next(iter(oauth_cookie.values()))
    oauth_cookie_header = f"{oauth_morsel.key}={oauth_morsel.value}"
    require(
        len(oauth_morsel.value) == 43
        and all(character.isalnum() or character in "_-" for character in oauth_morsel.value),
        "OAuth session cookie is not a 256-bit opaque URL-safe token",
    )
    require(
        oauth_morsel["secure"]
        and oauth_morsel["httponly"]
        and oauth_morsel["samesite"].lower() == "lax"
        and oauth_morsel["path"] == "/"
        and not oauth_morsel["domain"],
        "OAuth session cookie security attributes changed",
    )
    require(
        oauth_state not in oauth_cookie_header
        and "v" * 86 not in oauth_cookie_header,
        "OAuth state or PKCE verifier leaked into the browser cookie",
    )

    # Submit two callback-consume requests simultaneously using copies of the same
    # opaque cookie. D1 revision CAS must allow exactly one to consume the state.
    # The losing request can fail closed with 503 when its stale session revision
    # reaches save_session; that is expected and must never become a second success.
    def consume_once():
        request = Request(
            f"{BASE_URL}/__spike/wsgi-session/oauth-state/consume?state={oauth_state}",
            headers={"Cookie": oauth_cookie_header},
            method="POST",
        )
        try:
            with urlopen(request, timeout=15) as response:
                status, body = response.status, response.read()
        except HTTPError as error:
            status, body = error.code, error.read()
        payload = json.loads(body.decode("utf-8"))
        require(
            (status == 200 and payload.get("consumed") in (True, False))
            or (
                status == 503
                and payload == {"error": "session storage unavailable"}
            ),
            f"Concurrent OAuth callback returned unexpected result: {status} {payload}",
        )
        return status, payload

    with ThreadPoolExecutor(max_workers=2) as pool:
        callbacks = list(pool.map(lambda _index: consume_once(), range(2)))
    successful_consumes = [
        payload for status, payload in callbacks
        if status == 200 and payload.get("consumed") is True
    ]
    failed_closed = [
        payload for status, payload in callbacks
        if status == 503
    ]
    require(
        len(successful_consumes) == 1
        and len(failed_closed) <= 1
        and sum(status == 200 for status, _payload in callbacks) >= 1,
        f"Concurrent real WSGI callbacks did not produce exactly one consume: {callbacks}",
    )

    # Re-read the same persisted session after the race. Whether the losing
    # request returned false or failed closed, the consumed state must be gone.
    oauth_replay = Request(
        f"{BASE_URL}/__spike/wsgi-session/oauth-state/consume?state={oauth_state}",
        headers={"Cookie": oauth_cookie_header},
        method="POST",
    )
    try:
        with urlopen(oauth_replay, timeout=15) as response:
            oauth_replay_status, oauth_replay_body = response.status, response.read()
    except HTTPError as error:
        oauth_replay_status, oauth_replay_body = error.code, error.read()
    require(
        oauth_replay_status == 200
        and json.loads(oauth_replay_body.decode("utf-8")) == {
            "consumed": False, "state_present": False, "verifier_present": False
        },
        "Consumed OAuth state could be replayed from the persisted D1 session",
    )

    # Rotate the real D1-backed session and prove the old opaque ID is no longer usable.
    old_cookie_header = f"{morsel.key}={morsel.value}"
    rotate_request = Request(
        f"{BASE_URL}/__spike/wsgi-session/rotate",
        headers={"Cookie": old_cookie_header},
        method="POST",
    )
    try:
        with urlopen(rotate_request, timeout=15) as response:
            rotate_status, rotate_headers, rotate_body = response.status, response.headers, response.read()
    except HTTPError as error:
        rotate_status, rotate_headers, rotate_body = error.code, error.headers, error.read()
    require(
        rotate_status == 200 and json.loads(rotate_body.decode("utf-8")) == {"rotated": True},
        "Real Flask WSGI D1 session rotation did not succeed",
    )
    rotated_cookie = SimpleCookie()
    rotated_cookie.load(rotate_headers.get("Set-Cookie", ""))
    require(len(rotated_cookie) == 1, "Session rotation did not issue exactly one replacement cookie")
    rotated_morsel = next(iter(rotated_cookie.values()))
    require(
        rotated_morsel.value != morsel.value
        and len(rotated_morsel.value) == 43
        and rotated_morsel["secure"]
        and rotated_morsel["httponly"]
        and rotated_morsel["samesite"].lower() == "lax",
        "Rotated session cookie is not a fresh secure opaque token",
    )

    old_read = Request(
        f"{BASE_URL}/__spike/wsgi-session/read",
        headers={"Cookie": old_cookie_header},
    )
    try:
        with urlopen(old_read, timeout=15) as response:
            old_status, old_body = response.status, response.read()
    except HTTPError as error:
        old_status, old_body = error.code, error.read()
    require(
        old_status == 200
        and json.loads(old_body.decode("utf-8")) == {"value": None, "persisted": False},
        "Pre-rotation session ID remained usable after D1 rotation",
    )

    rotated_cookie_header = f"{rotated_morsel.key}={rotated_morsel.value}"
    rotated_read = Request(
        f"{BASE_URL}/__spike/wsgi-session/read",
        headers={"Cookie": rotated_cookie_header},
    )
    try:
        with urlopen(rotated_read, timeout=15) as response:
            rotated_read_status, rotated_read_body = response.status, response.read()
    except HTTPError as error:
        rotated_read_status, rotated_read_body = error.code, error.read()
    require(
        rotated_read_status == 200
        and json.loads(rotated_read_body.decode("utf-8")) == {"value": "persisted-in-d1", "persisted": True},
        "Rotated D1 session did not preserve the encrypted session payload",
    )

    revoke_request = Request(
        f"{BASE_URL}/__spike/wsgi-session/revoke",
        headers={"Cookie": rotated_cookie_header},
        method="POST",
    )
    try:
        with urlopen(revoke_request, timeout=15) as response:
            revoke_status, revoke_body = response.status, response.read()
    except HTTPError as error:
        revoke_status, revoke_body = error.code, error.read()
    require(
        revoke_status == 200 and json.loads(revoke_body.decode("utf-8")) == {"revoked": True},
        "Real Flask WSGI D1 session revocation did not succeed",
    )

    revoked_read = Request(
        f"{BASE_URL}/__spike/wsgi-session/read",
        headers={"Cookie": rotated_cookie_header},
    )
    try:
        with urlopen(revoked_read, timeout=15) as response:
            revoked_status, revoked_body = response.status, response.read()
    except HTTPError as error:
        revoked_status, revoked_body = error.code, error.read()
    require(
        revoked_status == 200
        and json.loads(revoked_body.decode("utf-8")) == {"value": None, "persisted": False},
        "Revoked D1 session remained usable",
    )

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

    # Exercise the actual production OAuth handlers over the real D1 session
    # adapter. The local-only transport returns deterministic Discord responses;
    # no external OAuth request or real credential is used by this smoke test.
    login_status, login_headers, _ = call("/login/discord")
    require(login_status == 302, f"Real Flask OAuth login did not redirect: {login_status}")
    authorize = urlparse(login_headers.get("Location", ""))
    authorize_query = parse_qs(authorize.query)
    require(
        authorize.netloc == "discord.com"
        and authorize.path == "/api/oauth2/authorize"
        and len(authorize_query.get("state", [])) == 1
        and authorize_query.get("code_challenge_method") == ["S256"],
        "Real Flask OAuth login did not create a valid state/PKCE authorization request",
    )
    preauth_cookie = SimpleCookie()
    preauth_cookie.load(login_headers.get("Set-Cookie", ""))
    require(len(preauth_cookie) == 1, "OAuth login did not issue one pre-auth session cookie")
    preauth_morsel = next(iter(preauth_cookie.values()))
    preauth_cookie_header = f"{preauth_morsel.key}={preauth_morsel.value}"
    state = authorize_query["state"][0]

    callback_status, callback_headers, callback_body = call(
        f"/callback?{urlencode({'code': 'local-spike-authorization-code', 'state': state})}",
        headers={"Cookie": preauth_cookie_header},
    )
    require(
        callback_status == 302
        and callback_headers.get("Location", "").endswith("/login"),
        "Real D1-backed OAuth callback did not authenticate successfully: "
        f"{callback_status}; response={callback_body[:512].decode('utf-8', errors='replace')!r}",
    )
    authenticated_cookie = SimpleCookie()
    authenticated_cookie.load(callback_headers.get("Set-Cookie", ""))
    require(len(authenticated_cookie) == 1, "OAuth callback did not issue one authenticated cookie")
    authenticated_morsel = next(iter(authenticated_cookie.values()))
    authenticated_cookie_header = f"{authenticated_morsel.key}={authenticated_morsel.value}"
    require(
        authenticated_morsel.value != preauth_morsel.value
        and len(authenticated_morsel.value) == 43
        and authenticated_morsel["secure"]
        and authenticated_morsel["httponly"]
        and authenticated_morsel["samesite"].lower() == "lax",
        "OAuth callback did not rotate to a fresh secure opaque session ID",
    )
    # The browser receives only the opaque session ID. OAuth credentials and
    # authenticated identity must remain in the encrypted server-side D1 record.
    authenticated_cookie_value = authenticated_morsel.value
    require(
        "local-spike-access-token" not in authenticated_cookie_value
        and "123456789012345678" not in authenticated_cookie_value
        and "cloudflare-spike-test" not in authenticated_cookie_value,
        "OAuth access token or authenticated identity leaked into the browser cookie",
    )

    auth_status, _, auth_body = call(
        "/__spike/wsgi-oauth/auth-session", headers={"Cookie": authenticated_cookie_header}
    )
    auth_state = json.loads(auth_body.decode("utf-8"))
    csrf_token = auth_state.get("csrf_token")
    require(
        auth_status == 200
        and auth_state.get("authenticated") is True
        and auth_state.get("user_id") == "123456789012345678"
        and isinstance(csrf_token, str)
        and len(csrf_token) >= 32,
        f"OAuth callback did not persist authenticated identity and CSRF state in D1: {auth_state}",
    )

    guilds_status, _, guilds_body = call(
        "/__spike/wsgi-oauth/admin-guilds", headers={"Cookie": authenticated_cookie_header}
    )
    guilds_payload = json.loads(guilds_body.decode("utf-8"))
    require(
        guilds_status == 200
        and guilds_payload == {"guild_ids": ["123456789012345678"]},
        f"Real Flask OAuth transport did not return only current administrator guilds: {guilds_payload}",
    )

    # The pre-auth cookie is revoked after successful callback rotation.
    old_auth_status, _, old_auth_body = call(
        "/__spike/wsgi-oauth/auth-session", headers={"Cookie": preauth_cookie_header}
    )
    require(
        old_auth_status == 200
        and json.loads(old_auth_body.decode("utf-8")).get("authenticated") is False,
        "Pre-authentication session remained authenticated after OAuth rotation",
    )

    replay_status, _, replay_body = call(
        f"/callback?{urlencode({'code': 'local-spike-authorization-code', 'state': state})}",
        headers={"Cookie": preauth_cookie_header},
    )
    require(
        replay_status == 403
        and json.loads(replay_body.decode("utf-8")) == {"error": "Invalid state"},
        "A consumed OAuth state was accepted on callback replay",
    )

    # Missing and attacker-controlled CSRF tokens must be rejected without
    # destroying the still-valid authenticated session.
    for invalid_form in ({}, {"csrf_token": "attacker-controlled-token"}):
        denied_status, _, denied_body = call(
            "/logout",
            method="POST",
            headers={
                "Cookie": authenticated_cookie_header,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data=urlencode(invalid_form).encode("ascii"),
        )
        require(
            denied_status == 403
            and json.loads(denied_body.decode("utf-8")) == {"error": "Invalid CSRF token"},
            f"Logout accepted an invalid CSRF token: {denied_status}",
        )
        still_auth_status, _, still_auth_body = call(
            "/__spike/wsgi-oauth/auth-session",
            headers={"Cookie": authenticated_cookie_header},
        )
        require(
            still_auth_status == 200
            and json.loads(still_auth_body.decode("utf-8")).get("authenticated") is True,
            "Rejected CSRF logout unexpectedly invalidated the authenticated session",
        )

    logout_status, logout_headers, _ = call(
        "/logout",
        method="POST",
        headers={
            "Cookie": authenticated_cookie_header,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data=urlencode({"csrf_token": csrf_token}).encode("ascii"),
    )
    require(
        logout_status == 302 and logout_headers.get("Location", "").endswith("/login"),
        f"Real D1-backed OAuth logout failed: {logout_status}",
    )
    after_logout_status, _, after_logout_body = call(
        "/__spike/wsgi-oauth/auth-session", headers={"Cookie": authenticated_cookie_header}
    )
    require(
        after_logout_status == 200
        and json.loads(after_logout_body.decode("utf-8")).get("authenticated") is False,
        "Authenticated D1 session remained valid after CSRF-protected logout",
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
