# Cloudflare web-to-bot service contract

Status: architecture contract for the full-site Cloudflare migration. The isolated Flask/Python Worker, D1 session spike and Web Crypto primitives have been validated in CI. The signed BotService network dispatch is implemented in the persistent Flask service and Worker client, but remains disabled by default. The D1 session implementation is still a spike and is not yet a provisioned, production session store. This repository state is not a production migration or cutover.

## Architecture boundary

```text
Browser
  |
  v
Cloudflare Pages (static assets)
  |
  v
Cloudflare Python Worker (Flask-compatible web app)
  |  signed, bounded HTTPS requests
  v
Nexus Bot Service (persistent host; Discord Gateway + bot event loop)
  |
  +--> Discord API / Gateway
  |
  +--> MongoDB Atlas (initially remains owned here)
```

The Worker must not import `discord.py`, `main`, `core`, `bridge`, or any module that opens a MongoDB client. The bot service must not trust a request merely because it came from Cloudflare.

## Implementation status (2026-12-13)

The status below distinguishes implemented code and CI proofs from operational readiness:

- **Signed BotService transport:** implemented across the persistent Flask service and the Cloudflare Worker client. The internal dispatch route validates the versioned HMAC request, timestamp, body/path binding and nonce; nonce consumption is backed by the bot host's MongoDB store. The endpoint remains opt-in and disabled unless its explicit environment configuration is supplied.
- **Worker operation surface:** the Worker client and server-side allowlist contain a bounded set of read operations and narrowly scoped DTOs. This is not full dashboard or mobile API parity; unsupported operations must continue to fail closed.
- **D1 sessions:** the repository contains an encrypted D1 session-interface spike and CI coverage for persistence, expiry, rotation, revocation and failure handling. The disposable CI/local D1 binding is not evidence of a provisioned Cloudflare D1 database, production migrations, live concurrency behavior or operational backups.
- **Production web sessions:** production-grade Cloudflare session storage has not been provisioned or enabled. Do not treat the spike as the production session backend.
- **Operational validation still required:** provision a non-production D1 database; apply and verify migrations in the deployed Workers runtime; test concurrent OAuth/session operations against that binding; validate the signed Worker-to-BotService contract against a reachable non-production bot host; and complete route/response parity and OAuth provider smoke tests.
- **Cutover status:** no Cloudflare resources, production secrets, DNS, OAuth redirect URIs, hosting settings or production traffic have been changed by these code/CI proofs. Keep the existing Flask + bot host authoritative until the gates above are completed and a separate cutover is explicitly approved.

## Verified implementation progress (2026-11-27)

The following PRs validate isolated building blocks. The internal endpoint remains disabled unless an operator explicitly enables its environment flag; none of these PRs deploys Cloudflare resources or changes production hosting configuration.

