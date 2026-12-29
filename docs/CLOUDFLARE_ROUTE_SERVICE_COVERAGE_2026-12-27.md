# Cloudflare route-to-service coverage checkpoint (refreshed 2026-12-28)

Baseline: `main` at `2c638f742bdf53eed2d2f2c2c7f88302a902adf0`, after PR #1014. PR #1014 changed staging checkpoint documentation only; the executable route inventory remains unchanged.

PR #975 refreshed the route-coverage inventory after the release-webhook
capability was added. PR #976 refreshed the staging preflight checkpoint; PR #977 advanced the
route-coverage baseline without changing the route surface. PR #978 refreshed
the staging preflight checkpoint and likewise did not change route behavior.
PR #979 advanced the earlier route-coverage baseline without changing route behavior. PR #1014 refreshed the staging preflight checkpoint; it did not change route behavior.
The executable drift-guard remains the
source of truth for the counts below.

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
| Operations implemented by both the Worker Fetch client and capability allowlist | 45 |
| Deliberately deferred route operations | 8 |

The test derives the route operation set from
`web/auth.py`, `web/dashboard.py`, `web/public.py`, `web/verify.py`, and
`web/github_webhook.py`. It also verifies that every allowlisted capability
has a client implementation and that the deferred set exactly matches the
current uncovered route operations. Treat this test as the executable source
of truth; update its assertions and this checkpoint together when the route
surface changes.

## Deliberately deferred operations

The following operations remain outside the Worker capability boundary:

- `api_log_dashboard_action`
- `notify_owner_bruteforce`
- `notify_owner_killswitch`
- `public_get_killswitch_token`
- `public_increment_killswitch_attempts`
- `public_mark_killswitch_token_used`
- `public_toggle_global_lock`
- `set_guild_locked`

Do not expose these through generic forwarding. Each needs an operation-specific
review of trusted identity, authorization, bounded DTOs, rate limits,
replay/idempotency behavior, audit semantics, and failure handling. Kill-switch
state and token operations must retain atomic, fail-closed behavior; dashboard
logging and owner notifications must not trust caller-supplied actor or network
metadata.

## GitHub Release webhook: reviewed Worker contract

PR #974 adds a dedicated `github_release_webhook` route contract for
`POST /webhooks/github/releases`. It uses GitHub HMAC authentication metadata,
is not classified as an unauthenticated public route, and remains disabled by
default. The only activation switch is the dedicated
`NEXUS_GITHUB_RELEASE_WEBHOOK_ENABLED=true` setting.

The existing webhook handler continues to verify the GitHub signature,
event and repository, and now projects the incoming release into a strict,
bounded DTO before crossing the service boundary. The delivery identifier,
release fields, and canonical Nexus GitHub release URL are validated at the
webhook, Worker client, and bot-host dispatcher boundaries.

The new `api_handle_github_release` BotService operation is signed, uses
machine identity without a user-session principal, and has an explicit result
allowlist. It is included in the Worker client and capability allowlist; it is
no longer a deferred route operation.

This is still only an isolated compatibility-spike capability. The route must
remain disabled until a dedicated staging webhook secret and BotService
staging endpoint are configured and the staging preflight is satisfied.
Do not infer that the webhook is active or deployed from its presence in the
capability allowlist.

## Recently covered route slices

The Worker client and explicit capability allowlist now include:

- Public appeal form snapshots and bounded public appeal submission. The bot
  host loads the authoritative appeal record and performs the submission
  transition; the Worker does not submit caller-supplied appeal records.
- Template snapshot application, with bot-host admin authorization and
  validation of the portable snapshot before dispatch.
- The GitHub release webhook's separately gated, HMAC-authenticated dispatch
  described above.
- The previously established read-only dashboard, guild, sanction, appeal,
  audit, and verification contracts recorded by the current source tests.

These capabilities are still isolated in `cloudflare-spike/`. Their presence
in the allowlist is not production route parity and does not authorize enabling
Worker routes.

## Deployment and runtime boundary

- The production web application remains on its existing Render-hosted Flask
  process alongside the persistent Discord bot.
- The Cloudflare Worker remains an isolated compatibility spike; no Worker
  has been deployed.
- The EU staging D1 database remains empty; no migration has been applied.
- No staging secrets, dedicated Discord OAuth callback, or BotService staging
  endpoint have been configured.
- Do not change production DNS, OAuth callbacks, traffic, secrets, or Render
  hosting as part of this checkpoint.

A future route migration still requires staging validation of the actual
Flask-compatible application, session lifecycle, complete route/template and
asset parity, remote BotService authorization, observability, rollback, and
an explicit deployment approval. Passing the route coverage tests alone is
not a staging or production readiness signal.


## Latest repository drift check (2026-12-29, after PR #1045)

Verified `main`: `9cfb8f95e6028cc6fdd09b7b631a702ccdf95320`.

A GitHub compare from the previous documented baseline
`2c638f742bdf53eed2d2f2c2c7f88302a902adf0` to this `main` commit covered
31 commits. None of the changed files were in the route modules
(`web/auth.py`, `web/dashboard.py`, `web/public.py`, `web/verify.py`,
or `web/github_webhook.py`), the Worker Fetch client
(`cloudflare-spike/src/bot_service_client.py`), the capability allowlist
(`cloudflare-spike/src/worker_capabilities.py`), or the executable drift
guard (`cloudflare-spike/tests/test_route_service_coverage.py`).

Accordingly, the executable drift-guard remains unchanged and continues to
assert 53 route operations, 45 operations implemented by both the Worker
client and capability allowlist, and the same 8 deliberately deferred
operations listed above. This is a repository diff check, not a new local test
execution or a staging/production readiness result.

PR #1045 refreshed the staging preflight checkpoint only. No Worker deployment,
route enablement, Cloudflare resource change, D1 migration, secret provisioning,
DNS/OAuth change, or production traffic cutover is implied by this update.
