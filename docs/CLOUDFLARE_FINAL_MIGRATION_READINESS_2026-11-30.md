# Cloudflare migration — final readiness and cutover checklist

Audit date: 2026-11-30  
Audited baseline: `main` at `73ab6c0561708404cf881a7ba2ac68833f956921`.

## Executive decision

**NO-GO for production migration or traffic cutover.** The repository contains useful, CI-tested Cloudflare compatibility prototypes and source audits, but the complete production web application, authenticated session lifecycle, BotService surface, and operational environment have not been proven equivalent to the existing persistent Flask host.

This checklist is an evidence-based readiness checkpoint, not a deployment authorization. The current persistent Flask/Render service and Discord bot remain unchanged and must remain the production authority until every blocking gate below is closed and a separate cutover is explicitly approved.

## Verified evidence at this baseline

| Area | Evidence | Readiness |
|---|---|---|
| Flask app factory separation | `web.app_factory` can be imported without starting the Discord bot host | Verified source/CI |
| Python Worker WSGI compatibility | Staged real Flask app starts in local Wrangler CI | Verified local CI only |
| D1 session primitives | Opaque IDs, digest lookup, AEAD payloads, key versions, expiry, CAS, OAuth-state consume, rotation and revocation have prototype tests | Prototype only |
| Cloudflare Fetch transport | Signed, bounded request/response transport tested against a local mock | Prototype only |
| Flask templates and current static assets | Jinja/session-dependent pages inventoried; root `/` remains JSON health; no standalone Pages frontend identified | Audited |
| Worker asset routing | Favicon path is explicitly fetched from `ASSETS`; general asset fallback is not implemented/proven | Blocked |
| CI | Main repository tests and local Cloudflare spike workflow have passed on previously checked commits | CI evidence, not production certification |

## Blocking gates — all must pass before cutover

### A. Production OAuth and sessions

- [ ] A dedicated production Worker entry point calls `create_cloudflare_web_app()` with the production session adapter; no authenticated Worker route can fall back to Flask's signed-cookie session.
- [ ] D1 schema/migrations, binding, indexes, backups/recovery and environment isolation are provisioned and tested in a non-production account.
- [ ] Versioned AEAD keys are provisioned as Worker secrets; missing, malformed or unknown key versions fail closed.
- [ ] Browser cookie contains only a high-entropy opaque session ID; actual `Set-Cookie` bytes are tested to exclude OAuth tokens, profile, CSRF, state and PKCE values.
- [ ] Full Discord OAuth authorization-code exchange, PKCE, state freshness and atomic one-time state consumption are tested through the actual Worker app.
- [ ] Successful login rotates the session ID and invalidates the pre-authentication ID; concurrent callbacks prove exactly one success.
- [ ] Logout, idle/absolute expiry, Discord 401, malformed ciphertext, key outage, D1 outage and revision conflicts fail closed and clear/expire cookies where appropriate.
- [ ] Route-level CSRF, guild authorization, permission refresh and failure behavior pass regression tests through the production session adapter.
- [ ] Final idle/absolute lifetime policy, cleanup schedule, key rotation and emergency revocation procedures are documented and exercised.

### B. BotService boundary and route parity

- [ ] An explicit route-to-operation capability manifest maps every Flask route and HTTP method to supported service operations, scopes and DTO schemas.
- [ ] Unsupported operations are disabled or return a stable intentional response; they cannot fail later through dynamic `__getattr__` and an accidental 500.
- [ ] All required read and mutation operations are implemented with narrow schemas; no arbitrary method dispatch, raw database queries or raw Discord API paths.
- [ ] Bot-host authorization independently re-checks actor identity, guild membership and permissions for every privileged mutation.
- [ ] HMAC key provisioning/rotation, canonical request signing, timestamp skew, durable nonce replay protection and bounded body/response validation are tested against the real persistent bot-service endpoint.
- [ ] Mutation idempotency, audit events, timeout semantics, retries, stable error envelopes and service outage behavior are tested.
- [ ] Every public, dashboard, verification, appeals, webhook and mobile API route is covered for method/path, status, response DTO, redirects, cookies and authorization parity.
- [ ] Mobile API key scopes and existing response/status contracts remain compatible.