- [#196](https://github.com/digravinaloris/Nexus/pull/196): Flask WSGI startup, local D1 prepared statements, concurrent one-time state consumption, session rotation and atomic batch rollback in the actual Python Workers runtime.
- [#197](https://github.com/digravinaloris/Nexus/pull/197): Web Crypto SHA-256 and AES-256-GCM through Python FFI, including tamper, wrong-key and wrong-AAD rejection.
- [#198](https://github.com/digravinaloris/Nexus/pull/198): encrypted D1 fixture persistence across requests, digest-only session lookup keys and fail-closed ciphertext tamper handling.
- [#199](https://github.com/digravinaloris/Nexus/pull/199): versioned v1-to-v2 key rotation, key-version-bound AAD, idle/absolute expiry and immediate revocation.
- [#200](https://github.com/digravinaloris/Nexus/pull/200): standalone `web.app_factory.create_web_app()`, importable without `main.py`, discord.py or PyMongo.
- [#201](https://github.com/digravinaloris/Nexus/pull/201): app-scoped BotService injection while preserving the existing in-process fallback.
- [#203](https://github.com/digravinaloris/Nexus/pull/203): versioned HMAC-SHA256 signing primitives with timestamp, body/path binding and key rotation.
- [#204](https://github.com/digravinaloris/Nexus/pull/204): signed internal dispatch with durable Mongo nonce replay protection.
- [#205](https://github.com/digravinaloris/Nexus/pull/205): explicit all-or-nothing app-factory registration for the internal endpoint.
- [#206](https://github.com/digravinaloris/Nexus/pull/206): partial signed HTTP client for the read-only health snapshot.
- [#207](https://github.com/digravinaloris/Nexus/pull/207): strict environment keyring parsing and disabled-by-default endpoint configuration in `main.py`.
- [#208](https://github.com/digravinaloris/Nexus/pull/208): adds the read-only public status snapshot to the signed client and endpoint.
- [#209](https://github.com/digravinaloris/Nexus/pull/209): synchronizes the migration checkpoint and signed BotService status.
- [#210](https://github.com/digravinaloris/Nexus/pull/210): validates the Workers Fetch FFI transport against a local signed mock.
- [#211](https://github.com/digravinaloris/Nexus/pull/211): adds fail-closed configuration validation for the Worker Fetch client.
- [#212](https://github.com/digravinaloris/Nexus/pull/212): verifies redirect, non-200, malformed JSON and oversized-response rejection in the Worker runtime.

Still not implemented: production OAuth server-side sessions, production HMAC key provisioning/rotation, full BotService method parity, complete route parity on Workers, and Cloudflare resource creation or deployment. The local D1 spike uses disposable fixtures and a local database only.

## Service API principles

- Use a dedicated versioned internal prefix, e.g. `/internal/v1`; do not expose internal routes through the public mobile API.
- JSON request and response bodies only, with strict schema validation and small per-operation size limits.
- HTTPS only. Authenticate each request with HMAC-SHA256 over the method, canonical path, timestamp, unique nonce and SHA-256 body digest.
- Enforce a narrow timestamp tolerance and persist nonce consumption for replay protection. Reject missing, malformed, stale, duplicated or invalid signatures.
- Keep the signing secret in Worker secrets and bot-host environment secrets; never in source, Pages variables exposed to clients, HTML, logs or mobile bundles.
- Use explicit per-operation scopes and guild authorization. Re-check the user's Discord identity and Administrator/manage permissions in the bot service for every privileged action.
- Apply per-route timeouts, bounded retries only for safe reads, idempotency keys for mutations, and structured audit logging with secrets and tokens redacted.
- Never accept raw MongoDB collection names, filters, update operators, Discord tokens or arbitrary Discord API paths from the Worker.
- Return stable error envelopes and avoid leaking stack traces, internal hostnames, tokens or private Discord data.

## Current transport proof (2026-11-27)

- PR #203 adds the versioned HMAC-SHA256 helper in `web.bot_service_signing`. The canonical message binds `NEXUS-BOT-SERVICE-V1`, key ID, POST method, path, timestamp, nonce and SHA-256 digest of the exact body. Headers are `X-Nexus-Key-Id`, `X-Nexus-Timestamp`, `X-Nexus-Nonce` and `X-Nexus-Signature`; timestamp skew is limited to 60 seconds and bodies to 1 MiB.
- PR #204 adds `POST /internal/v1/dispatch`, verifies signatures before parsing, and consumes the nonce before dispatch. `MongoNonceStore` uses a unique compound `(key_id, nonce)` index and a TTL index on `expires_at`.
- PR #205 makes app-factory registration all-or-nothing: a service, keyring and nonce store must all be explicitly supplied.
- PR #207 adds the opt-in `NEXUS_BOT_SERVICE_INTERNAL_ENABLED=true` gate and strict `NEXUS_BOT_SERVICE_HMAC_KEYS` parser. When enabled, `main.py` injects the in-process BotService and a lazy Mongo nonce store; missing or malformed key material fails startup closed. With the flag unset, the endpoint is not registered.
- The endpoint allowlist exposes read-only `health_snapshot`, `public_status_snapshot`, `guild_presence`, `guild_name`, `api_health_snapshot`, `api_guild_list_snapshot`, `api_guild_id_candidates`, `available_guild_ids`, `api_text_channels_snapshot`, `api_roles_snapshot`, `api_guild_stats_snapshot`, `api_faq_snapshot`, and `api_members_snapshot` methods. PR #213 adds the narrowly scoped `is_guild_owner(guild_id, user_id)` query, and PR #214 adds `is_guild_admin(guild_id, user_id)` for owner-or-Administrator checks; both require bounded decimal IDs and reject arbitrary kwargs or argument shapes. PR #246 extends the Worker Fetch client with the same bounded read-only operations; PRs #247-#248 add text-channel snapshots; PR #249 adds role snapshots; PR #250 adds a bounded guild-statistics DTO; PR #251 adds sanitized FAQ data; this change adds a capped member snapshot with strict field, ID, URL, and boolean validation. These changes do not add mutation dispatch.
- PRs #206 and #208 add a partial `SignedHttpBotService` client for the two snapshots. PR #210 adds a Worker-native Fetch/FFI adapter; PRs #211 and #212 validate its unsafe-configuration and HTTP-error rejection paths. PR #213 extends that Worker adapter with the explicit owner-check operation, and PR #214 adds the owner-or-Administrator check. These adapters are still isolated proofs and are not wired into the production Cloudflare web app.

The endpoint remains disabled by default. Enabling it requires the explicit environment flag and a correctly provisioned keyring; no hosting environment or production secret has been changed in these PRs. Add methods only with explicit schemas, permission checks and idempotency rules; never dispatch arbitrary BotService method names.

## Proposed operation groups

| Group | Example operations | Security boundary |
|---|---|---|
| Identity and authorization | Resolve current user; list guilds the user may administer; verify guild access | User identity must originate from a validated OAuth session, not a client-supplied user ID. |
| Guild read model | Guild summary, channels, roles, member summary, presence | Return only fields required by the dashboard; paginate and cap results. |
| Configuration | Read/update guild settings, feature flags, AutoMod and welcome configuration | Validate allow-listed keys and value schemas; enforce guild-level admin permission. |
| Moderation | Ban, kick, mute/unmute, warn/unwarn, lock/unlock, broadcast | Strong authorization, reason bounds, idempotency key, audit record and Discord result mapping. |
| Cases and appeals | List cases, inspect appeal, accept/deny appeal | Preserve existing atomic appeal-claim behavior; never weaken race protection. |
| Verification | Validate challenge and grant configured role | Single-use challenge, expiry, guild/member binding and role hierarchy checks. |
| Dashboard support data | Templates, FAQ, audit exports and statistics | Separate read/write scopes; bounded exports and pagination. Calendar was removed by PR #624 and is outside the current migration scope. |
| Webhook dispatch | Validated GitHub release event notification | Verify GitHub signature at ingress; use idempotent event delivery to bot service. |

The examples are conceptual. Final operation names and payloads must be derived from current handler behavior and existing tests before implementation.

## Server-side OAuth session contract

OAuth session storage is a Worker/web-runtime responsibility; it must not be hidden inside the Discord bot service. The bot service must never receive or persist browser session IDs, Discord OAuth access tokens, refresh tokens, or CSRF tokens as a shortcut for web session management.

### Browser cookie and record shape

- The browser receives only a cryptographically random opaque session ID (at least 256 bits of entropy). Store a SHA-256 digest of that ID as the session record key; never store the raw cookie value.
- The cookie is host-only, Secure, HttpOnly, SameSite=Lax, and Path=/. Do not set a broad parent-domain cookie unless a tested cross-subdomain requirement exists.
- The durable record contains the minimum server-side session state: encrypted Discord access token, token expiry, validated Discord user identity, CSRF secret, creation/last-seen timestamps, and absolute/idle expiry.
- Encrypt bearer credentials at the application layer with authenticated encryption (for example AES-GCM) using a dedicated secret unavailable to browsers and separate from Flask's signing key. Prefer the Workers Web Crypto runtime API through Python Workers' FFI rather than assuming a native Python crypto wheel is compatible. Bind the session ID and record version as authenticated associated data. Never log plaintext tokens or ciphertext payloads.
- OAuth state and PKCE verifier must also be server-side, single-use, short-lived, and bound to the pre-authentication session. Consume them atomically before accepting the callback.
- On successful OAuth callback, issue a new opaque session ID and atomically invalidate the pre-authentication ID. This is the session-rotation boundary; merely calling session.clear() on a client-side cookie is not server-side revocation.
- Logout, Discord 401 responses, account/session invalidation, and expiry must revoke/delete the server-side record. Cookie deletion alone is not sufficient.
- Apply both an idle timeout and an absolute lifetime; enforce expiry on every read, not only through background cleanup. Use no-store cache headers for authenticated pages and session responses.

### Storage decision gates

Do not use process memory or Cloudflare Workers KV as the authoritative session store: session revocation and one-time OAuth state consumption need immediate, well-defined consistency.

| Candidate | Strength | Risk / validation required |
|---|---|---|
| Cloudflare D1 | Durable SQL records, indexed lookup and atomic batches; PRs #196-#199 validate local Python Worker integration, one-time state consumption, rotation, encrypted records, expiry and revocation | Production migrations, key management, backup/restore, cleanup, outage behavior and full OAuth lifecycle still require implementation and operational validation. |
| Durable Objects | Per-session strongly coordinated state and transactional storage | Validate Python Worker integration, object lifecycle, per-session routing, cost and operational complexity. |
| Existing MongoDB through bot service | Reuses the current durable database | Couples web login availability to the bot-service network/API and expands the bot service's trust boundary; not the default choice. |
| Workers KV | Simple global key/value API | Eventual consistency makes it unsuitable as the authority for immediate logout/revocation and atomic one-time state consumption. |

D1 remains the leading candidate. The isolated compatibility spike now demonstrates Flask WSGI + D1 in the actual Python Worker runtime, conditional one-time state consumption, atomic batch rollback, encrypted record persistence, key-version rotation, idle/absolute expiry and revocation. This is stronger than API-availability evidence, but it is still not a production session store: production key provisioning, schema migrations, backup/restore, storage-outage behavior, cookie integration and full OAuth lifecycle tests remain mandatory. Re-evaluate Durable Objects only if production D1 consistency or operational requirements cannot be met. References: https://developers.cloudflare.com/d1/examples/query-d1-from-python-workers/ and https://developers.cloudflare.com/workers/languages/python/ffi/.

### Required session tests

- Serialized browser cookies contain no Discord access token, refresh token, OAuth state, PKCE verifier, or CSRF secret.
- Login rotates the session ID; the old ID cannot read or mutate the new session.
- OAuth state and PKCE verifier are one-time and cannot be replayed concurrently.
- Logout and Discord 401 immediately invalidate the server-side record.
- Idle and absolute expiry are enforced on every request.
- Session ID guessing, malformed IDs, unknown IDs, tampered ciphertext, and wrong encryption-key versions fail closed.
- Storage outage returns a controlled 503 and never falls back to an unsigned/client-side session.
- Concurrent callback, logout, and refresh/revocation operations have deterministic outcomes.
## Authentication and authorization flow

1. Browser authenticates with Discord OAuth through the Worker. OAuth state is random, single-use, short-lived and bound to the browser session.
2. The Worker exchanges the authorization code server-side and stores tokens only in a server-side session store; do not put access or refresh tokens in browser-readable storage.
3. For each dashboard request, the Worker resolves the user and requested guild, then calls the bot service using a signed internal request.
4. The bot service validates the Worker signature, timestamp and nonce; resolves the Discord user and guild membership; checks the required permission; and performs the operation.
5. The bot service returns a minimal typed response. The Worker maps it to the existing HTML/JSON response contract.
6. Session rotation, logout invalidation, CSRF, secure cookies, rate limits and no-store behavior remain mandatory.

Do not assume Cloudflare Worker memory is durable or shared across isolates. Session and replay state must use an explicitly selected durable store with documented consistency and TTL semantics.

## Signed Discord principal binding (2026-12-24)

The Cloudflare Worker Fetch client now includes a nullable principal in every signed dispatch envelope. An authenticated principal has exactly two fields: `type: "discord_user"` and `user_id`, where the ID is a canonical positive Discord snowflake string. The Worker derives it only from the server-side Flask session's authenticated `dash_user.id`; it never accepts a user ID from a route argument or browser input.

The principal is part of the JSON body covered by the existing HMAC-SHA256 signature and body digest. The internal bot host independently validates the exact principal schema. For `is_guild_owner` and `is_guild_admin`, the wire operation accepts only a guild ID; the host supplies the user ID from the signed principal to the bot's own Discord cache permission check. A caller-supplied user ID in the operation arguments is rejected. Missing, malformed, non-canonical, or out-of-range principals fail closed. These identity checks are now explicitly allowlisted on the Worker only through this principal-bound contract.

This establishes authenticated-principal propagation and bot-side owner/administrator verification for those two checks. It does not by itself authorize every dashboard snapshot or mutation; each future operation still requires its own guild-scope and permission review. The internal endpoint remains disabled by default, and this change does not provision secrets, enable MongoDB sessions in production, deploy a Worker, or cut over traffic.

## Bot-side dashboard authorization (2026-12-24)

The signed principal is now used by the internal dispatch endpoint as an authorization input, not merely forwarded as metadata. Before dispatching a dashboard-scoped read, the bot host independently checks the principal against its own Discord cache:

- Administrator required: dashboard configuration, overview, roles, settings, presence, sanction statistics/types, submitted appeals, member warnings, warning lists and sanction cases.
- Owner required: guild audit snapshots, audit exports and guild-scoped lock-state reads.
- Dashboard presence heartbeats must identify the same Discord user as the signed principal; a different user ID is rejected.
- Missing principals, failed permission checks, non-boolean authorization results and bot-service errors fail closed.

The Worker route decorators remain useful defense in depth, but they are no longer the sole authorization boundary for these operations. Public/global operations and public template reads are intentionally not classified as guild-admin operations. The public verification audit flow remains separate because its actor is derived from a one-time verification record rather than a dashboard session.

This policy applies only to the explicitly listed Worker transport operations. It does not enable configuration writes, moderation mutations, appeal decisions or any other operation that is not already allowlisted. Each future operation still needs an explicit scope and permission classification.

## Compatibility and failure behavior

- Bot service unavailable: return a controlled 503 response; never silently report a moderation action as successful.
- Discord permission missing or role hierarchy conflict: return a stable 403/409-style error with a safe user-facing message.
- Timeout after a mutation: use an idempotency key and operation-status lookup before retrying.
- Invalid signature, replay or expired timestamp: reject and emit a security event without logging secrets.
- MongoDB outage: bot service returns a controlled unavailable response; Worker does not attempt a fallback direct database connection.
- Partial dashboard data: preserve explicit unavailable/error states rather than returning misleading empty configuration.

## Contract tests required before migration

- Valid signature; invalid signature; altered body; altered path/method; expired/future timestamp; nonce replay.
- Missing/unknown scope; wrong guild; non-admin; user no longer in guild; bot absent from guild.
- Payload schema violations, extra fields, oversized body and invalid IDs.
- Discord timeout, rate limit, missing permissions, role hierarchy, bot offline and service unavailable.
- Mutation idempotency after client retry and ambiguous timeout.
- Appeal accept/deny races and rollback behavior.
- Response schema and status-code parity with the currently supported dashboard and web routes. The removed mobile API is excluded by PR #624.
- Secret/token redaction in logs and error responses.

## Rollout constraints

- Keep current Flask + bot process as the production source of truth until all contracts and parity tests pass.
- Introduce the internal service behind disabled-by-default configuration; no public traffic should call it until explicitly enabled.
- Do not change OAuth redirect URIs, DNS, production secrets, database ownership or host configuration in these PRs.
- Production cutover, Cloudflare resource creation and DNS changes require separate explicit approval.


## Guild configuration snapshot security gate (PRs #328-#329)

The raw `api_config_snapshot(guild_id)` method remains an in-process integration detail and must not be forwarded to the Worker. PR #328 introduced the dedicated `api_rest_config_snapshot(guild_id)` projection for the historical mobile REST config, feature-list, and guild-stats routes. Those routes are not registered in the current `main` baseline; current route coverage is recorded in [`CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md`](CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md).

### Implemented boundary

- The in-process adapter projects only an explicit top-level allowlist of REST-safe fields.
- The projection excludes MongoDB metadata, per-guild API keys, webhook URLs (including `log_webhook_url`), and unknown future fields.
- The signed internal dispatch endpoint exposes only `api_rest_config_snapshot` for this configuration read, with a single validated guild ID argument.
- `SignedHttpBotService` exposes the same operation and validates the returned guild scope, reviewed top-level keys, JSON-compatible value bounds, nested secret-like key names, and a 64 KiB serialized response limit.
- Regression tests cover secret sentinels, unreviewed fields, nested secret-like keys, invalid guild arguments, and cross-guild responses.

### Remaining configuration gates

- The REST DTO is intentionally not a complete dashboard settings DTO. Dashboard handlers still use the in-process raw configuration snapshot and remain on the existing production adapter.
- Before dashboard routes move to the Worker, inventory every field each dashboard handler reads and define separate minimal DTOs where needed. Do not reuse the mobile REST DTO as a blanket dashboard DTO.
- Add explicit nested schemas for complex configuration fields (such as ticket panels and command templates) before broadening their remote use.
- Do not expose `api_config_snapshot` through the internal endpoint or HTTP client.

The new REST DTO and signed transport are implemented, but this does not establish full dashboard config parity or authorize production cutover. The internal endpoint remains disabled by default; no Cloudflare resources, secrets, DNS, production settings, or deployment were changed.

## Per-guild API-key authentication boundary (2026-11-28)

PR #452 adds a narrowly scoped `api_authenticate_key(provided_key, guild_id=None)` operation to both the Cloudflare Worker Fetch client and the signed internal dispatch allowlist. This is transport support only: no mobile REST route is registered in the current baseline, and the internal endpoint remains disabled by default.

The historical route contract in `web/rest_api.py` checked the optional master API key in the trusted server-side web process before delegating per-guild key verification to the BotService. That source module is absent and no mobile REST routes are registered on baseline `782ef67a117ba14a3f37a57d805833dced5ea11c`; current route coverage is listed in [`CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md`](CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md). PR [#624](https://github.com/digravinaloris/Nexus/pull/624) records the product decision to remove Nexus-side mobile REST support; do not implement this historical route contract as part of the current migration. The historical BotService behavior compared caller-supplied keys with configured guild keys using `secrets.compare_digest` and returned only the matching guild ID.

The reviewed transport contract preserves these boundaries:

- Keep the master API key check in a trusted server-side component; never ship the master key to Pages, browser code, or a Worker response.
- Send only the caller-supplied per-guild key over the signed HTTPS internal channel. Do not include it in logs, error text, audit payloads, metrics, or response DTOs.
- Verify the per-guild key inside the persistent bot host against the guild's stored secret with constant-time comparison. Return only a minimal result (authorized guild ID or no match).
- Preserve optional guild scoping: when a guild ID is supplied, check only that guild; without one, preserve the current bounded candidate-guild behavior and avoid unbounded config/database scans.
- The Worker client rejects non-ASCII, empty, oversized keys and malformed guild IDs before dispatch. The internal endpoint independently validates the argument shape and returned guild ID.
- Before wiring this operation into a production Worker route, review rate-limit ownership, avoid distinguishable errors that reveal whether a guild or key exists, and verify secret redaction, replay protection, bounded lookup behavior, and master-key precedence end to end.

This transport implementation does not authorize production route cutover. The endpoint remains disabled by default, and no Cloudflare resources, secrets, DNS, production settings, or deployment were changed.

## Token-free individual appeal snapshot transport

The signed internal dispatch allowlist and Cloudflare Worker Fetch client expose `api_appeal_snapshot(token)` as a read-only operation. The bot host projects the stored appeal to exactly five fields: `guild_id`, `case_id`, `sanction_type`, `user_id`, and `status`. The submitted token is used only as the lookup argument and is never echoed; Mongo identifiers, appeal text, reasons, and other source-document fields are rejected at the transport boundary. A missing or malformed appeal returns a generic unavailable response at the HTTP boundary.

The Worker client validates the token shape before signing and independently validates the exact response schema. Local Worker smoke coverage exercises a successful response and rejects an invalid token argument. This adds transport capability only: no production route calls this operation, no appeal decision workflow moved to Cloudflare, and no deployment or secret changes were made.

## Opt-in public status route (Worker spike)

The isolated Python Worker now contains a read-only `GET /status` route backed by the existing signed `public_status_snapshot` BotService operation. It renders only the public online state, guild count, latency, and uptime; it does not expose guild identifiers, configuration, sessions, or API keys. The response is a generic `503` when the bot is offline or the signed transport fails, and transport/configuration details are never returned to the visitor.

The route is deliberately unavailable unless `NEXUS_PUBLIC_STATUS_ENABLED=true`. When explicitly enabled, it requires `NEXUS_BOT_SERVICE_URL`, `NEXUS_BOT_SERVICE_KEY_ID`, and `NEXUS_BOT_SERVICE_HMAC_SECRET` (hex-encoded key material supplied as a Worker secret). The BotService origin must use HTTPS. The sole HTTP exception is the isolated local CI smoke test, where `SPIKE_ALLOW_LOCAL_BOT_SERVICE_HTTP=true` permits the loopback test origin; this flag must not be set in a deployed environment.

This is an isolated Worker-spike implementation and CI coverage, not a production cutover. No production Worker, DNS, Pages routing, secrets, or Flask route was changed. The existing Flask `/status` route remains authoritative until a separately reviewed migration and explicit deployment approval.


## Public appeal form read model (implemented transport contract, 2026-11-29)

The existing `api_appeal_snapshot(token)` remains a decision-workflow snapshot with exactly `guild_id`, `case_id`, `sanction_type`, `user_id`, and `status`. It is not reused or widened for the public form. The dashboard submitted-appeal DTO is also unsuitable because it contains private appeal text.

The separate read-only operation `public_appeal_form_snapshot(token)` is implemented across the BotService interface, in-process adapter, signed internal dispatch, signed Python HTTP client, and Cloudflare Worker Fetch client.

- Input: one ASCII visible token, 1–256 characters; the token is lookup-only and is never echoed or included in the response.
- Exact response keys: `guild_id`, `case_id`, `status`, `ban_reason`.
- `guild_id`: decimal Discord snowflake string, 1–20 digits, positive and within unsigned 64-bit range.
- `case_id`: integer from 1 through 2^63-1.
- `status`: one of `pending`, `submitted`, `processing`, `accepted`, or `denied`.
- `ban_reason`: string capped at 1,000 characters; an empty string is allowed and the page may display its existing “No reason provided” fallback.
- Missing records return `None`; malformed stored records (including non-dictionary values) fail closed and the signed internal endpoint maps the failure to a generic 503. Remote clients independently validate the exact response schema and reject malformed or oversized responses.

The DTO may be combined with the existing `guild_name(guild_id)` lookup. It must not include `user_id`, the appeal token, Mongo metadata, submitted appeal text, review/claim state, internal notes, or arbitrary source-document fields. Private source fields are projected away rather than copied to the transport response.

The POST workflow remains explicitly out of scope. Submission stays on the trusted bot host, preserving the current atomic single-submission behavior and bot-side review notification using the complete stored appeal record. Do not send a reconstructed partial DTO to `api_post_appeal_for_review`. Any future remote submit operation needs a separate design for replay/idempotency, rate limits, audit behavior, and failure recovery.

PR #513 now switches the Flask `GET /appeal/<token>` handler to `public_appeal_form_snapshot(token)`, preserving the 404 behavior for unknown tokens and returning a generic 503 for snapshot failures. The handler still calls the trusted in-process BotService adapter: this is a DTO/read-boundary migration, not a cutover to the Cloudflare Worker. POST submission and moderation notification remain on the bot host. A future Worker route cutover must be reviewed separately and preserve these same response and trust boundaries. No Worker deployment, DNS change, production secret change, or production traffic cutover is included.

## Isolated public appeal read endpoint (Worker spike)

The isolated Worker now exposes `GET /api/public/appeal/<token>` behind the separate opt-in flag `NEXUS_PUBLIC_APPEAL_READ_ENABLED=true`. It calls only `public_appeal_form_snapshot(token)` over the signed HTTPS BotService transport and returns the exact four-field public DTO. Unknown and invalid tokens share a generic 404; transport/configuration failures return a generic 503. Responses are marked `Cache-Control: no-store`. The token is used only as a lookup argument and is never echoed.

The endpoint is covered by the local Worker smoke test for the exact DTO, cache policy, unknown-token behavior, and unavailable transport behavior. The flag is enabled only in the disposable local CI Worker configuration. This endpoint is not wired to production Pages/Worker routing; the Flask GET page remains authoritative, and POST submission plus bot-side review notification remain on the trusted bot host. No production secrets, DNS, Worker deployment, or traffic cutover are included.
