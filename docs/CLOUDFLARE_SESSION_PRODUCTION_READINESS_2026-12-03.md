# Cloudflare production session readiness contract — 2026-12-03

## Status

**Production decision: NO-GO.** This document defines the gates for a future production session backend. It does not approve D1 provisioning, Worker deployment, OAuth redirect changes, secret changes, DNS changes, or traffic cutover.

The current implementation is a Worker-only spike:
- `cloudflare-spike/src/d1_session_interface.py` implements opaque random session IDs, SHA-256-only identifiers in D1, AES-GCM encrypted payloads, authenticated metadata, idle and absolute expiry, revision compare-and-swap updates, OAuth state consumption, rotation, revocation, and bounded cleanup.
- `cloudflare-spike/migrations/0001_create_flask_sessions.sql` creates `spike_flask_sessions`, explicitly labeled local/CI groundwork.
- `cloudflare-spike/wrangler.flask.jsonc` contains an all-zero placeholder D1 database ID.
- `cloudflare-spike/src/flask_app_worker.py` wires the spike into the staged Flask app and obtains bindings at Worker request time.
- `web/app_factory.py:create_cloudflare_web_app` rejects a session interface that does not advertise server-side, opaque-cookie, encrypted-payload capabilities and implement open/save plus OAuth state consume, rotation, and revocation hooks.

These controls are useful groundwork, not production evidence.

## Security and behavior contract

A production implementation must preserve all of the following.

### 1. Cookie and identifier

- Generate a cryptographically random opaque session ID with at least 256 bits of entropy.
- Store only a one-way digest of the identifier in D1; never store the raw cookie value.
- Cookie name must remain `__Host-nexus_session`, with `Secure`, `HttpOnly`, `Path=/`, no `Domain`, and `SameSite=Lax`.
- Do not accept session identifiers from query parameters, request bodies, alternate cookie names, or untrusted forwarding headers.
- Rotate the identifier after successful OAuth authentication and revoke the pre-authentication identifier atomically with creation of the replacement.

### 2. Payload encryption and key lifecycle

- Encrypt the complete serialized Flask session payload using AES-256-GCM with a fresh 96-bit nonce for every encryption.
- Bind the session digest, key version, creation time, absolute expiry, and idle expiry as authenticated additional data.
- Enforce a strict maximum serialized payload size (currently 16 KiB in the spike) and reject malformed, duplicate-key, or non-finite JSON values.
- Keep encryption keys in Worker secret bindings, never in source, Wrangler vars, D1, logs, or browser-visible responses.
- Maintain a versioned keyring so records encrypted with a previous key remain readable during a controlled rotation window. New writes must use only the active version. Retire an old key only after its remaining sessions have expired or been deliberately invalidated.
- Define a tested emergency key-compromise procedure that invalidates affected sessions and rotates the key without logging key material.

### 3. Lifetime and concurrency

- Preserve explicit idle and absolute expiry checks on every read and write. Current spike defaults are 15 minutes idle and 24 hours absolute; production values require an owner-approved operational decision.
- Use compare-and-swap revision checks for writes and one-time OAuth state consumption. Concurrent callbacks must not both consume the same state.
- A failed CAS must never silently downgrade an authenticated request to an anonymous request or overwrite a newer session.
- A storage outage, malformed key configuration, encryption failure, or ambiguous commit must fail closed with a non-cacheable service error; do not fall back to Flask's client-side cookie session.
- Revoke sessions on logout and invalid-token paths. Revocation failure must not be reported as a successful logout.

### 4. OAuth integration

- Preserve the existing Discord OAuth state lifetime/validation and PKCE verifier flow.
- Consume state atomically before exchanging the authorization code.
- Remove state and verifier from the persisted payload as part of successful one-time consumption.
- Rotate the session only after both token exchange and Discord identity lookup succeed, before storing authenticated credentials.
- Ensure all callback error paths clear or revoke the appropriate pre-authentication session without leaking tokens or verifier values.
- Verify callback origin, redirect URI, cookie behavior, and CSRF behavior against the actual deployed Worker runtime before enabling any authenticated route.

### 5. Data and operational controls

- Use separate D1 databases, bindings, and key material for local tests, preview/staging, and production. No environment may share production credentials.
- Replace the spike table namespace with an explicitly reviewed production schema/migration; do not apply the current spike migration to production unchanged.
- Define migration ownership, schema versioning, backup/restore, recovery objectives, retention, bounded cleanup scheduling, and monitoring before provisioning.
- Cleanup must run as a separate authorized maintenance task, be bounded, observable, and safe to retry. It must not be triggered opportunistically by login or normal request handling.
- Define rate limits and abuse monitoring for login, callback, session creation, and storage operations.
- Logs may contain request IDs, result categories, and non-sensitive timing only. Never log raw cookies, session IDs, OAuth codes, access/refresh tokens, PKCE verifiers, encryption keys, ciphertext payloads, or private session fields.

## Required verification before any production approval

