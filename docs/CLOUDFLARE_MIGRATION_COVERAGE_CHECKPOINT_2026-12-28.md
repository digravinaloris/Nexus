# Cloudflare migration coverage checkpoint (2026-12-28)

Baseline: `main` at `9a71f53ddc41d37131965c13087880f2e3d1327c` (after PR #1027).

This checkpoint refreshes the high-level migration state from the executable
route/service contracts, template inventory, and asset inventory at this baseline.
It does not claim that the Worker is ready for staging or production. The source
tests remain authoritative and must be updated alongside any future route or
capability change.

## Recent verified work

- PR #1003 records the final roadmap milestone: deploy the new website to
  Cloudflare only after 100% supported-site functionality and staging validation.
- PR #1004 and PR #1005-#1006 establish and test the route-operation inventory.
- PR #1007-#1008 constrain staging assets to the project root and reject symlink
  escapes.
- PR #1009-#1011 harden Wrangler config-shape and HTTPS URL validation.
- PR #1013 validates the staging Discord application ID and Flask signing
  secret length.
- PR #1014-#1015 refresh the staging and route-coverage documentation
  checkpoints. PR #1015 does not change runtime behavior.
- PR #1016 refreshes this migration-coverage checkpoint after PR #1015.
- PR #1017 refreshes the 21-template and asset inventory, clarifies the
  dynamic Jinja/Flask versus static Pages boundary, and records the current
  Worker exposure and staging-validation gates.
- PR #1023 rejects an HTTPS URL authority edge case; PR #1024 corrects the
  read-only staging preflight's default config; PR #1025 refreshes the staging
  preflight checkpoint.
- PR #1026 records the non-atomic kill-switch token-consumption/state-change
  finding and keeps those operations deferred.
- PR #1027 requires the staging Discord callback URI and public base URL to
  share the same HTTPS origin, including normalization of the default port.

PR #1025 was squash-merged before the later PRs #1026–#1027 advanced the code
baseline above. Its pull-request checks and both push-triggered workflows
completed successfully on their exact commits.

## Route-to-BotService coverage

`cloudflare-spike/tests/test_route_service_coverage.py` currently asserts:

| Measure | Value |
|---|---:|
| Unique route-used operations declared by `BotService` | 53 |
| Route-used operations implemented by the Worker Fetch client and allowlist | 45 |
| Deliberately deferred route-used operations | 8 |

The eight deferred operations are:

- `api_log_dashboard_action`
- `notify_owner_bruteforce`
- `notify_owner_killswitch`
- `public_get_killswitch_token`
- `public_increment_killswitch_attempts`
- `public_mark_killswitch_token_used`
- `public_toggle_global_lock`
- `set_guild_locked`

Do not expose these through generic forwarding. Each needs its own review of
trusted identity, bot-host authorization, DTO bounds, rate limits,
replay/idempotency behavior, audit semantics, and failure handling. The
kill-switch operations additionally require explicit atomicity and
fail-closed authority review.

### Kill-switch sequencing finding (2026-12-28)

The current public kill-switch POST flow performs two separate BotService
operations after TOTP validation: it first consumes the one-time token with
`public_mark_killswitch_token_used`, then changes the global lock state with
`public_toggle_global_lock`. These calls are not one atomic operation. If
the state change fails after token consumption, the request returns a service
error but the token is already spent; retrying cannot complete the intended
state change. The existing best-effort audit and owner notification happen
after the state change and must not be used to infer whether it committed.

Therefore, the token-consumption and global-toggle methods must not be exposed
as independently callable Worker capabilities. Before migration, the bot host
needs one narrowly scoped, authenticated operation that validates and consumes
the token and commits the lock-state transition as one authoritative operation,
or an equivalent recoverable/idempotent protocol with a durable operation ID.
Its concurrency behavior, replay handling, audit outcome, and post-commit
notification retry semantics need explicit tests. Failed TOTP attempts must
also retain an atomic bounded counter. Until those contracts exist, keep all
kill-switch operations deferred and the corresponding public route disabled.

The Worker capability allowlist contains 59 explicitly named operations.
That is an allowlist size, not route coverage: it includes operations used by
other Worker entry points and security checks. The allowlist is not a
behavioral-parity percentage.

## Worker route exposure boundary

The route contracts in `cloudflare-spike/src/worker_routes.py` currently
define seven real Flask endpoints:

| Endpoint | Authentication | Default state |
|---|---|---|
| `home` | Public | Enabled |
| `favicon` | Public | Enabled |
| `static_nexus_css` | Public | Enabled |
| `public_status_page` | Public | Disabled; optional explicit flag |
| `github_release_webhook` | GitHub HMAC | Disabled; dedicated explicit flag |
| `verify_page` | Bearer token | Disabled |
| `verify_submit` | Bearer token + Turnstile | Disabled |

The default route gate exposes only the first three static/health endpoints.
Public status and GitHub webhook require their dedicated switches. The
verification routes remain disabled because the route gate itself does not
implement their bearer-token authentication. The local-only test probes are
separate and must never be treated as production routes.

A capability being present in `worker_capabilities.py` does not enable its
Flask route. Likewise, an optional route contract does not mean its secrets,
staging endpoint, or runtime configuration exist.

## Current migration blockers

- The production website and Flask app have not been moved to Cloudflare.
- The isolated Worker entry point still depends on staging-only bindings and
  configuration; no Worker has been deployed.
- The production web path still uses the in-process BotService adapter. The
  Worker Fetch client remains part of the isolated spike.
- Dedicated staging Discord OAuth credentials, BotService endpoint, and
  required secrets have not been configured.
- The latest read-only staging resource snapshot in this document was verified
  on 2026-12-29 (see the latest snapshot section below). Re-query Cloudflare
  before any staging operation; resources may have changed since that observation.
- Production OAuth server-side session integration and its key lifecycle,
  revocation, expiry, outage, and end-to-end acceptance gates remain required.
- The source inventory records 21 HTML templates, the shared stylesheet,
  and the current logo/banner assets; this is not runtime proof that every
  dynamic page renders or every asset path works in the Worker.
- Full supported route, template, asset, localization, responsive-layout, and
  user-journey parity has not been demonstrated in staging.
- The local staging preflight is read-only and does not verify remote secrets,
  create resources, run migrations, or deploy.

The bot's Discord Gateway process remains on Render. No change to Render,
Cloudflare resources, D1 schema, secrets, DNS, production OAuth settings, or
traffic was made for this checkpoint.

## Next review sequence

1. Keep the Worker default-deny and retain the eight deferred operations.
2. Design and test the bot-host atomic kill-switch operation before considering
   any kill-switch capability for Worker transport. Do not expose the current
   token-consume and toggle calls separately.
3. Select a narrow, already-reviewed read-only contract only if it closes a
   real supported-route gap; verify DTO privacy, guild scope, bot-host
   authorization, bounds, and regression coverage before implementation.
4. Re-query the Cloudflare staging resource state before any staging setup.
   Complete the separate OAuth, BotService endpoint, secrets, and preflight
   prerequisites with explicit approval.
5. Prove complete supported-site parity in staging, including templates,
   static assets, localization, responsive layouts, and critical user flows.
6. Only after all acceptance gates pass, prepare the separately approved
   production deployment and cutover described in Phase 7 of
   `docs/cloudflare-full-site-migration.md`.

This document is a source-backed progress checkpoint, not a deployment
authorization or a declaration of 100% completion.


## Verified checkpoint after PRs #1026–#1027 (2026-12-28)

The code baseline for this checkpoint is `9a71f53ddc41d37131965c13087880f2e3d1327c`
(after PR #1027 and immediately before documentation-only PR #1028). PR #1028
was merged at `b9a75b57fda11415bcea226dc197b22f9d19c7f1`; it changed this
checkpoint only and did not change runtime code.
PR #1027 passed the required PR checks and the post-merge Tests, Cloudflare
Worker Spike, and Security and Code Quality workflows all completed
successfully on this exact main commit. PR #1026 documented the kill-switch
atomicity finding; it did not resolve or enable the affected operations.

The PR #1027 preflight now rejects a staging Discord callback URL whose HTTPS
origin differs from `PUBLIC_BASE_URL`. Explicit port 443 and an omitted HTTPS
port are treated as the same origin. This is a local, read-only validation;
it does not inspect remote Cloudflare secrets or prove Discord OAuth works
end to end.

### Cloudflare account snapshot (read-only, 2026-12-28)

- Workers & Pages shows no projects; no Nexus Worker or Pages project is
  deployed.
- The isolated D1 database `nexus-staging` exists with ID
  `c27f2601-fb5d-4ce2-a566-399f5b7d93fe`.
- A read-only query against that database's `sqlite_master` returned only
  Cloudflare's internal `_cf_KV` table; no application tables or views exist.
- Workers KV shows no namespaces.
- The Secrets Store page did not expose a readable inventory in the browser
  session, so this check makes no claim about its contents.
- Workers & Pages usage displayed zero requests and zero observability events
  for the current UTC day at the time checked.

### D1 migration safety clarification

`cloudflare-spike/migrations/0001_create_flask_sessions.sql` is explicitly
labelled local/CI groundwork in its source comments. The staging Wrangler
configuration references the migration directory, but that reference is not
authorization to apply it. **Do not run a remote D1 migration** until a
separate schema and staging-migration plan has been reviewed and explicitly
approved. The existing empty staging database is not evidence that the
session schema is production-ready.

The local preflight remains read-only. No D1 migration, namespace creation,
secret write, OAuth application change, Worker deployment, DNS change,
production traffic change, or Render change was performed for this checkpoint.
The bot remains on Render; Cloudflare remains the future website/dashboard/API
target.

This checkpoint updates observed state only. It does not authorize creating
resources, writing secrets, applying migrations, deploying staging, or
changing production configuration.


## Verified Cloudflare resource snapshot (read-only, 2026-12-29)

The Cloudflare account was re-queried using the connected @Upsy integration
and the Cloudflare dashboard. The following reflects only the observed state
at the time of this check:

- Workers & Pages dashboard: no projects found; the Workers API returned zero
  Worker scripts.
- Workers KV: zero namespaces.
- D1: one database, `nexus-staging` (`c27f2601-fb5d-4ce2-a566-399f5b7d93fe`),
  reporting zero tables. A read-only `sqlite_master` query returned only the
  Cloudflare internal `_cf_KV` table; no application tables or views exist.
- Hyperdrive: zero configurations.
- Secrets Store: usage showed 0 of 100 and the table contained no named secrets.
  This does not establish whether any Worker-specific secrets exist, since no
  Worker script is currently present.
- No R2 bucket inventory claim is made in this checkpoint.

No resource was created or modified. No secret was written, no D1 migration
was applied, no Worker was deployed, and no DNS, OAuth, production traffic,
or Render setting was changed. The D1 query was read-only (zero rows written).

This snapshot is observational and may become stale. Re-query the account
before any future staging setup, and keep production deployment separately
authorized.
