# Cloudflare staging preflight

The Cloudflare Worker spike remains isolated and is not deployed. This checklist
prepares a future staging validation; it does not authorize or perform a
deployment.

## Before staging deployment

1. Use the dedicated staging D1 database `nexus-staging` in the EU jurisdiction.
   Do not create or target a production database.
2. Use `cloudflare-spike/wrangler.staging.jsonc` for staging. It targets the
   `nexus-staging` D1 binding, uses `workers_dev`, and defines no production
   routes or custom domains. Do not use the legacy `wrangler.flask.jsonc`
   placeholder configuration for staging.
3. Register a separate Discord OAuth application (or a staging-only redirect
   on a dedicated test application) and use only its staging credentials.
4. Configure the required staging secrets in the Cloudflare staging Worker:
   `FLASK_SECRET_KEY`, `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`,
   `DISCORD_REDIRECT_URI`, `PUBLIC_BASE_URL`,
   `NEXUS_REQUIRE_SERVER_SIDE_SESSIONS`,
   `NEXUS_SESSION_ACTIVE_KEY_VERSION`,
   `NEXUS_SESSION_ENCRYPTION_KEY_V1`,
   `NEXUS_SESSION_ENCRYPTION_KEY_V2`,
   `NEXUS_BOT_SERVICE_URL`, `NEXUS_BOT_SERVICE_KEY_ID`, and
   `NEXUS_BOT_SERVICE_HMAC_SECRET`.
5. Use unique random 32-byte hexadecimal values for both session encryption
   keys and the BotService HMAC secret. Keep all secrets in the Cloudflare
   secret store; never commit them or put them in Wrangler config.
6. Ensure the bot-service endpoint is a dedicated HTTPS staging endpoint,
   with staging credentials and guild/test data only.
7. Keep every secret value unique across trust boundaries. In particular,
   do not reuse either session encryption key as the other key, the Flask
   signing key, the Discord OAuth client secret, or the BotService HMAC secret.
   The preflight compares these values without printing them.

## Read-only local preflight

From the repository root, after preparing the local staging config and
environment variables, run:

```sh
python cloudflare-spike/scripts/check_staging_readiness.py \
  --config cloudflare-spike/wrangler.staging.jsonc
```

The preflight checks the Flask Worker entrypoint, D1 binding and non-placeholder
database ID, migration and asset directories, required setting presence,
key formats, server-side-session enforcement, and HTTPS endpoints. It prints
missing setting names and validation errors only; it never prints values.

The preflight does not contact Cloudflare, verify remote secret-store contents,
create resources, run migrations, change DNS/OAuth production settings, or
deploy. A READY result means only that the local inputs pass static checks.
Remote staging validation remains a separate, manually approved step.

## Production boundary

- Nexus bot hosting remains on Render.
- Do not point production DNS or OAuth callbacks at the Worker during staging.
- Do not use production D1, bot-service credentials, Discord OAuth secrets, or
  live guild data in staging.
- Keep the Worker route gate default-deny. Do not enable dashboard, moderation,
  verification, appeal, or webhook routes as part of staging setup.

## Observed resource state (verified 2026-12-27)

The isolated Cloudflare staging D1 database `nexus-staging` exists in the EU
jurisdiction. It remains empty: no migration has been applied and no table has
been created. The staging Wrangler config is committed, but no Worker has been
deployed. Staging secrets, a staging Discord OAuth callback, and a dedicated
HTTPS BotService endpoint have not been configured.

The D1 schema hardening and Worker compatibility changes are repository code
only. They have not been applied to Cloudflare D1. No DNS, production OAuth,
website traffic, or Render hosting changes have been made.

## Latest verified repository checkpoint (2026-12-27, after PR #963)

Verified `main`: `0af2bf8e4dbfe0d2d38697c6fb6ae1af9bbe77d8`.

- PR #959 disables threaded dashboard webhook delivery in the Worker runtime
  while retaining durable audit logging.
- PR #960 restricts the local OAuth test transport to loopback request hosts,
  with per-request enforcement on both GET and POST.
- PR #961 refreshes the staging preflight instructions to use the isolated
  `wrangler.staging.jsonc` configuration and the existing EU staging D1.
- PR #962 records the staging checkpoint and corrects the documented preflight
  command continuation.
- PR #963 bounds Worker-to-BotService Fetch requests with a 10-second deadline,
  keeps the deadline active through response-body consumption, and cancels a
  streaming reader when the request fails or times out.
- All seven post-merge check runs (Python static checks, secret scanning,
  CodeQL, Semgrep, tests, local Worker, and dependency vulnerability audit)
  completed successfully on the exact `main` commit above.

No Cloudflare deployment, D1 migration, DNS change, production OAuth change,
production traffic change, or Render change was performed.


## Latest verified repository checkpoint (2026-12-27, after PR #975)

Verified `main`: `ee5694301670df4e1f3bb2b735a574f10fba4a9a`.

This checkpoint supersedes the older PR #963 checkpoint above. The intervening
changes relevant to the Cloudflare migration are:

- PRs #965-#970 add and harden bot-host-owned appeal claim, release, resolution,
  acceptance, and notification flows. Privileged transitions remain bound to
  host-resolved appeal cases rather than caller-supplied records.
- PR #971 adds bot-host admin authorization for template snapshot imports.
- PRs #972-#973 refresh the route-coverage checkpoint and clarify the Worker
  GitHub webhook gate.
- PR #974 adds the dedicated HMAC-authenticated GitHub release webhook route
  contract and signed machine-identity BotService dispatch. Its Worker route
  remains disabled by default and requires its own explicit staging gate.
- PR #975 refreshes the route-to-service inventory to 53 unique operations,
  45 Worker-covered operations, and 8 deliberately deferred operations.

All seven pull-request checks passed on PR #975's exact head commit. After the
squash merge, all six commit check-runs and both push-triggered workflows
(`Tests` and `Security and Code Quality`) completed successfully on the exact
main commit listed above.

The operational boundary is unchanged: no Worker has been deployed, the EU
staging D1 remains empty, and staging secrets, a dedicated Discord OAuth
callback, and a BotService staging endpoint remain unconfigured. No production
DNS, OAuth, traffic, secrets, or Render hosting changes were made.
