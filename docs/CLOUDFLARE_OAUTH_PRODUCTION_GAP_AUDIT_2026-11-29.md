# Production OAuth session gap audit

Audit date: 2026-11-29  
Audited baseline: `main` at `e26e19ce144090b9221494c13efcb75b552ccb9f`.

This is a source-level audit of the production Flask OAuth/session path. It supplements `CLOUDFLARE_PRODUCTION_SESSION_DESIGN.md`; it does not change runtime behavior or certify Cloudflare readiness.

## Executive finding

The production web app still uses Flask's default client-side signed-cookie session unless a custom `session_interface` is explicitly injected into `create_web_app()`. The `__Host-nexus_session` cookie name and Secure/HttpOnly/SameSite attributes are good browser-policy settings, but they do not make Flask's default cookie contents confidential or opaque.

The current OAuth flow places all of the following in the Flask session:

- OAuth state, state creation timestamp, and PKCE verifier before login.
- Discord access token and user profile after successful login.
- Dashboard CSRF token after successful login (and lazily when a template requests one).

Flask's default secure-cookie signing provides integrity, not encryption. Therefore the access token, OAuth state/PKCE verifier, and CSRF token must be treated as readable by the browser until a server-side session interface is actually installed.

## Source evidence

### Session interface selection

`web/app_factory.py` configures `SESSION_COOKIE_NAME="__Host-nexus_session"`, `Secure`, `HttpOnly`, `Path=/`, no Domain, and `SameSite=Lax`. It only replaces Flask's session interface when the caller passes a non-null `session_interface` argument. The normal application factory path does not construct or install the Cloudflare D1 spike adapter.

### OAuth start and callback

`web/auth.py::dash_login` writes `oauth_state`, `oauth_state_created_at`, and `oauth_code_verifier` into `session`.

`dash_callback` validates state freshness, constant-time equality, and PKCE verifier syntax. It invokes `consume_oauth_state` only if the active session interface exposes that optional hook. If the hook is absent, it removes the three values from the in-memory Flask session and continues with the legacy cookie-session flow. This fallback is not an atomic, cross-request consume operation.

After Discord token exchange and user lookup, the callback invokes the optional `rotate_session` hook, then stores `access_token`, `token_expires_at`, `dash_user`, and `csrf_token` in the session. A backend implementation must guarantee that rotation and the subsequent save cannot leave credentials attached to the pre-authentication identifier.

### Logout, expiry, and authorization

- `dash_logout` checks the session CSRF token, calls the optional `revoke_session` hook, clears local session state, and expires the session through Flask's response handling.
- `dash_login_required` checks the access-token expiry and clears local session state when invalid. It attempts optional backend revocation but deliberately does not preserve credentials if revocation raises.
- A Discord 401 in `get_user_admin_guilds` similarly attempts revocation and clears local session state.
- Guild administrator permissions are fetched from Discord on each authorization check; network failures and non-200 responses fail closed rather than trusting cached guild permissions.
- `web/csrf.py` stores the CSRF token in the Flask session and validates unsafe dashboard requests against it.

These are useful lifecycle and authorization behaviors, but the optional hooks do not themselves provide durable revocation, atomicity, encryption, or outage semantics. Those guarantees must come from the installed production session interface.

## Current Cloudflare integration status (2026-11-29)

The source now has an explicit `create_cloudflare_web_app()` wrapper in `web/app_factory.py`. It requires an injected session interface with opaque-cookie, encrypted-payload, server-side-storage, OAuth state-consume, rotation, and revocation capabilities, and enforces the `__Host-nexus_session` cookie policy.

That guard is not yet used by the production startup path:

- `main.py` imports and calls `create_web_app()`; it does not pass a server-side `session_interface` or call `create_cloudflare_web_app()`.
- `cloudflare-spike/src/worker.py` still constructs a separate standalone Flask app and wires the D1 prototype with a test-only key getter. It does not import the production app factory.
- The new gated public appeal and verification snapshot endpoints are isolated read-only Worker spike routes. They do not move OAuth, dashboard identity, CSRF, or authenticated routes to Cloudflare.
- The local D1 smoke workflow proves the prototype's local behavior only. It does not prove production key provisioning, D1 resource readiness, or production app integration.

The next architectural milestone is a separate Worker entry point that injects a production-configured D1 session adapter and a signed remote BotService client into `create_cloudflare_web_app()`. It must have its own integration tests and remain un-deployed until a separate cutover approval. Do not reuse the spike's test key getter or silently fall back to Flask's default cookie session.

## Required production acceptance criteria

Before moving authenticated routes to a Worker:

