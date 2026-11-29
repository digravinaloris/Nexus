# Production OAuth session design for Cloudflare

Status: proposed implementation contract; not deployed or wired into production  
Date: 2026-11-29  
Baseline: `main` at `bab42e7170ec4ad63087585308bbadbc1115881b`

## Decision summary

The Cloudflare migration must replace Flask's readable client-side session cookie before any authenticated dashboard or OAuth traffic is moved. The isolated `cloudflare-spike/` D1 adapter is a useful implementation reference, not a production-ready component.

The intended production model is:

- A browser cookie contains only a cryptographically random opaque session identifier.
- The identifier is high entropy (at least 256 random bits); only its SHA-256 digest is used as the database lookup key.
- Session contents are serialized server-side and encrypted with authenticated encryption (AES-256-GCM or an equivalently reviewed AEAD).
- Encryption keys are held only as Worker secrets, are versioned, and are never stored in D1 or returned to the browser.
- D1 stores ciphertext, nonce, key version, creation/absolute-expiry/idle-expiry timestamps, revocation timestamp, and a monotonic revision for compare-and-swap updates.
- OAuth state is consumed atomically. Successful authentication rotates the session identifier and revokes the pre-authentication session.
- Storage, key, decryption, or replay-protection failures fail closed; authenticated routes must not continue with a partially loaded session.

This document defines the target contract. It does not select production bindings, provision D1, change cookie settings, or activate a Worker.

## Current implementation boundary (2026-11-29)

`web.app_factory.create_cloudflare_web_app()` now enforces the required session-interface capabilities and cookie settings, but it is only a guarded app-factory entry point. Production `main.py` still uses `create_web_app()` with the default Flask session interface. The isolated `cloudflare-spike/src/worker.py` uses its own Flask app and a test-key-backed D1 prototype; it does not wire the production route modules or production OAuth flow.

The public status, appeal snapshot, and verification snapshot endpoints added to the Worker spike are read-only and do not close this OAuth/session gap. The next step is a separate, testable Worker application entry point that supplies production D1 and secret bindings to a production session adapter, injects the signed remote BotService client, and calls `create_cloudflare_web_app()`. Keep that entry point un-deployed until all acceptance tests and a separate cutover approval are complete.

## Cookie contract

Production cookie requirements:

- Name: `__Host-nexus_session`.
- `Secure`, `HttpOnly`, `Path=/`, `SameSite=Lax`.
- No `Domain` attribute (host-only).
- Value: URL-safe random opaque identifier only; never JSON or serialized Flask session data.
- The `__Host-` prefix requires HTTPS and the cookie attributes above. Local HTTP smoke tests must use an explicitly separate test cookie name/configuration; do not weaken production settings to accommodate local tests.

The cookie must not contain or encode:

- Discord access or refresh tokens.
- OAuth state, PKCE verifier, or authorization code.
- CSRF secret/token.
- User profile, guild permissions, or other session payload fields.

A browser-cookie regression test must inspect the actual Set-Cookie value and prove these values are absent, not merely assert that the cookie is signed.

## Server-side record contract

Recommended D1 record fields:

| Field | Purpose |
| --- | --- |
| `session_hash` | SHA-256 digest of the opaque cookie ID; unique primary lookup key |
| `ciphertext`, `nonce` | AEAD-encrypted serialized session payload |
| `key_version` | Selects the active or retained decryption key |
| `created_at` | Absolute session lifetime anchor |
| `expires_at` | Absolute expiry |
| `idle_expires_at` | Sliding idle expiry, never later than absolute expiry |
| `revoked_at` | Logout, rotation, invalidation, or security revocation |
| `revision` | Monotonic compare-and-swap version for concurrent writes |

The database must enforce uniqueness for `session_hash`. Expired and revoked records require bounded cleanup; cleanup must not be part of the authentication critical path.