The previously refreshed method-name inventory found 83 BotService interface operations, 78 distinct operations used by Flask routes, and only 35 matching operation names in the Worker Fetch client (44.9% name coverage). This is a naming comparison, not behavioral parity. The 43 missing route-used operations must be evaluated individually; do not add them merely to increase a percentage.

### C. Pages, assets, caching and error handling

- [ ] Decide and document a single owner for each URL: Flask Worker, explicit Worker `ASSETS.fetch()` fallback, or a separate Pages hostname.
- [ ] Preserve the root `/` JSON health contract.
- [ ] Test favicon and all future asset paths through the actual Worker-first WSGI runtime, including MIME type, missing file, method handling and fallback behavior.
- [ ] Extend the staging allowlist and CI checks for every reviewed asset directory/file; missing expected assets fail the build.
- [ ] Test security headers on both Flask responses and asset-layer responses; do not assume Flask `after_request` hooks apply to responses served outside Flask.
- [ ] Test cache policy by route class. Authenticated dashboard, OAuth, appeals, verification and API responses remain uncacheable unless a specific response is proven safe.
- [ ] Test 404/500 behavior for Flask and asset responses; no stack traces, secrets or private data may leak.
- [ ] Only introduce Pages after there is a concrete static build artifact and documented API origin, CORS/CSRF model, redirects and rollback plan.

The current frontend is server-rendered Jinja with session-dependent data and CSRF-protected forms. A static copy of those templates is not a valid migration. No independent static frontend or Pages project configuration was identified in the audited tree.

### D. Runtime, dependencies and operational limits

- [ ] Validate every retained Worker dependency under the deployed Python Workers/Pyodide runtime; imports alone are insufficient for native, filesystem, network, threading and async behavior.
- [ ] Keep Discord Gateway, discord.py, MongoDB ownership and bot event-loop operations on the persistent bot service.
- [ ] Verify Worker CPU, memory, bundle size, request/response limits, outbound fetch timeouts and concurrency under representative load.
- [ ] Define production/non-production binding and variable matrices, including D1, asset binding, OAuth, Turnstile, GitHub webhook and BotService endpoint settings.
- [ ] Validate secrets are stored only in the intended secret stores and never in Pages client-visible variables, source, logs or generated assets.
- [ ] Establish monitoring, structured redacted logs, alert thresholds, service health checks, incident ownership and recovery procedures.
- [ ] Establish D1 backup/restore and bot-service outage recovery drills.

### E. Release and rollback gates

- [ ] All required repository tests and Cloudflare Worker integration workflows are green on the exact release commit.
- [ ] Full end-to-end smoke tests cover login/logout, guild selection, dashboard reads/writes, mobile API, verification, appeals, webhook delivery and negative authorization cases.
- [ ] A staged non-production deployment is exercised with test identities and non-production secrets; no production traffic is involved.
- [ ] DNS, custom domain, OAuth redirect URI, cookie host scope, Pages/Worker routes and rollback steps are documented and reviewed.
- [ ] Existing Flask host remains deployable and its database/bot-service state remains compatible during rollback.
- [ ] Cutover plan defines a small reversible traffic shift, health/latency/error thresholds, session reauthentication implications and a clear abort owner.
- [ ] Explicit user approval is obtained before any production resource creation, secret upload, DNS change, OAuth redirect change, deployment or traffic cutover.

## Recommended implementation order

1. Build the route-to-operation capability manifest and fail-closed route gating.
2. Complete the real BotService endpoint contract, authorization and mutation idempotency.
3. Integrate the production D1 session adapter into a dedicated Worker entry point and add full OAuth/CSRF integration tests.
4. Implement and test general asset routing, cache/security headers and error behavior.
5. Complete runtime/load, observability, backup and recovery validation.
6. Run a non-production end-to-end deployment and rehearse rollback.
7. Request separate approval for production deployment and cutover.

## Scope of this checkpoint

This document is documentation-only. It does not create Cloudflare resources, provision secrets or D1, modify DNS/OAuth settings, deploy Workers or Pages, alter the current hosting service, or move production traffic.


## Evidence checkpoint (2026-12-02 — main `15c09688e5d08ffdf3b2afb200d65cff1a86b7fe`)

