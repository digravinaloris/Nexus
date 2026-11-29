# Cloudflare Flask Worker and BotService transport audit

Audit date: 2026-11-29  
Audited baseline: `main` at `ab13c25f920f2ae0a1ae49457a00ba40d0aeb2b9`.

## Executive finding

The repository now has two distinct Worker paths:

- `cloudflare-spike/src/worker.py`: the original isolated native Flask/D1 mock Worker. It uses test-only session and BotService secrets and is a local compatibility fixture.
- `cloudflare-spike/src/flask_app_worker.py`: an opt-in WSGI entry point that stages and serves the real Nexus Flask application through `workers.wsgi`, injects a D1 session interface, and injects a request-scoped `CloudflareFetchBotService` proxy.

The second path is meaningful progress: the actual Flask route factory can be loaded in the Workers runtime without importing the Discord bot host. It is still a local spike, not a production-ready Worker. The current Wrangler config uses a zeroed placeholder D1 database ID, the CI workflow starts local Wrangler resources, and the BotService client exposes only a partial allowlist.

**Decision:** retain the current persistent Flask/Waitress host as the production web authority. Do not deploy the WSGI Worker, provision production bindings/secrets, change OAuth redirect URIs, or alter DNS as part of this phase.

## Current implementation map

### Real Flask WSGI package

- `scripts/stage_flask_app.py` copies an explicit source allowlist rather than the repository root. It removes stale files inside staged packages and fails if a required source file or asset is missing.
- The allowlist includes the Flask route/factory modules and their reviewed import closure; it excludes `main.py`, `web/in_process_bot_service.py`, and bot-host runtime modules.
- Templates, locale files, and `Nexus.png` are staged explicitly.
- `cloudflare-spike/pyproject.toml` declares Flask, PyYAML, and pyotp as project dependencies; Workers SDK packages are development dependencies.
- `flask_app_worker.py` lazily builds the app once bindings are available, constructs `D1SessionInterface` with versioned Worker environment keys, and calls `create_cloudflare_web_app()`. That factory enforces the opaque/encrypted server-side session capabilities and the `__Host-nexus_session` cookie policy.
- `_RequestBotService` lazily creates a `CloudflareFetchBotService` from Worker environment bindings and caches it on Flask's request-local `g` object.

### CI evidence

The `.github/workflows/cloudflare-spike.yml` workflow installs the isolated package, runs the spike unit tests, stages the real Flask source, runs the staged-app smoke test, starts a local native Worker with simulated D1, and starts the WSGI Worker with a separate local config.

The WSGI smoke script verifies:
- the existing `/` JSON health contract and `/status` rendering;
- the staged favicon and baseline security headers;
- absence of bot-host imports in the Worker runtime;
- opaque browser cookie shape and cookie flags;
- D1 session persistence across requests;
- one-time OAuth-state consumption under two concurrent requests and replay rejection;
- session rotation, old-ID invalidation, revocation, and idle/absolute expiry.

These are valuable local runtime proofs. The smoke script does not perform a real Discord OAuth authorization-code exchange, validate the full login/callback/logout route lifecycle against D1, or prove route-level CSRF and guild-permission behavior through a production Worker configuration.

### BotService transports

There are two distinct remote clients:
- `web/http_bot_service.py::SignedHttpBotService` uses `requests` and is intended for a conventional Python host.
- `cloudflare-spike/src/bot_service_client.py::CloudflareFetchBotService` uses Workers Fetch through Pyodide FFI and is the appropriate transport candidate inside the Worker.

The Worker client validates the configured HTTPS origin, signs the exact bounded JSON body with HMAC-SHA256, includes key ID/timestamp/nonce/signature headers, disables redirects and caching, requires HTTP 200 and JSON, caps the response at 64 KiB, and validates operation arguments and returned DTOs. Local tests use a mock internal endpoint inside Wrangler; they do not call the persistent Nexus bot host.

## Concrete gaps and risks

### 1. BotService method coverage is deliberately partial

