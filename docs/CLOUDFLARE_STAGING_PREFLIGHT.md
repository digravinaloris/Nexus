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

## Observed resource state (last independently verified 2026-12-27)

The isolated Cloudflare staging D1 database `nexus-staging` exists in the EU
jurisdiction. It remains empty: no migration has been applied and no table has
been created. The staging Wrangler config is committed, but no Worker has been
deployed. Staging secrets, a staging Discord OAuth callback, and a dedicated
HTTPS BotService endpoint have not been configured.

The D1 schema hardening and Worker compatibility changes are repository code
only. They have not been applied to Cloudflare D1. No DNS, production OAuth,
website traffic, or Render hosting changes have been made. This resource-state
snapshot has not been re-queried during the 2026-12-28 repository work; verify it
again before any future staging operation.

## Latest verified repository checkpoint (2026-12-28, after PR #1014)

Verified `main`: `2c638f742bdf53eed2d2f2c2c7f88302a902adf0`.

- PR #1003 records the final roadmap milestone: deploy the new website to
  Cloudflare only after 100% supported-site functionality and staging readiness.
- PR #1005-#1006 add and test a route-operation inventory report.
- PR #1007-#1008 constrain staging asset paths to the project root and reject
  symlink escapes.
- PR #1009 validates staging preflight config shapes.
- PR #1010 rejects malformed staging HTTPS URLs.
- PR #1011 validates HTTPS authority ports.
- PR #1013 validates that `DISCORD_CLIENT_ID` is a positive decimal application
  ID and that `FLASK_SECRET_KEY` contains at least 32 characters. Regression
  tests cover invalid IDs and short signing secrets. Its secret-scanner fixture
  was adjusted to avoid a false positive; no real credential was added.
- PR #1014 refreshes this staging checkpoint after #1013 and clarifies that the
  Cloudflare resource-state snapshot still requires a fresh independent check
  before any staging operation.

PR #1014 passed all seven pull-request check-runs and both pull-request
workflows on its exact head SHA before squash merge. Its merge commit is the
verified `main` SHA above. All six post-merge check-runs and both push-triggered
workflows completed successfully on that exact commit.

The operational boundary is unchanged: no Worker has been deployed, the EU
staging D1 has not been modified by this work, and staging secrets, a dedicated
Discord OAuth callback, and a BotService staging endpoint have not been
configured. The resource-state details above retain their 2026-12-27 verification
date. No production DNS, OAuth, traffic, secrets, or Render hosting changes were
made.
