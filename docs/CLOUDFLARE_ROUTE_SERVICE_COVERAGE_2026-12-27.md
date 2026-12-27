# Cloudflare route-to-service coverage checkpoint (2026-12-27)

Baseline: `main` at `d0830d8a64f131e8b1165d8ab8d18ab1e4040625`, after PR #971.

This checkpoint supersedes the older method counts and gap lists in
[`CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md`](CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md).
That file remains historical context; its 62-operation and 39-gap figures are
not current.

## Current drift-guard result

The executable inventory in
`cloudflare-spike/tests/test_route_service_coverage.py` currently asserts:

| Measure | Current value |
|---|---:|
| Unique operations referenced by registered route modules and declared in `BotService` | 53 |
| Operations implemented by both the Worker Fetch client and capability allowlist | 44 |
| Deliberately deferred route operations | 9 |

The test derives the route operation set from
`web/auth.py`, `web/dashboard.py`, `web/public.py`, `web/verify.py`, and
`web/github_webhook.py`. It also verifies that every allowlisted capability
has a client implementation and that the deferred set exactly matches the
current uncovered route operations. Treat this test as the executable source
of truth; update its assertions and this checkpoint together when the route
surface changes.

## Deliberately deferred operations

The following operations remain outside the Worker capability boundary:

- `api_handle_github_release`
- `api_log_dashboard_action`
- `notify_owner_bruteforce`
- `notify_owner_killswitch`
- `public_get_killswitch_token`
- `public_increment_killswitch_attempts`
- `public_mark_killswitch_token_used`
- `public_set_global_lock`
- `set_guild_locked`

Do not expose these through generic forwarding. Each needs an operation-specific
review of trusted identity or webhook provenance, authorization, bounded DTOs,
rate limits, replay/idempotency behavior, audit semantics, and failure handling.
In particular, kill-switch state and token operations must retain atomic,
fail-closed behavior; GitHub release delivery must retain signature validation
and delivery deduplication; dashboard logging and owner notifications must not
trust caller-supplied actor or network metadata.

## GitHub Release webhook: additional Worker gate

The native Flask route at `/webhooks/github/releases` already verifies the
GitHub `X-Hub-Signature-256` HMAC, checks the release event and repository,
bounds the incoming body, and delegates delivery deduplication to the bot
service. That does **not** make the endpoint available in the Worker runtime.

The current `cloudflare-spike/src/worker_routes.py` contract table has no
`github_release_webhook` entry. Its default-deny gate therefore rejects this
route before the handler runs. The Worker client also has no
`api_handle_github_release` method or matching capability, and the signed
internal BotService dispatcher has no dedicated validation branch for it.
Consequently, adding only a client method or allowlist string would not migrate
the webhook safely or make it callable.

Before this operation can leave the deferred set, a dedicated change must:

- Add an explicit webhook-authenticated route contract for POST only, without
  classifying it as a public unauthenticated route.
- Preserve the existing GitHub HMAC, repository, event, release URL and body
  checks in the Worker-compatible handler.
- Validate the GitHub delivery identifier with a strict format and enforce a
  bounded release DTO at both Worker and bot-host dispatch boundaries.
- Add a dedicated signed BotService operation with no user-session principal,
  no generic method forwarding, and tests for invalid payloads, replayed
  internal requests, duplicate GitHub deliveries, and handler failures.
- Keep the route disabled until those tests pass and staging prerequisites are
  satisfied.

This is a route-gate blocker, not evidence that the webhook has been migrated.
The operation remains deliberately deferred.

## Recently covered route slices

The Worker client and explicit capability allowlist now include:

- Public appeal form snapshots and bounded public appeal submission. The bot
  host loads the authoritative appeal record and performs the submission
  transition; the Worker does not submit caller-supplied appeal records.
- Template snapshot application, with bot-host admin authorization and
  validation of the portable snapshot before dispatch.
- The previously established read-only dashboard, guild, sanction, appeal,
  audit, and verification contracts recorded by the current source tests.

These capabilities are still isolated in `cloudflare-spike/`. Their presence
in the allowlist is not production route parity and does not authorize enabling
Worker routes.

## Deployment and runtime boundary

- The production web application remains on its existing Render-hosted Flask
  process alongside the persistent Discord bot.
- The Cloudflare Worker remains an isolated compatibility spike.
- The EU staging D1 database remains empty; no migration has been applied.
- No Worker has been deployed, no staging secrets or Discord OAuth callback
  have been configured, and no BotService staging endpoint is available.
- Do not change production DNS, OAuth callbacks, traffic, secrets, or Render
  hosting as part of this checkpoint.

A future route migration still requires staging validation of the actual
Flask-compatible application, session lifecycle, complete route/template and
asset parity, remote BotService authorization, observability, rollback, and
an explicit deployment approval. Passing the route coverage tests alone is
not a staging or production readiness signal.