| Gate | Required evidence | Current status |
| --- | --- | --- |
| App factory enforcement | Tests prove the Cloudflare app cannot start with Flask's default client-side session interface or incomplete hooks/capabilities | Guard exists; retain and test negative cases |
| Cookie contract | Runtime tests inspect exact cookie name/attributes and reject alternate/domain-scoped cookies | Partially covered by spike; verify on actual Worker runtime |
| Encryption | Known-answer/round-trip tests, nonce uniqueness checks, tamper/AAD/wrong-key rejection, payload size and parser rejection | Spike tests exist; complete runtime evidence |
| Key rotation | Two-key read/write/retirement lifecycle and emergency invalidation tests | Adapter tests and local Worker/D1 V1→V2 re-encryption smoke pass; production secret lifecycle, retirement timing, and emergency invalidation remain unverified |
| Expiry | Idle and absolute expiry boundaries, clock skew policy, and cleanup retention tests | Core paths exist; operational policy not finalized |
| Concurrency | Parallel callback/state-consumption, session refresh, logout-vs-refresh, and rotation race tests | CAS primitives exist; real D1 concurrency evidence required |
| Failure behavior | D1 outage, malformed/missing key, crypto error, partial/ambiguous batch, and response no-store tests | Some fail-closed paths exist; full fault matrix missing |
| OAuth end-to-end | Real Flask callback against controlled OAuth test doubles and actual Worker Fetch/runtime; no production Discord credentials | Local smoke harness exists; actual Worker runtime parity not signed off |
| D1 operations | Non-production schema, backups/restore drill, retention, cleanup scheduler, alerting, environment separation | Not complete |
| Release integration | Every authenticated route remains default-deny until session + route contract + authorization tests pass | Route gate remains default-deny |

## Release sequence

1. Keep the existing bot-host Flask session behavior and production traffic unchanged.
2. Build a disposable non-production D1 environment only after its schema, binding ownership, and secrets handling are reviewed and explicitly authorized.
3. Extend the existing adapter-level key-rotation and CAS tests with actual Worker/D1 concurrency, callback races, and storage/crypto failure-mode evidence.
4. Run the real staged Flask app through the Cloudflare Worker runtime with disposable OAuth responses and test-only data.
5. Verify the cookie, redirect, CSRF, route gate, security headers, cache controls, and session lifecycle end to end.
6. Review operational readiness (backup/restore, retention, cleanup, monitoring, rate limits, incident response, key compromise).
7. Require a separate release decision before enabling authenticated routes. Require a separate explicit approval for production deployment or traffic cutover.

## Explicit non-goals

This readiness contract does not:
- create or migrate a D1 database;
- change any Cloudflare account resource, binding, secret, or environment variable;
- change Discord OAuth application settings or redirect URIs;
- enable any additional Worker route or BotService operation;
- change the live Flask session backend;
- deploy code, change DNS, or move production traffic.

## Source references

- `web/app_factory.py` — `create_cloudflare_web_app` session-interface enforcement.
- `web/auth.py` — OAuth state consumption, token exchange, identity lookup, session rotation, and revocation integration.
- `cloudflare-spike/src/d1_session_interface.py` — Worker-only D1 session prototype.
- `cloudflare-spike/src/flask_app_worker.py` — isolated staged Flask Worker wiring.
- `cloudflare-spike/migrations/0001_create_flask_sessions.sql` — local/CI-only spike schema.
- `cloudflare-spike/wrangler.flask.jsonc` — placeholder D1 binding; not production configuration.


## Follow-up verification (2026-12-23 — main `6431451ad05af281e96c18b20b36989c7767e666`)

The isolated adapter now has explicit key-version migration tests in
`cloudflare-spike/tests/test_session_key_rotation.py`. They verify:

- A session encrypted with an older key can be decrypted with that version and
  re-encrypted with the active key version during a successful session open.
- An unavailable retired key fails closed without rewriting the stored row.
- A missing active key fails closed without rewriting an old-key session.
- A compare-and-swap conflict during migration fails closed.
- An active-key encryption failure does not rewrite the previous session.

The adapter-level CPython tests use mocked D1 statements and mocked
cryptographic calls. PR #740 adds a separate local Worker WSGI smoke test that
downgrades an existing session row to V1, reopens it through the real D1-backed
session interface, and verifies that the persisted row is rewritten with active
key version V2. This exercises the local Worker Web Crypto implementation and
ephemeral D1 binding with generated CI keys.

This is stronger runtime evidence, but it does **not** prove a deployed Worker
environment, production secret binding rotation, old-key retirement timing,
backup/recovery, or emergency compromise invalidation. The key-rotation
production gate therefore remains open.

The standalone Nexus Utils service also has a dedicated CI integration
workflow that exercises real MongoDB persistence. That evidence is unrelated
to Cloudflare D1 session readiness and must not be used to close the D1 gate.

PR #740 adds the separate local Worker/D1 key-version migration smoke described
above; it does not provision or modify any Cloudflare production resource.

No Cloudflare resource, D1 database, Worker secret, OAuth redirect, DNS record,
production service, or traffic configuration was changed.