This checkpoint supersedes the audited commit reference above for the listed CI evidence only. It does not claim that the full readiness audit has been rerun or that any production gate has closed.

### Additional merged Cloudflare hardening

- PR #576 added an asset security-header smoke test.
- PR #577 added Worker public-route `HEAD` semantics coverage.
- PR #578 added a public-route `OPTIONS` method-policy smoke test.
- PR #579 added a regression test proving rejected methods advertise only the contract's `GET`, `HEAD`, and `OPTIONS` methods and do not invoke the route handler.
- PR #579 was squash-merged as commit `15c09688e5d08ffdf3b2afb200d65cff1a86b7fe`. Its post-merge `Tests` workflow (run 46971269512) and `Cloudflare Worker Spike` workflow (run 46971269480) both completed successfully.

These are route/asset contract and regression-test improvements. They do not prove general asset fallback, complete route parity, production session integration, or deployment readiness.

### Remaining status

**Production decision remains NO-GO.** The blocking gates A–E above remain open unless separately supported by new implementation and verification evidence. In particular:
- The Worker Fetch adapter remains a partial, explicitly allowlisted transport; method-name overlap is not functional parity.
- The D1 session implementation remains a Cloudflare spike and is not, by this evidence, the production session backend.
- The current persistent Flask/bot hosting path remains authoritative.
- No Cloudflare resources, production secrets, D1 databases, DNS, OAuth redirect settings, deployments, or traffic cutovers were changed.

The method counts and missing-operation list in this document are historical inventory figures, not a verified 2026-12-02 measurement. Refresh the route-to-service inventory from current `main` before using any coverage percentage or selecting a new transport operation.


## Evidence checkpoint (2026-12-02 — main `f1fdd8f238daa9438406d1f52b35cf1691125cfe`)

This checkpoint records the additional merged route-operation scanner regression coverage. It does not represent a full route inventory refresh or close any production migration gate.

- PR #581 extends the AST route-operation contract scanner to recognize a local alias assigned from `get_bot_service()`.
- Its regression test proves that `service = get_bot_service(); service.health_snapshot()` is recorded as a direct `health_snapshot` operation.
- The scanner remains intentionally limited: it does not claim transitive-helper coverage or behavioral parity.
- PR #581 was squash-merged at `f1fdd8f238daa9438406d1f52b35cf1691125cfe`.
- Post-merge `Tests` workflow run 46974011740 and `Cloudflare Worker Spike` workflow run 46974011929 both completed successfully.

This is test-only evidence. It does not change the Worker capability surface, enable additional Flask routes, implement missing BotService operations, integrate production sessions, or prove production readiness.

**Production decision remains NO-GO.** No Cloudflare resources, production secrets, D1 databases, DNS, OAuth redirect settings, deployments, or traffic cutovers were changed.


## Evidence checkpoint (2026-12-02 — main `5b06b98ed14c33a2741544e84cdab945ab793717`)

This checkpoint records the completion of PRs #582 and #583 and their post-merge CI. It does not represent a full readiness audit or close any production migration gate.

- PR #582 records the PR #581 scanner evidence. Its post-merge `Tests` workflow completed successfully (run 46974768082).
- PR #583 adds `web/github_webhook.py` to the AST route-operation scanner's six-module inventory and asserts that `github_release_webhook` calls exactly `api_handle_github_release`.
- PR #583 was squash-merged as `5b06b98ed14c33a2741544e84cdab945ab793717`.
- PR #583 post-merge `Tests` workflow (run 46975433965) and `Cloudflare Worker Spike` workflow (run 46975433894) both completed successfully. The latter ran 108 unit tests, 5 staged Flask smoke tests, the local Worker smoke tests, and the real Nexus Flask WSGI smoke test successfully.

The scanner now explicitly includes all six documented Flask route modules. Its AST analysis remains limited to direct BotService calls and local aliases; it does not cover transitive helper calls or prove behavioral parity. The historical method counts and Worker coverage percentage above remain unrefreshed and must not be used as current measurements.

**Production decision remains NO-GO.** These changes are test and evidence improvements only. They do not add Worker capabilities, enable new routes, integrate production D1 sessions, create Cloudflare resources, provision production secrets, change DNS/OAuth settings, deploy Workers/Pages, or move production traffic.
