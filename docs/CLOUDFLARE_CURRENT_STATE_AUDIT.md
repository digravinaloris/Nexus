# Cloudflare migration: current-state audit

Audit date: 2026-12-26  
Audited baseline: `main` at `9d32a579dbdd18b88dd4b5f9f2975a01d97053d9` (after PR #944). Historical sections below retain their original audit dates and baselines.

## Executive summary

> **Current authentication decision (2026-12-26):** Nexus uses Discord OAuth only. Google sign-in, account linking, refresh-token storage, and the Worker Google-link status capability have been removed. Any Google-link references retained in the historical PR chronology below describe retired implementation and are not current requirements.

Nexus already has substantial migration groundwork. The Flask route layer is separated from `main.py` and consumes a transport-neutral `BotService`; the isolated Cloudflare Python Worker spike has exercised Flask WSGI, local D1, Web Crypto, encrypted session records, expiry, rotation, revocation, and a signed Worker Fetch transport in the actual local Worker runtime.

**The application is not ready to move to Cloudflare.** The production web app still runs in the same process as the Discord Gateway bot and its active adapter is in-process. The default runtime still uses Flask's readable signed-cookie session, although an encrypted, opaque-cookie MongoDB session backend and opt-in runtime wiring have since been implemented and covered by OAuth integration tests. That backend is not enabled or staging-validated. The Worker spike remains a compatibility proof, not a deployable copy of the Nexus web application.

This audit is documentation-only. It does not change runtime behavior, dependencies, secrets, hosting, DNS, or Cloudflare resources.

## What is already in place

### Web application boundary

- `web/app_factory.py` constructs the Flask application without importing `main.py`; on the 2026-12-16 baseline it registers the public, OAuth, dashboard, verification, and GitHub webhook route modules, plus CSRF and security-header behavior. It does not register a mobile REST API module.
- Web route modules use `get_bot_service()` rather than importing the Discord bot directly.
- `web/in_process_bot_service.py` preserves the current deployment by adapting the existing bot, stores, and event loop.
- The historical mobile REST API implementation had request-size limits, bounded API-key handling, stable error responses, and a generic unexpected-error handler; its source module is absent from the current baseline.
- Dashboard and authenticated routes receive no-store cache headers; baseline browser security headers are registered centrally.

### Cloudflare proof work

- `cloudflare-spike/` is isolated from the production bot application and has its own Wrangler/Python project.
- The documented CI spike validates Flask WSGI startup, local D1 operations, atomic one-time state consumption, session rotation/revocation, Web Crypto SHA-256/AES-GCM, encrypted record persistence, and expiry behavior.
- The spike includes a Worker-native Fetch client for signed requests to a local mock endpoint, including configuration and response failure checks.
- The internal bot endpoint is opt-in and disabled unless explicitly configured. The spike does not connect to a production bot host or Cloudflare account.

## Confirmed blockers

### 1. Production OAuth sessions are still client-side

The production app factory uses Flask's default session interface unless a custom interface is injected. The current OAuth flow stores `oauth_state`, its timestamp, and the PKCE verifier in the session, then stores the Discord `access_token` after login. Flask's default signed-cookie session is readable by the browser: signing protects integrity, not confidentiality.

The removal of the unused refresh token reduced exposure, but it did not solve the access-token exposure. The server-side D1 session implementation in `cloudflare-spike/` is disposable proof code and is not wired into the production app.

**Gate (implementation complete; rollout still blocked):** the opt-in MongoDB backend now provides opaque high-entropy cookies, hashed lookup keys, AES-GCM-encrypted server-side payloads, atomic OAuth-state consumption, session rotation/revocation, idle and absolute expiry, and fail-closed storage errors. Tests cover cookie opacity, Discord OAuth lifecycle, concurrency, key rotation, and storage outages. Google sign-in and account linking were removed on 2026-12-26; Discord OAuth is the only supported provider. The normal runtime still uses Flask's default signed-cookie interface unless `NEXUS_SESSION_BACKEND=mongodb` is explicitly configured. Do not enable it in production until a real staging environment validates Discord login/callback, logout/revocation, concurrent callbacks, MongoDB outage/reconnect, restart behavior, key rotation, and rollback. Never place session keys in the repository or chat.

### 2. The production web app is still coupled to the bot process

`main.py` creates the Discord bot and MongoDB client, builds the Flask app, starts Waitress in a thread, and then runs the Discord Gateway. The production adapter still reaches the live bot, MongoDB-backed stores, and bot event loop.

The route/service boundary is useful and should be preserved, but it does not yet make the web app independently deployable. Cloudflare must not host the Discord Gateway process or open the current PyMongo connection.

**Gate:** keep Discord Gateway and MongoDB ownership on a persistent Nexus bot service. The Worker must call a narrowly scoped, authenticated HTTPS API and must never import bot runtime modules, access raw collections, or invoke the bot event loop.

### 3. Remote BotService parity is incomplete

The remote boundary has advanced since the previous audit. `SignedHttpBotService` and the signed internal dispatch endpoint include an explicit allowlist for health/status, guild discovery and authorization, configuration projections, dashboard overview/settings/roles, sanction and audit snapshots, warnings, appeals snapshots, and case-ID-based appeal claim/release/resolve operations. Earlier PRs also added mobile REST transport methods, but PR #624 deliberately removed the Nexus-side mobile REST integration; those methods are not active routes or migration requirements. Calendar support was also removed in PR #624. The raw `api_config_snapshot` remains local-only.

The Cloudflare-native `CloudflareFetchBotService` in `cloudflare-spike/` still implements a smaller subset of this surface. It is a local runtime proof and is not wired into the production `create_web_app()`; the app continues to use its in-process adapter. Other dashboard writes, moderation, verification, public security flows, webhook delivery, and complete Worker route parity are not transported. A passing health or snapshot request does not establish full website parity.

**Gate:** generate a method-by-method route usage matrix, then add narrow DTO schemas and transport tests in small groups. Add privileged mutations only with server-side identity/permission checks, idempotency, audit logging, bounded payloads, and stable error mapping.

### 4. Worker proof is not production route parity

The current Worker entry point is a local spike with fixture routes and test-only keys. It is not the production `create_web_app()`, does not prove all current Jinja templates/assets work under the Worker runtime, and does not establish parity for the complete HTTP surface.

The root `requirements.txt` also describes the combined bot/web process, including Discord.py, PyMongo, Waitress, image/PDF/reporting libraries, and other packages that must not be blindly bundled into the Worker.

**Gate:** maintain a separate Worker dependency manifest and prove the production app import graph is free of bot/database runtime modules. Audit each dependency and template/static asset path. Keep heavy or incompatible operations on the persistent service where appropriate.

### 5. Pages/Worker split and operational readiness remain open

The existing inventory identifies route groups, but the complete template/static asset map, cache policy per route, redirects, environment/binding matrix, production migrations, backup/restore, monitoring, and rollback procedure still need implementation-level validation.

Pages should serve static assets where appropriate; the Worker should handle dynamic Flask-compatible routes. Do not treat Pages as a host for the existing Flask process.

## Recommended implementation order

1. **Keep the route-to-service inventory current.** PR #773 expands the maintained AST scanner in `cloudflare-spike/tests/test_route_operation_contract.py` to follow repository-local imported helpers and imported route decorators, including their nested wrappers. Its tests now guard the previous inventory as a lower bound and explicitly cover the `guild_presence` call reached through dashboard authorization. Exact post-expansion totals are not pinned yet; do not present the old 50/27/23 counts as current coverage. The older 60-operation/25-overlap inventory is also historical and not directly comparable.
2. **Validate the opt-in MongoDB server-side session backend in staging.** PRs #753–#756 and #758–#759 implement the store, encrypted Flask interface, opt-in runtime wiring, Discord OAuth integration coverage, and an exact-host OAuth transport regression. Google-link integration coverage and the associated feature were subsequently retired by PRs #938–#939. The default runtime remains unchanged. Provision a dedicated 32-byte AES key through the staging secret manager, validate login/logout, concurrency, outage/reconnect, restart, key rotation, and rollback, then make a separate activation decision. Do not deploy or enable it as part of migration preparation.
3. **Close remaining route-service gaps with operation-specific contracts.** The bounded `public_submit_appeal`, principal-bound audit operations, and token-bound Turnstile operations are included in the Worker capability allowlist. PR #773 brings repository-local imported helpers and authentication decorators into the route scan, but exact post-expansion totals still need a full inventory pass. Do not bulk-forward remaining operations; choose one narrow operation at a time and review identity binding, bot-side authorization, DTO shape, replay/idempotency, rate limits, audit behavior, and failure semantics.
4. **Separate web and bot runtime configuration.** Add a separately testable Worker app entry point and explicit dependency allowlist without changing the existing Render startup path.
5. **Prove parity for supported routes and assets.** Validate OAuth, dashboard permissions/actions, appeals, verification, and GitHub webhook behavior; inventory templates, assets, cache rules, redirects, and dependency compatibility. PR #624 deliberately removed mobile REST and calendar features, so neither is part of current migration parity.
6. **Complete release readiness.** Document bindings/environment variables, secrets rotation, migrations/backups, monitoring, rollback, and operator steps. Request separate approval before any Cloudflare resource creation or production cutover.

## Non-goals and safety constraints

- No deployment, Cloudflare account/resource creation, secret upload, DNS change, OAuth redirect URI change, or production traffic cutover.
- Do not modify or remove the current Render/Flask startup path during preparation.
- Do not move the Discord Gateway bot into a request-scoped Worker.
- Do not connect a Worker directly to MongoDB Atlas through PyMongo.
- Do not treat the isolated spike's test keys, D1 schema, or session implementation as production-ready.
- Preserve currently supported route paths, authorization checks, CSRF behavior, and private-response cache controls. Mobile REST and calendar contracts were retired by PR #624 and are not migration gates.

## Audit evidence

Reviewed on the audited `main` baseline:

- `main.py`, `requirements.txt`
- `web/app_factory.py`, `web/auth.py`, `web/public.py`, `web/dashboard.py`, `web/verify.py`, `web/github_webhook.py`, `web/bot_service.py`, `web/in_process_bot_service.py`, `web/http_bot_service.py`
- `cloudflare-spike/src/worker.py`, `cloudflare-spike/src/bot_service_client.py`, `cloudflare-spike/src/d1_session_interface.py`, `cloudflare-spike/wrangler.jsonc`

## Progress since the 2026-11-27 audit

The following changes are present on the audited `main` baseline:

- PRs #328-#329 add an explicit REST-safe configuration projection and signed transport; raw Mongo configuration is not exposed.
- PR #331 adds a separate allow-listed dashboard configuration read model and removes dashboard route reads of the raw config snapshot.
- PRs #332-#335 extend signed transport for dashboard config, upcoming calendar events, owner/admin authorization checks, and candidate-guild filtering.
- PRs #336-#343 organize root-level compatibility modules and extract runtime initialization/shutdown/startup helpers from `main.py`. These reduce entrypoint complexity but do not by themselves move the web process to Cloudflare.

The main remaining blockers are unchanged: production OAuth still stores the Discord access token in Flask's readable signed cookie; production web routes still use the in-process adapter; the Cloudflare Fetch adapter is not wired into the production app; and complete route/template/static-asset parity is not proven.

## Progress after the 2026-11-27 audit checkpoint

- PR #368 records Worker-spike cookie-policy assertions (cookie name, `SameSite=Lax`, host-only scope, and the intentional local HTTP test setting). This is test coverage only; it does not make the prototype production-ready.
- PR #372 makes expired-session and Discord-401 paths clear local session data even when backend revocation fails, preventing credentials from remaining in the current request session.
- PR #373 strengthens the OAuth rotation-failure regression test to assert the session is completely empty after a failed rotation.
- These OAuth lifecycle changes improve failure handling but do not replace the required production server-side session store. The signed-cookie access-token exposure remains a release blocker.
- `docs/cloudflare-full-site-migration.md`, `docs/CLOUDFLARE_COMPATIBILITY_INVENTORY.md`, `docs/CLOUDFLARE_WORKER_SPIKE.md`, `docs/CLOUDFLARE_BOT_SERVICE_CONTRACT.md`


## Latest inventory checkpoint (2026-11-28)

The refreshed route-to-service inventory is maintained in `docs/CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-11-28.md` and was updated after PR #364 and merged in PR #365. Its source scan currently reports 81 declared BotService operations, 78 route-used operations, 31 Worker Fetch operations, 29 directly route-used overlaps, and 49 route-used operations still absent from Worker Fetch. These are method-name counts, not functional parity. PR #364 adds the read-only global-lock-state operation to Worker Fetch; security-sensitive lock mutations remain unported.




## Progress after the 2026-11-28 transport work (PRs #375-#380)

- PR #375 adds compare-and-swap revision checks to the disposable D1 session adapter and atomically consumes OAuth state/PKCE data. This remains confined to `cloudflare-spike/`; it does not replace the production Flask cookie session.
- PR #376 adds a bounded, validated public-template marketplace metadata snapshot to the signed HTTP transport. It does not expose the full template payload or wire the Worker into production.
- PR #377 adds the signed calendar duplicate-check read operation.
- PR #378 adds the signed dashboard presence-viewer read operation.
- PR #379 adds the signed dashboard presence heartbeat operation, retaining the existing short-lived bot-side heartbeat.
- PR #380 adds the dashboard presence-viewer operation to the isolated Cloudflare Worker Fetch client, with response count, name-length and serialized-size limits plus malformed-response tests.

These changes improve the transport building blocks but do not close the overall route parity gap. The Worker Fetch client remains isolated, and its operation count is not a measure of route or behavioral parity. The next transport candidates that remain absent include privileged writes, full template import, audit export, verification, moderation, appeal actions and public security flows. Those must not be added as generic method forwards: each needs its own actor identity, bot-side authorization, schema, size limits, idempotency/audit requirements and failure semantics.

The immediate release blockers remain unchanged:
1. Production OAuth still uses Flask's readable signed-cookie session for the Discord access token.
2. The active production web adapter is still in-process with the bot runtime.
3. The Worker Fetch client is not injected into the production app.
4. Production route, template, static-asset and operational parity is not proven.

No Cloudflare deployment, production secrets, DNS, OAuth redirect changes or traffic cutover were performed.

## Route-inventory refresh (2026-12-16)

The 2026-11-28 operation counts above are superseded by [`CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md`](CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md), audited against `main` at `782ef67a117ba14a3f37a57d805833dced5ea11c`. The current app factory registers five route modules with 49 unique BotService operations; the isolated Worker Fetch adapter and capability allowlist cover 23 of those method names. The current repository does not contain or register the older `web/rest_api.py` mobile API module. Recheck that route surface before using the historical migration plan for cutover planning. The mobile REST API was deliberately removed by PR #624 and is excluded from current migration parity work; the surviving transport methods are legacy capabilities, not active routes.


## Security checkpoint (2026-12-22 — after PR #736)

The security and CI hardening sequence has advanced on `main` through PR #736 (merge commit `732ac3c20aa93c49c64534ec4eeb5e1f746ae903`). Relevant merged work includes:

- PR #703 consolidates least-privilege workflow permissions, bounded timeouts, concurrency cancellation, immutable third-party action pins, and Worker smoke-test dependency/import fixes.
- PR #704 makes the Cloudflare Worker BotService boundary fail closed when no remote service is configured, without changing the existing Render/non-Worker app path.
- PR #706 makes GitHub release webhook claims and explicit `/resend` recovery concurrency-safe while preserving plain-text announcements.
- PRs #707–#736 continue targeted security and reliability hardening across dashboard links, transcript attachments, verification, logs, OAuth-adjacent state transitions, and Semgrep CI baselining. PR #736 makes main-push Semgrep compare against the previous commit while retaining non-blocking scheduled/manual full scans for the known historical finding backlog.

Post-merge validation for PR #736 completed successfully on the exact merge commit: **Tests** and **Security and Code Quality** both concluded `success`.

### Remaining production authentication blocker

The default-runtime session exposure remains real: `main.py` continues to use `create_web_app()` without the MongoDB session interface unless the operator opts in through `NEXUS_SESSION_BACKEND=mongodb`. The default Flask signed-cookie session therefore still exposes the Discord access token to anyone who obtains the cookie. Secure/HttpOnly/SameSite cookie flags do not encrypt its contents. The opt-in MongoDB interface is implemented and covered by tests, but it has not been validated against a real staging MongoDB deployment or enabled in production.

Do not treat PR #736, the Worker spike, or the merged MongoDB session implementation as proof of production activation. The remaining session gate is staging validation with a dedicated key provisioned through a secret manager, including restart/reconnect, outage, concurrent Discord OAuth, logout/revocation, key rotation, and rollback tests. Keep the existing Render startup path operational during preparation; no Cloudflare resources, secrets, DNS, OAuth redirect changes, deployment, or traffic cutover are authorized by this audit update.


## Session backend and OAuth verification update (2026-12-24 — after PR #759)

The session implementation status has changed since the 2026-12-22 checkpoint above. The following PRs are merged on `main`:

- PR #753 adds atomic, lazy MongoDB session-store primitives, including a unique session-hash index, TTL cleanup, expiry checks, compare-and-swap updates, and revocation.
- PR #754 adds the Flask server-side session interface with opaque `__Host-nexus_session` cookies, AES-GCM-encrypted payloads, versioned keys, idle/absolute expiry, OAuth-state consumption, rotation, revocation, and fail-closed storage handling.
- PR #755 adds opt-in runtime wiring through `NEXUS_SESSION_BACKEND=mongodb`. The lazy database provider accounts for the fact that Flask starts before Discord's `on_ready()` initializes MongoDB.
- PR #756 adds Discord OAuth lifecycle integration coverage against the MongoDB-backed interface.
- PR #757 was closed as superseded by PR #758; it was not merged.
- PR #758 adds Google account-linking integration coverage against the MongoDB-backed interface.
- PR #759 hardens the OAuth transport-host regression test by validating the exact HTTPS host and path rather than using substring matching.

**Important rollout distinction:** these changes make the backend available in code; they do not activate it. The standard runtime remains on Flask's default signed-cookie session unless the operator explicitly sets `NEXUS_SESSION_BACKEND=mongodb`. No production secret was provisioned, no deployment was performed, and no Cloudflare resource or traffic cutover was performed.

The current implementation gate is therefore **real staging validation and an explicit activation decision**, not another implementation of the same session primitives. Follow `docs/MONGODB_SESSION_BACKEND.md` for the required environment variables, key provisioning, rotation, and rollout checks. Keep the AES key in a secret manager; do not commit it or share it in chat.

The route-to-service inventory was also refreshed by PR #746 and now records 60 route-used BotService operations, with 24 name-level overlaps in the Worker Fetch client/allowlist at its 2026-12-23 checkpoint. The bounded `public_submit_appeal` operation is included in that Worker surface. This remains a method-name inventory, not behavioral parity or production readiness; the Worker remains default-deny and isolated.


## Cloudflare transport checkpoint (2026-12-24 — after PR #761)

The latest route/service inventory and transport boundary were rechecked on `main` after PR #760 and PR #761:

- PR #760 refreshed the Cloudflare audit inventory; PR #761 added the explicit, bounded `api_record_audit` operation to the Signed HTTP and Cloudflare Fetch clients and the Worker capability allowlist.
- The current inventory records 60 unique route-used BotService operation names. The Worker Fetch client and allowlist cover 25/60; 35 route-used operations remain outside the Worker boundary.
- The Worker remains isolated and default-deny for application routes. Matching method names do not prove session binding, guild authorization, DTO/side-effect parity, or production readiness.
- PR #761 was merged after all workflow jobs passed on its exact head SHA. Its feature branch was deleted after verifying it pointed to the merged head.
- `main` is at merge commit `a8af6a684a3dbda75669b8c7cbc189d0a6d76c2b`. There were no open pull requests at the completion of this checkpoint.
- No deployment, Cloudflare resource creation, secret provisioning, DNS change, OAuth redirect change, or traffic cutover was performed.

The remaining transport work must continue one operation at a time. In particular, do not expose dashboard mutations, verification challenges, or public kill-switch operations until the Worker request is cryptographically bound to the authenticated user and the bot host independently enforces the relevant guild/user authorization. The MongoDB session backend also remains opt-in and requires real staging validation before any activation decision.

## Security and verification transport checkpoint (2026-12-24 — after PR #769)

This checkpoint supersedes the earlier PR #761 transport summary above. The following security changes are merged on `main`:

- PR #763 disabled Worker identity checks until they could be bound to a trusted principal.
- PR #765 added the authenticated Discord principal to the HMAC-signed Worker request envelope; the bot host derives the principal from the server-side session.
- PR #766 added bot-side guild authorization for dashboard snapshots and operations, failing closed when the principal or permission check is unavailable.
- PR #767 moved dashboard audit attribution to the signed principal on the bot host.
- PR #768 restricted generic Worker `api_record_audit` writes to global events. A non-null actor must match the signed principal; anonymous global system events remain supported.
- PR #769 completed the Turnstile verification transport with token-only host-side completion and bounded failed-attempt counting.

### Current verification contract

The public verification route now uses the minimal `verify_challenge_form_snapshot` DTO for page rendering. After a successful Turnstile check, it calls `verify_complete(token)` only. The bot host:

1. Loads the authoritative challenge record from storage.
2. Atomically consumes the still-live, unused challenge with attempts remaining.
3. Derives the guild and member IDs exclusively from that stored record.
4. Applies the verification roles and records the audit event on the host.

The Worker does not submit guild/member IDs for role assignment or audit attribution. Replayed, expired, exhausted, or malformed challenges fail closed. Failed Turnstile attempts use the token-only `verify_record_failed_attempt` operation, and the storage update is bounded by the challenge's configured maximum. The Worker response is a strict, minimal result DTO.

### Current Worker boundary

- The explicit Worker capability allowlist contains **42 operations**, verified by the Worker capability test. This is a raw allowlist size, not a route coverage percentage.
- Dashboard audit writes use `dashboard_record_audit`; the host derives the actor from the signed principal and enforces the admin check.
- Generic `api_record_audit` is global-only on the Worker. Guild-scoped audit writes must use a dedicated host-validated operation.
- Public verification is exposed only through token-bound operations. The older raw challenge lookup, mark-used, and caller-supplied role-grant sequence are no longer used by `web/verify.py`.
- PR #771 recorded the pre-expansion AST result: 50 direct/same-module-helper operations, 27 Worker-covered, and 23 not covered. PR #773 expands the scanner across repository-local imported helpers and decorator wrappers; those earlier counts are now historical, not the current route total. The tests validate imported-helper/decorator behavior and lower-bound invariants, not full behavioral parity.

### Remaining release blockers

The security work above does **not** make the Cloudflare migration production-ready:

- The production app still uses the in-process BotService adapter; the Worker Fetch client remains isolated.
- The MongoDB server-side session backend remains opt-in and has not been validated in a real staging environment.
- No production session key has been provisioned.
- Full route/template/static-asset parity, deployment configuration, monitoring, backups, rollback, and operational readiness remain unproven.
- Other privileged mutations and public security flows remain outside the Worker allowlist unless explicitly reviewed and given their own identity, authorization, DTO, replay/idempotency, and regression contract.

PR #773 passed all eight checks on head `9d1cc96972fee8b081cdce257876107b49f48166` and was squash-merged as `f5fc3aa1918ab274de7ca57cc1accc25056bc7f6`. `main` is at that merge commit; there were no open PRs immediately after the merge.

No deployment, Cloudflare resource creation, secret provisioning, DNS change, OAuth redirect change, or traffic cutover was performed.


## Current security transport checkpoint (2026-12-24 — after PRs #775–#789)

This section supersedes the older PR #761 and PR #769 checkpoint summaries above. Those entries are retained as historical records; their operation counts and statements about the latest main commit are not current.

- The Worker capability allowlist contains **53 explicitly named operations**. This is not a route-coverage or behavioral-parity percentage. The maintained AST scanner uses lower-bound assertions, and route enablement must be reviewed separately from method availability.
- Dashboard configuration writes now use bounded, operation-specific contracts rather than the generic `api_update_config` writer. Numeric settings and resource/channel/role settings are validated on the bot host, including live guild membership, safe role hierarchy, and distinct verification roles (PRs #786–#787).
- Dashboard command-role changes remain guild-owner-only, with bot-host role membership validation and rejection of `@everyone`. Template import applies those owner-only permission deltas only through dedicated operations; non-owner admins can import the remaining portable settings without gaining command-role control (PRs #775, #782–#783).
- Appeal case claim, release, and resolution operations require a signed Discord principal and bot-host guild-admin authorization (PR #784).
- Google account linking and its Worker status operation were removed on 2026-12-26. Discord OAuth is the only supported login provider.
- The latest route inventory was clarified in PR #789: its earlier 35-operation remaining list is a historical pre-expansion snapshot, not the current gap list. Use `docs/CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md` and the maintained AST contract tests for current operation-level review.
- Internal BotService dispatch remains opt-in and default-deny. The Cloudflare Worker Fetch client is still an isolated migration proof and is not wired into production `create_web_app()`. MongoDB server-side sessions remain opt-in and require real staging validation.
- Production readiness is still unproven: complete route/template/static-asset parity, deployment configuration, monitoring, backups, rollback, session-key provisioning, and operational validation remain outstanding.

The latest verified `main` commit at this checkpoint is `2d30c977e4e62249f14b7e52c2ff7803c24bc9ac` (PR #789). PRs #785–#789 were merged only after their required checks passed. No Cloudflare deployment, resource creation, secret provisioning, DNS change, OAuth redirect change, or production traffic cutover was performed.


## Current-state checkpoint (2026-12-25 — after PRs #862–#864)

This checkpoint supersedes the older "latest main" statements above. Earlier sections remain as dated historical audit evidence.

- PR #862 removed the cancelled Nexus Utils companion service, its Render blueprint, and its optional ticket-transcript upload integration. The bot's existing Render service and direct Discord transcript delivery were preserved; no hosting migration or deployment was performed.
- PR #863 removed the remaining current-runtime Nexus Utils reference from `docs/PROJECT_STRUCTURE.md`.
- PR #864 corrected `SECURITY.md` to distinguish the default Flask signed-cookie session from the implemented, opt-in MongoDB session backend. The backend supports opaque browser identifiers, hashed lookup keys, AES-GCM-encrypted server-side payloads, OAuth-state consumption, session rotation/revocation, expiry, and fail-closed storage errors. It is not enabled by default.
- The normal Render runtime still uses the in-process BotService adapter. The isolated Cloudflare Worker Fetch client is not wired into the production app.
- The default Flask cookie session remains a confidentiality limitation: the Discord access token is readable by anyone who obtains that signed cookie. Cookie flags provide transport/browser protections, not encryption.
- The MongoDB session backend must pass real staging validation—including Discord login/callback, logout/revocation, concurrent callbacks, MongoDB outage/reconnect, restart behavior, key rotation, and rollback—before production activation or use as a Cloudflare migration foundation. Follow `docs/MONGODB_SESSION_BACKEND.md`; do not provision keys in the repository or chat.
- Full Worker route/template/static-asset parity and production operational readiness remain unproven. Keep the Worker isolated and default-deny. No Cloudflare resource creation, secret provisioning, DNS change, deployment, OAuth redirect change, or production traffic cutover has occurred.

The verified `main` commit at this checkpoint is `a2572a15e55ed34753cea4b490cf07de7d15da2b` (PR #864). PR #862, #863, and #864 were merged only after their required checks passed. There were no open pull requests immediately after this checkpoint.


## Latest verified checkpoint (2026-12-26 — after PRs #938–#944)

This checkpoint supersedes older statements above wherever they describe current authentication or staging safety. Older route counts and PR chronologies remain historical unless explicitly re-audited.

- PRs #938–#939 removed Google sign-in, account linking, their routes, callbacks, backend operations, dependencies, and associated tests. Discord OAuth is the only supported login provider. Historical Google references in this audit or older inventories must not be interpreted as active routes, operations, or staging requirements.
- PR #940 added a read-only staging preflight. PR #942 rejects reused secret values across the required staging secret classes. PR #944 further restricts the preflight to the isolated Worker name `nexus-staging`, D1 database name `nexus-staging`, explicit `workers_dev: true`, and no custom domains or routes.
- PR #943 makes BotService anti-replay nonces single-use immediately after signature verification, including requests later rejected by authorization.
- The isolated Cloudflare D1 database `nexus-staging` exists in the EU jurisdiction. It has not been migrated or populated. No Worker has been deployed, no secrets have been configured, and no DNS, production site, Render service, or production OAuth configuration has been changed.
- The Worker remains a default-deny migration proof, not a complete deployable copy of the Nexus website. Its route gate enables only the explicitly reviewed health/static routes by default. OAuth, dashboard, verification, appeals, webhook, and other application routes remain gated pending end-to-end parity and security review.
- The existing D1 session migration is explicitly marked as local/CI groundwork. Do not apply it to the staging database or treat it as a production schema without a separately reviewed migration plan.
- The bot remains on Render. Cloudflare migration work is limited to the website/dashboard/API; Nexus Utils, Google login, and music/Lavalink are not migration targets.

Verified `main` baseline: `9d32a579dbdd18b88dd4b5f9f2975a01d97053d9` (PR #944). At the time of this checkpoint, post-merge Tests and Cloudflare Worker Spike workflows had succeeded; CodeQL and dependency audit were still running. Recheck exact commit workflow status before any later release decision.

No Worker deployment, D1 migration, secret provisioning, DNS change, production OAuth redirect change, Render change, or production traffic cutover is included in this checkpoint.


## Verified checkpoint after PR #947 (2026-12-26)

Verified baseline: `main` at `f400cd3511bd16628fa9e56457b590a9adce6148`.

- PRs #938–#939 removed Google authentication and the retired Google-link backend. Discord OAuth is the only supported login provider.
- PR #940 added the read-only local staging preflight. PR #942 added checks that reject reused secret values. PR #944 restricted the preflight to an isolated `nexus-staging` Worker and `nexus-staging` D1 target, with `workers_dev` required and custom routes/domains rejected.
- PR #947 tightened the D1 session migration: encrypted session ciphertext must meet the adapter's minimum authenticated-payload length, and a session rotation target cannot equal its own session hash. Regression tests cover both invalid rows.
- PR #947 is merged. The post-merge Tests, Cloudflare Worker Spike, and Security and Code Quality workflows all completed successfully, including secret scanning, Python static checks, dependency audit, Semgrep, and CodeQL.
- The Cloudflare account currently has a dedicated EU D1 database named `nexus-staging`. It remains blank: no migration has been applied and no session table has been created.
- No Cloudflare Worker has been deployed. No staging secrets, OAuth callback configuration, or BotService staging endpoint have been provisioned. No DNS, public website, production OAuth, or Render settings have been changed.

The staging D1's existence is not evidence that the Worker application is deployable. The Worker route gate remains default-deny, with only the JSON health endpoint and two public static assets enabled by default. Dashboard, OAuth, verification, appeals, webhook, and moderation routes remain unavailable. Continue treating `cloudflare-spike/` as an isolated compatibility proof, not the complete production website.

This checkpoint records repository and Cloudflare resource state only. It does not authorize applying migrations, configuring secrets, deploying a Worker, changing OAuth callbacks, changing DNS, or moving production traffic.


## Verified checkpoint after PR #949 (2026-12-26)

Verified `main` baseline: `14c63ccc18b9a27a84ed3eead0980a61f5b6fece`.

- PR #949 requires every non-null D1 session `rotated_to` value to belong to a row with `revoked_at IS NOT NULL`, while retaining canonical lowercase hash and non-self-reference constraints. SQLite regression tests reject an unrevoked rotation and accept a revoked session with a rotation target.
- PR #949 was squash-merged only after all eight PR checks succeeded: CodeQL, Python static checks, dependency vulnerability audit, Semgrep, application/Worker tests, local Worker, and secret scanning.
- Post-merge workflows on the resulting `main` commit all completed successfully: Tests, Cloudflare Worker Spike, and Security and Code Quality.
- The schema change remains source/CI groundwork only. It has not been applied to the Cloudflare D1 database.

The isolated EU D1 database `nexus-staging` remains blank. No Worker has been deployed; no staging secrets, Discord OAuth callback, or dedicated HTTPS BotService endpoint have been configured. The Worker route gate remains default-deny and does not provide complete website parity. Nexus bot hosting remains on Render.

No D1 migration, Worker deployment, secret provisioning, OAuth change, DNS change, production website traffic change, or Render change was performed for PR #949.


## Verified checkpoint after PRs #951–#952 (2026-12-27)

Verified `main` baseline: `db89e7f323ee2d23fcd3703b25c300f40a04f772`.

- PR #951 added the Cloudflare-native Fetch transport for Turnstile verification. It validates the fixed endpoint and POST form, disables redirects, applies a bounded timeout and response-size/content-type checks, and strictly parses the JSON response. The Worker entry point injects this transport without enabling verification routes.
- PR #952 declares the verification page and submission route contracts explicitly while keeping both disabled. The regression test asserts that neither route is enabled by default nor included in the optional-public route set. Enabling the public status page cannot implicitly enable verification.
- PR #952 was squash-merged after all PR checks succeeded. The post-merge Tests, Security and Code Quality, and Cloudflare Worker Spike workflows on this exact `main` commit all completed successfully.
- The route gate remains default-deny. These transport and contract changes do not establish end-to-end verification parity and do not enable OAuth, dashboard, appeal, webhook, or verification routes.
- The dedicated EU D1 database `nexus-staging` remains blank. The local/CI session migration has not been applied. No Worker has been deployed, no staging secrets or Discord OAuth callback have been configured, and no BotService staging endpoint has been provisioned.
- Nexus bot hosting remains on Render. No DNS, public website, production OAuth, Render, or production traffic changes were made.

This checkpoint is a repository and staging-state record only. It does not authorize applying a D1 migration, provisioning secrets, deploying the Worker, changing OAuth callbacks or DNS, or moving production traffic.
