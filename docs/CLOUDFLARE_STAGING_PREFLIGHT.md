# Cloudflare staging preflight

The Cloudflare Worker spike remains local-only. This checklist is preparation
for a future, isolated staging environment; it does not authorize or perform a
deployment.

## Before staging exists

1. Create a dedicated Cloudflare staging Worker and a separate D1 database.
2. Copy the real staging D1 database ID into
   `cloudflare-spike/wrangler.flask.jsonc`. Never reuse a production database.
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
python cloudflare-spike/scripts/check_staging_readiness.py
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


## Observed resource state (2026-12-26)

The isolated Cloudflare staging D1 database has been created as `nexus-staging`
in the EU jurisdiction. It is intentionally still empty: no migration has been
applied and no table has been created. The staging Worker has not been deployed,
and its secrets, Discord OAuth staging callback, and dedicated HTTPS BotService
endpoint have not been configured.

The D1 schema hardening in PR #947 is merged into `main`; it changes the local
migration file and its tests only. It has not been applied to the Cloudflare D1
database. Before continuing, use a separately reviewed staging Wrangler config
that targets only `nexus-staging`, then obtain explicit approval for each
state-changing staging action. Production DNS, OAuth callbacks, website traffic,
and Render hosting remain out of scope.


## Latest verified repository checkpoint (2026-12-26, after PR #949)

Verified `main`: `14c63ccc18b9a27a84ed3eead0980a61f5b6fece`.

PR #949 tightened the local D1 session migration so a non-null `rotated_to` requires `revoked_at IS NOT NULL`; regression tests cover both rejected and accepted row states. Its eight PR checks and all three post-merge workflows passed.

This change has **not** been applied to Cloudflare D1. The EU `nexus-staging` database remains empty, and no Worker is deployed. Staging secrets, a staging Discord OAuth callback, and a dedicated HTTPS BotService endpoint remain unconfigured. Production DNS, OAuth, website traffic, and Render remain unchanged.
