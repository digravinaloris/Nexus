# Cloudflare migration preparation checkpoint — 2026-12-02

## Decision and scope

- The owner has approved the visual direction in PR [#585](https://github.com/digravinaloris/Nexus/pull/585) as the design reference for the final Nexus website: pure OLED black surfaces, blue accent, Nexus bot logo, responsive mobile layout, and French/English selection.
- PR #585 remains a standalone frontend-only preview. It is not the production dashboard, does not call Flask routes or APIs, and must not be presented as a completed website migration.
- This approval is design approval only. It does not authorize Cloudflare resource creation, secret upload, production deployment, DNS or OAuth redirect changes, database migration, or traffic cutover.
- Preserve the existing production Flask/Discord bot host until all release gates are closed and cutover is separately approved.

## Audited repository baseline

- Main commit at this checkpoint: `e2d374d7b8370f2277ec5f1407a4404e068d7c25`.
- The dashboard design branch is `preview/cloudflare-dashboard-static-design`; latest reviewed preview commit at checkpoint time: `ca3aaf04e88267efa55363c09a636166fbd1de7c`.
- The preview PR is intentionally unmerged and has no verified CI run for its latest head. Its branch is one commit behind main and GitHub reports the refs as diverged; reconcile against current main before any future merge.
- The visual preview is a direction reference, not a production-ready static build artifact.

## Confirmed technical groundwork on main

### Flask application boundary

- `web/app_factory.py` exposes `create_web_app()` and `create_cloudflare_web_app()`.
- `create_cloudflare_web_app()` requires an injected session interface that advertises opaque-cookie sessions, encrypted server-side payloads, and server-side session storage, and implements OAuth state consumption, rotation, and revocation hooks.
- The app factory retains the existing JSON health route registration and applies central security headers and no-store handling to authenticated route classes.
- The existing production route modules remain Flask/Jinja-based and use the established web-to-bot service boundary.

### OAuth/session prototype

- `web/auth.py` calls the optional backend hooks for atomic OAuth state consumption, post-authentication session rotation, and revocation on logout/invalid-token paths.
- `cloudflare-spike/src/d1_session_interface.py` implements a Worker-specific D1 prototype with opaque random cookie IDs, digest-only lookup, AES-GCM-encrypted payloads, idle/absolute expiry, compare-and-swap updates, atomic OAuth-state consumption, rotation, and revocation.
- The prototype is exercised through `cloudflare-spike/src/flask_app_worker.py`; it is not yet a production session deployment.
- `cloudflare-spike/wrangler.flask.jsonc` still contains an all-zero placeholder D1 database ID. The prototype uses a local/spike schema and disposable test configuration. Do not provision production state from it.

### Worker transport and asset staging

- The Worker spike has a separate Fetch OAuth transport and signed Fetch BotService client. They remain isolated from the active production Flask startup path.
- `cloudflare-spike/scripts/stage_flask_app.py` stages an explicit source allowlist, templates, locales, and `Nexus.png`; this is a useful staging boundary, not proof that every template, asset URL, or route behaves correctly in a deployed Worker.
- The Cloudflare Worker route capability gate remains restrictive by design. Do not broaden public route exposure to make the dashboard appear complete.

## Blocking gaps — remain NO-GO for production

1. **Production session backend:** the production startup path must be shown to inject a reviewed durable server-side session implementation and enforce it on every authenticated Worker route. The isolated D1 adapter is not automatically production-ready.
2. **D1 operational design:** finalize non-production binding/schema ownership, migration strategy, backup/restore, cleanup, key provisioning and rotation, outage behavior, and environment separation before any real D1 use.
3. **BotService behavioral parity:** refresh the route-to-operation matrix against current main. Method-name presence alone is insufficient; every required operation needs DTO, guild scope, permission, error, timeout, size and mutation/idempotency contracts.
4. **Complete Worker route behavior:** validate all routes and methods, OAuth redirects/cookies, CSRF, guild permissions, verification, appeals, webhook handling, mobile API contracts, and unsupported-route behavior through the actual staged Flask app.
5. **Assets and templates:** prove the complete asset allowlist, relative/static URL handling, MIME types, missing-asset behavior, CSP/security headers, and Jinja template loading. Keep `/` as JSON health.
6. **Frontend integration:** convert the approved visual direction into the actual dashboard incrementally while preserving server-side authorization, CSRF, accessibility, localization, and mobile behavior. The preview's fictional data and local-only controls must not be reused as real functionality.
7. **Operations and rollback:** define observability, service health, capacity/limits, incident response, backup recovery, rollback, and a release candidate with exact green CI evidence.

## Recommended next implementation sequence

1. Refresh the route-to-BotService inventory and capability manifest from current main; mark each route/method as implemented, prototype-only, unsupported, or blocked with evidence.
2. Complete a production session integration design and test contract before wiring any D1 binding or Worker production entry point.
3. Add missing read-only dashboard DTO operations in small PRs, with schema and guild-authorization tests; keep privileged mutations behind separate reviews.
4. Extend Worker staging and smoke tests for all reviewed templates/assets, and verify the existing JSON health endpoint remains unchanged.
5. Integrate the approved blue/OLED responsive design into real dashboard templates only after the backend contracts and session model for each screen are ready.
6. Run full local/CI parity and security checks on a release candidate. Keep production unchanged until a separate explicit cutover approval.

## Safety boundary

No deployment, Cloudflare account/resource creation, D1 production database creation, production secret changes, DNS changes, OAuth redirect URI changes, bot-host migration, or traffic cutover is part of this preparation checkpoint.


## Follow-up verification (2026-12-03)

The route-to-service inventory was rerun against `main` at `e2d374d7b8370f2277ec5f1407a4404e068d7c25` and refreshed in [CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-11-28.md](CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-11-28.md).

The verified method-name counts remain 83 interface operations, 78 distinct operations referenced by the six Flask route modules, 40 signed HTTP operations, and 39 Worker Fetch operations. The Worker client overlaps 35 of the 78 route-used operations; 43 remain absent. The Worker route gate remains default-deny and only the explicitly declared health/favicon endpoints are enabled by default. This is not behavioral parity or a production readiness claim.

Next implementation work should begin with a bounded, read-only route DTO whose consumer and authorization contract are explicit. Do not port privileged mutations to improve the coverage ratio.


## Follow-up verification (2026-12-03 — main `28572f8037e4130ffd1e76c6c73b01d976f0bdc8`)

- Public-page presentation PR #601 (status/appeal pages) and PR #602 (Turnstile verification pages) are merged. They changed templates and focused template tests only; no route handlers, BotService operations, Worker transport, route gate, or Cloudflare runtime configuration changed.
- PR #602 was merged after its complete pull-request test job succeeded. The post-merge `push` workflow run `47207353365` also completed successfully; its `test` job and all steps were green.
- The route-to-service scan was rerun against this exact `main` SHA. Counts remain: 83 BotService interface operations, 83 in-process adapter operations, 78 distinct route-used operations, 40 signed HTTP operations, 39 Worker Fetch operations, and 39 Worker capability names. The Worker client overlaps 35/78 route-used operations (44.9%); 43 remain absent.
- The Worker route gate remains default-deny: only the health and favicon endpoints are enabled by default; public status remains opt-in. Capability membership does not enable a route.
- No production session backend, D1 resource, Worker route, DNS, OAuth redirect, secret, or deployment was changed by these presentation PRs.

The migration remains **NO-GO for production**. Continue with per-route session, authorization, DTO, error/timeout, asset/template, and end-to-end parity evidence. Do not treat method-name overlap as readiness.