1. Install a production server-side session interface by default in the actual Worker application entry point; no implicit fallback to Flask's signed-cookie interface.
2. Keep only a high-entropy opaque session identifier in the browser cookie. Store only its digest as the lookup key.
3. Encrypt serialized session contents with authenticated encryption and versioned Worker-held keys. Do not persist OAuth tokens, OAuth state, PKCE verifier, or CSRF secrets in browser-visible cookie data.
4. Make OAuth state + timestamp + PKCE verifier consumption atomic. Concurrent callbacks must prove exactly one successful consume and token exchange.
5. Rotate the session identifier after login; revoke the old identifier. Ensure a failed rotation or save cannot produce an authenticated response or leave a reusable pre-authentication session.
6. Make logout, expiry, Discord 401, malformed records, unknown key versions, missing keys, D1 outages, and revision conflicts fail closed with stable errors and cookie clearing where applicable.
7. Test actual `Set-Cookie` output and decoded browser cookie bytes, not just cookie signatures or configured cookie attributes.
8. Preserve existing route-level guild permission checks and CSRF validation; add explicit regression tests for both through the production session adapter.
9. Keep the existing persistent Flask deployment active until the independent Worker app and session backend pass the complete acceptance suite and a separately approved cutover.

## Non-goals

This audit does not wire the D1 spike into production, change OAuth redirect URIs, create Cloudflare resources or secrets, alter DNS, or move production traffic. The Worker spike remains an isolated implementation reference, not a production dependency.


## Re-audit checkpoint (2026-11-29 — main `e26e19ce144090b9221494c13efcb75b552ccb9f`)

The implementation was re-read after the route inventory refresh. The existing D1 adapter in
`cloudflare-spike/src/d1_session_interface.py` already implements the main cryptographic and
lifecycle primitives: opaque 256-bit session IDs, SHA-256 lookup digests, AES-GCM encrypted
payloads with versioned keys and authenticated metadata, idle and absolute expiry, revision
compare-and-swap updates, atomic OAuth state consumption, rotation, revocation, and bounded
cleanup. Its unit suite includes concurrent OAuth state-consumption tests and SQLite cleanup
coverage.

This improves the prototype's maturity, but does **not** close the production gap:

| Requirement | Current evidence | Status |
|---|---|---|
| Opaque browser cookie; digest-only lookup | D1 adapter implementation and tests | Prototype implemented |
| Encrypted server-side payload | AES-GCM adapter with key-version lookup | Prototype implemented; production key source absent |
| Atomic one-time OAuth state | Revision CAS and concurrency tests | Prototype implemented |
| Login session rotation | D1 batch revocation + replacement insert | Prototype implemented; production transaction semantics still require runtime integration tests |
| Logout / expiry / revocation | Adapter hooks and Flask lifecycle integration | Prototype implemented |
| Production Worker uses strict Flask factory | Worker spike still creates a separate app; production factory is not wired there | Blocked |
| Production encryption key provisioning and rotation | Current Worker key getter is test-only | Blocked |
| D1 production binding, schema/migration and recovery | No production resource/binding is provisioned or verified | Blocked |
| Full route-level OAuth + CSRF regression through D1 | Adapter-level tests exist; production app integration suite is missing | Blocked |
| Production deployment / cutover | Explicitly out of scope | Not started |

### Required implementation sequence

1. Keep the existing persistent Flask host as the sole production OAuth/session authority.
2. Add a dedicated Worker entry point that calls `create_cloudflare_web_app()`; never call the permissive generic factory for authenticated Worker routes.
3. Inject a production D1 session adapter whose key provider reads versioned secrets from the Worker environment. Do not copy the smoke-test key getter or hard-code key bytes.
4. Add schema migration checks and startup validation for the D1 table, active key version, key availability, and session policy. Missing or invalid configuration must prevent the authenticated app from starting.
5. Exercise the real Worker Flask factory with a deterministic fake D1 binding and key provider. Cover login, callback, duplicate/concurrent callback, rotation, cookie bytes, CSRF, logout, Discord 401, expiry, D1 outage, key loss, and revision conflicts.
6. Only after these tests pass, consider a separate deployment/cutover proposal. It requires separate approval and is not part of this preparation.

### Security review notes

- Keep Discord OAuth client secret and session encryption keys separate.
- Keep OAuth access tokens, PKCE verifier, and CSRF secrets inside the encrypted server-side payload only.
- Never log raw session IDs, OAuth codes, bearer tokens, encryption keys, or decrypted payloads.
- Treat D1 read/write failures and unknown key versions as unavailable, not as anonymous fallback sessions.
- Do not silently downgrade to Flask's signed-cookie session interface.
- Do not move moderation, appeals, verification writes, kill-switch operations, or other privileged BotService mutations as part of this session work.

This re-audit is source-level only. It does not prove that Cloudflare resources, production secrets, D1 migrations, or production runtime bindings exist.