Session payload size must be bounded before encryption and after decryption. Malformed JSON, invalid payload types, unsupported key versions, AEAD authentication failures, and oversized payloads must never become authenticated sessions.

## Lifetime and rotation

The spike currently demonstrates 15-minute idle and 24-hour absolute limits. These are candidate defaults, not an approved product policy. Before production wiring, choose and document final durations for:

- Idle expiry.
- Absolute expiry.
- OAuth state validity (currently 10 minutes in the application helper).
- Any elevated/step-up authentication lifetime, if introduced.

Required lifecycle behavior:

1. New anonymous session: create a fresh opaque ID and server-side record only when needed.
2. OAuth start: store state, creation time, and PKCE verifier in the encrypted server-side record.
3. OAuth callback: validate state and timestamp, then atomically consume state + timestamp + verifier using a revision compare-and-swap before exchanging the authorization code.
4. Successful login: create a new opaque session ID, persist the authenticated payload, and revoke the pre-login session. Never upgrade the pre-login ID in place.
5. Logout: revoke the server-side record and expire the browser cookie.
6. Discord 401 or expiry: clear local request state and revoke the record. Revocation failure must not leave the browser authenticated; surface storage failure where safe and fail closed.
7. Concurrent requests: revision conflicts must not overwrite newer session state or resurrect a revoked/rotated session.

OAuth state consumption and session rotation must be covered by concurrent tests proving exactly one callback can consume a state value.

## Key management and rotation

- Keep encryption keys in Worker secrets, not D1 rows, source control, Wrangler config, or browser data.
- Every ciphertext records a key version. New writes use the active version; reads may use a bounded set of retained versions.
- Rotation procedure: provision the new secret, switch the active version, retain the previous key for the maximum absolute session lifetime, then retire it after records have expired or been re-encrypted.
- Missing key material or unknown key versions are availability/security failures, not a reason to fall back to plaintext or client-side sessions.
- Document emergency key compromise response: revoke all sessions encrypted under the compromised version and require reauthentication.

The key provisioning and rotation procedure must be tested in a non-production environment before production secrets are created.

## Session-record retention and cleanup

The Worker spike now includes a callable bounded cleanup primitive and local schema indexes; it still has no scheduler or authorized maintenance entry point. Production D1 must not accumulate expired or revoked session records indefinitely.

Cleanup contract:

- Cleanup is a scheduled maintenance task or separately invoked maintenance route protected by administrative authorization; it must never run as part of login, OAuth callback, logout, or a normal authenticated request.
- Delete records only after they are no longer usable: `expires_at <= now`, `idle_expires_at <= now`, or `revoked_at IS NOT NULL`. Keep active, unexpired, unrevoked records.
- The spike adapter exposes `cleanup_expired_sessions(now=..., limit=...)`, capped at 500 rows per call (default 200). It deletes through a `DELETE ... IN (SELECT ... LIMIT ?) RETURNING` statement and reports the number of returned rows; database/result failures raise `SessionStorageUnavailable`. It is not called by request handlers.
- Use bounded batches and repeat on later invocations rather than attempting an unbounded table sweep. A production scheduler or separately authorized maintenance entry point still needs to invoke the primitive, retry failures, and emit safe operational metrics.
- The local spike schema creates separate indexes on `expires_at`, `idle_expires_at`, and `revoked_at`. Production schema migrations must add equivalent indexes and verify their use with query plans and realistic row counts before finalizing.
- Cleanup must be idempotent and safe to overlap. A repeated run must not change authentication outcomes; rows selected for cleanup are already expired or revoked.
- Define retention/backup policy before production launch. Cleanup must not delete evidence required by security/audit investigations unless the retention policy explicitly permits it.
- Track deleted-row count, duration, failures, and backlog without logging session IDs, hashes, ciphertext, cookies, or OAuth values.