The current route/service inventory records:
- 83 methods in `BotService` and `InProcessBotService`;
- 78 operations used by Flask routes;
- 40 methods in `SignedHttpBotService`;
- 39 methods in `CloudflareFetchBotService`;
- 35 of the 78 route-used operation names overlap with Worker Fetch (44.9% name coverage).

This is only a static name comparison. It is not proof of equivalent DTOs, authorization, error mapping, durability, idempotency, or runtime behavior.

The missing operations include moderation, configuration writes, FAQ writes, verification mutations, appeal state transitions, calendar writes, kill-switch operations, GitHub release delivery, and other privileged actions. Do not add these just to improve the coverage percentage. Each operation needs a narrow schema, bot-side actor/guild authorization, replay/idempotency policy, audit behavior, and success/failure contract.

### 2. Full Flask routes are registered before transport parity exists

`create_cloudflare_web_app()` registers the complete production Flask route set. The injected `_RequestBotService` proxy dynamically forwards any requested method name to the partial Worker client. A route that calls an operation absent from `CloudflareFetchBotService` can therefore fail only when invoked, rather than being excluded or returning a deliberate, stable unsupported-feature response.

Before production, add an explicit supported-operation/route capability manifest and test every registered route against it. Either keep unsupported routes disabled with predictable responses or implement and test the complete operation contract. Do not let unsupported operations surface as accidental attribute errors or generic 500 responses.

### 3. Bot-host dispatch is a separate security boundary

The local mock endpoint in `worker.py` proves request signing and response handling against fixtures. It does not prove that the real bot-host `/internal/v1/dispatch` endpoint exposes the same operation allowlist, validates the same DTOs, consumes nonces durably, or repeats guild/actor authorization. The Worker client must not be treated as the authorization boundary.

For every operation, validate both sides independently:
- bot-host dispatch allowlist and exact argument schema;
- signature, timestamp and durable nonce/replay behavior;
- actor identity and guild permission checks inside the bot host;
- bounded DTO response schema and maximum response size;
- timeout, outage, invalid-signature, replay, and stable error behavior.

### 4. OAuth/session proof is not full OAuth parity

The WSGI smoke currently proves D1 session primitives and cookie behavior using test routes. It does not establish a real Discord OAuth flow through the actual Worker app, including state creation, PKCE exchange, callback errors, login rotation, CSRF-protected dashboard requests, logout, Discord 401 invalidation, and D1/key outages. These route-level tests remain mandatory before identity-bearing routes move.

### 5. Production packaging and bindings remain unverified

- `wrangler.flask.jsonc` contains a placeholder all-zero D1 database ID and is for the isolated local spike.
- CI creates local `.dev.vars` values and runs local Wrangler; this is not production secret provisioning.
- The actual Pages/Worker split, asset routing, custom domain, production D1 schema/binding, key rotation procedure, and operational recovery have not been verified.
- Keep generated exports and any dependency that needs unsupported native/system functionality off the Worker path until separately proven. The current import smoke is not a complete route-by-route dependency or resource-limit certification.

## Required next implementation sequence

1. Keep production traffic on the current persistent Flask host.
2. Finish the server-side OAuth session acceptance suite through the actual WSGI app and a deterministic fake/local D1 binding.
3. Produce an explicit route-to-operation capability matrix; unsupported routes must be intentionally disabled, not accidentally callable.
4. Extend only the next low-risk, read-only BotService DTOs first. For each one, add tests on both the Worker Fetch client and the bot-host dispatch endpoint.
5. For mutations, define user/actor context, bot-side authorization, idempotency, audit semantics, and failure recovery before implementing any transport.
6. Add full route parity tests for methods, paths, response shapes/statuses, redirects, cookies, CSRF, cache headers, and permission failures.
7. Only after these gates pass, prepare a separate production deployment/cutover proposal requiring explicit approval.

## Scope and non-goals

This audit is documentation-only. It does not modify runtime behavior, expose new BotService operations, provision Cloudflare resources, create production secrets, change DNS or OAuth redirect URIs, deploy a Worker/Pages site, or move production traffic.