The prototype schema in `cloudflare-spike/src/worker.py` now has cleanup indexes and the adapter has a bounded, test-covered deletion primitive, but there is still no scheduler, authorized maintenance entry point, query-plan evidence, or retention policy. This remains a production integration gate, not evidence that production cleanup is ready.

## Concurrency test evidence and limits

The current OAuth-state concurrency checks provide two different levels of evidence:

- The unit test models two callbacks against the same observed D1 revision and deterministically verifies that only one compare-and-swap succeeds. This validates the adapter's CAS behavior under a modeled conflict.
- The WSGI smoke test sends two callback-consumption requests through a thread pool using the same cookie. This exercises the real adapter and local Worker stack with overlapping client requests, but request scheduling is not controlled; it does **not** guarantee that both requests read the same session revision before either CAS commits.

Do not describe the WSGI smoke as a deterministic race/barrier test. Before production acceptance, add a controlled integration harness that can synchronize both callback requests after loading the same revision and immediately before the CAS, then assert one consume succeeds, the other loses the CAS, and neither response restores the OAuth state or PKCE verifier. The synchronization hook must remain test-only and must not be exposed in a deployed Worker. Until that evidence exists, keep concurrent OAuth consumption marked as partially validated, not fully race-proven.

## Failure behavior

The session layer must fail closed for:

- D1 unavailable, timed out, or returning malformed results.
- Key secret missing or unavailable.
- AEAD decryption/authentication failure.
- Revision/CAS conflict during state consumption, rotation, or session save.
- Session record expired or revoked.

A storage outage must never silently fall back to Flask's signed-cookie session interface or an in-memory session store. Return a stable service-unavailable response for operations that require session persistence. Public static routes may remain available only if they do not depend on session state.

## CSRF and OAuth interaction

- Keep existing CSRF protections and route-level authorization semantics.
- CSRF state must remain server-side or be derived using a separately reviewed design; it must not be copied into the opaque cookie value.
- Preserve PKCE S256 and existing OAuth redirect validation.
- OAuth state is one-time and must be consumed atomically before token exchange.
- Session ID rotation occurs after successful authentication and on any future privilege elevation.
- Do not change Discord OAuth redirect URIs as part of this design-only step.

## Production integration gates

Before wiring this into a production Worker entry point through `create_cloudflare_web_app()`:

1. Implement a production session adapter against the chosen Cloudflare runtime bindings; do not import the spike's Worker-specific adapter blindly.
2. Add schema migrations and verify D1 constraints/indexes, atomic update semantics, backup/restore, and cleanup.
3. Configure cookie policy, key versions, idle/absolute lifetimes, and maximum payload size explicitly.
4. Test cookie contents, OAuth start/callback, duplicate concurrent callbacks, rotation, logout, Discord 401, expiry, key rotation, malformed ciphertext, D1 outage, and revision conflicts.
5. Prove no access token, refresh token, OAuth state, PKCE verifier, or CSRF secret appears in any browser cookie.
6. Prove all existing Flask auth/dashboard tests still pass and route-level permissions are unchanged.
7. Keep production on the current host until a separate cutover approval is given.

## Explicit non-goals

This proposal does not:

- Wire D1 sessions into the current production Flask app.
- Change the current Render startup path or production cookie format.
- Create Cloudflare Pages/Workers/D1 resources or secrets.
- Change DNS, OAuth redirect URIs, or production traffic routing.
- Move the Discord Gateway or MongoDB ownership into a Worker.
- Treat local spike smoke tests as production readiness evidence.

## Source implementation references

- `web/auth.py` and `web/oauth_utils.py`: current OAuth state/PKCE flow and timestamp validation.
- `web/app_factory.py`: production session-interface injection point.
- `cloudflare-spike/src/d1_session_interface.py`: Worker-only prototype for opaque cookies, encrypted records, expiry, revision CAS, state consumption, and revocation.
- `cloudflare-spike/src/worker.py`: local D1 and Web Crypto integration harness.
