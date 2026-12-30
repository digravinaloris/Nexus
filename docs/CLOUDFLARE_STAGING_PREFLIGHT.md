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
   `NEXUS_SESSION_ENCRYPTION_KEY_V1`, `NEXUS_SESSION_ENCRYPTION_KEY_V2`,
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
python cloudflare-spike/scripts/check_staging_readiness.py \\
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

## Latest verified repository checkpoint (2026-12-28, after PR #1024)

Verified `main`: `d4a665660d76637153d0fb0c97c51d4b08b92013`.

Earlier staging hardening remains in place:
- PR #1003 records the final roadmap milestone: deploy the new website to
  Cloudflare only after 100% supported-site functionality and staging readiness.
- PR #1005-#1006 add and test a route-operation inventory report.
- PR #1007-#1008 constrain staging asset paths to the project root and reject
  symlink escapes.
- PR #1009 validates staging preflight config shapes.
- PR #1010 rejects malformed staging HTTPS URLs.
- PR #1011 validates HTTPS authority ports.
- PR #1013 validates that `DISCORD_CLIENT_ID` is a positive decimal application
  ID and that `FLASK_SECRET_KEY` contains at least 32 characters.
- PR #1014 refreshes the staging checkpoint and preserves the requirement to
  re-verify Cloudflare resource state before any staging operation.

Recent changes:
- PR #1023 rejects HTTPS URLs containing an empty user-info delimiter, closing
  a URL-authority validation edge case.
- PR #1024 changes the read-only preflight's default config to
  `wrangler.staging.jsonc`, avoiding the legacy placeholder when operators
  omit `--config`.

PR #1024 was squash-merged at the verified `main` SHA above. Its pull-request
checks passed on the exact PR head, and all three push-triggered workflows
completed successfully on the merge commit: Tests, Cloudflare Worker Spike,
and Security and Code Quality. Every job in those workflows completed with a
successful conclusion.

The operational boundary is unchanged: no Worker has been deployed, the EU
staging D1 has not been modified by this repository work, and staging secrets,
a dedicated Discord OAuth callback, and a BotService staging endpoint have
not been configured. The resource-state details above retain their 2026-12-27
verification date and must be independently checked before any future staging
operation. No production DNS, OAuth, traffic, secrets, or Render hosting changes
were made.

## Latest verified repository and resource checkpoint (2026-12-29, after PR #1036)

Verified `main`: `75b083aaf7330b6074b0e3c4daa3cd20fe923ec1`.

Recent repository hardening:
- PR #1035 rejects sensitive settings in committed Wrangler `vars`, reports
  setting names only, and rejects non-object `vars` configuration.
- PR #1036 refreshes the Cloudflare resource audit after PR #1035. It is a
  documentation-only change; it does not alter Worker behavior or Cloudflare.
- Both PRs passed their exact-head checks. PR #1036's post-merge Tests and
  Security and Code Quality workflows also completed successfully on the
  exact merge commit above.

A fresh read-only Cloudflare inventory was queried through Upsy on 2026-12-29:
- Workers API returned zero scripts.
- Workers & Pages was opened in the Upsy browser; no deployment or account
  mutation was performed.
- Workers KV returned zero namespaces.
- D1 returned only `nexus-staging` (ID
  `c27f2601-fb5d-4ce2-a566-399f5b7d93fe`), jurisdiction `eu`, with
  `num_tables: 0`.
- Hyperdrive returned zero configurations.
- R2 inventory remains unverified; the prior API request returned HTTP 403
  (error 10042). Do not infer that no R2 buckets exist.

This inventory does not inspect or prove the contents of Worker-scoped secrets,
Discord OAuth configuration, or the staging BotService endpoint. No Worker,
Pages project, KV namespace, D1 table/migration, Hyperdrive configuration,
secret, DNS record, OAuth callback, or deployment was created or changed by
this checkpoint. Production traffic and Render hosting remain untouched.

The local preflight remains a static local check only. Before any staging
operation, independently verify remote prerequisites and obtain explicit
approval for the specific resource/configuration changes. Do not apply the
local/CI D1 migration remotely as part of this checkpoint.

## Latest verified resource checkpoint (2026-12-29, after PR #1037)

Verified `main`: `59bff86d09dcf9bcccbe301bc73a99b3f3203126`.

A further read-only inspection was performed through the connected Upsy
browser:
- Workers & Pages displays "No projects found"; no Worker or Pages project is
  deployed in the account.
- R2 Object Storage displays the "Get started with R2 for free" activation
  page and an "Activate R2" action, rather than a bucket inventory. R2 is
  therefore not activated in the observed account view; this does not establish
  anything about resources in another Cloudflare account.
- No activation or resource creation action was clicked.

The PR #1037 checks passed on its exact head. Its squash merge is
`59bff86d09dcf9bcccbe301bc73a99b3f3203126`; the post-merge Tests and
Security and Code Quality workflows both completed successfully on that exact
merge commit.

No Cloudflare resources, secrets, migrations, DNS, OAuth callbacks, production
traffic, or Render settings were changed. The D1/KV/Hyperdrive inventory
remains as recorded in the preceding checkpoint; re-query it before any future
staging operation. The remote secret-store contents, Discord OAuth settings,
and staging BotService endpoint remain unverified. Remote staging setup and
deployment still require separate explicit approval.

## Latest verified repository and staging checkpoint (2026-12-29, after PR #1042)

Verified `main`: `bcaa5187c212df24fd254f37a1dacd7930baaa48`.

Recent changes since the previous checkpoint:
- PR #1040 replaces four deprecated naive UTC calls while preserving the
  repository's existing naive-UTC MongoDB timestamp representation.
- PR #1041 documents the kill-switch's two-write failure window and the
  required idempotency/atomicity/recovery gate. The Cloudflare kill-switch
  route remains disabled.
- PR #1042 tightens the read-only staging preflight so
  `NEXUS_BOT_SERVICE_URL` must be an HTTPS origin: non-root paths, query
  strings, and fragments are rejected. Generic HTTPS callback URLs may still
  contain their required paths.

All three PR #1042 workflows passed on its exact head
`8a66d02a9ac565d29c36734ad0e307527ffc3453`: Tests, Security and Code Quality,
and Cloudflare Worker Spike. After squash merge, all three corresponding
push-triggered workflows completed successfully on the exact merge commit
`bcaa5187c212df24fd254f37a1dacd7930baaa48`.

A fresh read-only check of the connected Cloudflare Workers & Pages dashboard
through the Upsy browser still displays "No projects found". The latest
available read-only resource inventory for this account reports:
- Workers API: zero scripts.
- Workers & Pages: no projects found.
- Workers KV: zero namespaces.
- D1: only the EU `nexus-staging` database
  (`c27f2601-fb5d-4ce2-a566-399f5b7d93fe`), with zero tables.
- Hyperdrive: zero configurations.
- R2 inventory remains unverified because its API request returned HTTP 403
  (error 10042); do not infer that no R2 buckets exist.

No Worker or Pages project, secret, migration, DNS record, OAuth callback,
production route, or Cloudflare deployment was created or changed during this
checkpoint. Remote Worker-scoped secrets, Discord OAuth configuration, and the
dedicated staging BotService endpoint remain unverified. The local preflight
still does not prove remote readiness. Staging setup requires explicit approval
for the specific changes, and production deployment requires separate approval.
The Nexus bot remains hosted on Render.


## Latest verified repository and resource checkpoint (2026-12-29, after PR #1043)

Verified `main`: `8857ddf2eb853a65cd13d0365bf5c9e309ad46ea`.

PR #1043 refreshes this staging checkpoint after PRs #1040–#1042. Its
documentation-only change records the URL-origin validation and kill-switch
readiness work, plus the latest read-only Cloudflare observations. PR #1043
passed Tests and Security and Code Quality on its exact head
`1afb27e4e95068e57557c802d76b21448b153deb`. After squash merge, both
push-triggered workflows completed successfully on the exact merge commit
`8857ddf2eb853a65cd13d0365bf5c9e309ad46ea`, including Python static checks,
CodeQL, Semgrep, secret scanning, dependency audit, and tests.

A fresh read-only inventory was queried through the connected Upsy Cloudflare
connector on 2026-12-29:
- Workers API: zero scripts.
- Workers KV: zero namespaces.
- D1: only the EU `nexus-staging` database
  (`c27f2601-fb5d-4ce2-a566-399f5b7d93fe`), with zero tables.
- Hyperdrive: zero configurations.
- R2 inventory remains unavailable: the API returned HTTP 403 (error 10042)
  and explicitly requested R2 activation in the Cloudflare dashboard. No
  activation action was taken; do not infer an R2 bucket count.
- The Upsy browser still shows "No projects found" under Workers & Pages.

No Worker or Pages project, KV namespace, D1 table/migration, Hyperdrive
configuration, R2 activation, secret, DNS record, OAuth callback, production
route, or deployment was created or changed during this checkpoint. The
remote Worker-scoped secrets, Discord OAuth configuration, and dedicated
staging BotService endpoint remain unverified. The local preflight remains a
static check and does not establish remote readiness.

Staging resource/configuration changes require explicit approval for the
specific operation. Production deployment requires separate approval. The
Nexus bot remains hosted on Render.


## Latest verified repository checkpoint (2026-12-29, after PR #1044)

Verified `main`: `f8161dbf060ee451904a365c16594275bf8317d5`.

PR #1044 refreshes the migration checkpoint documentation after PR #1043.
It records the PR #1043 merge and its exact-head/post-merge workflow outcomes,
along with the latest read-only Cloudflare observations. PR #1044 changed
only this documentation checkpoint; it did not alter application behavior
or Cloudflare resources.

PR #1044 passed both required workflows on its exact head
`e80680661b7f0bbe0b5d1fb60e0548fdb5490c59`:
- Tests: success.
- Security and Code Quality: success.

After squash merge, both push-triggered workflows completed successfully on
the exact merge commit `f8161dbf060ee451904a365c16594275bf8317d5`:
- Tests: success (run `52566540271`).
- Security and Code Quality: success (run `52566538588`).

The connected @Upsy browser remains on the Cloudflare Workers & Pages account
view, which displays "No projects found". This is a browser observation only;
the detailed Workers/KV/D1/Hyperdrive inventory and the R2 API limitation
remain as recorded in the preceding PR #1043 checkpoint and must be
re-queried before any staging operation.

No Worker or Pages project, KV namespace, D1 table/migration, Hyperdrive
configuration, R2 activation, secret, DNS record, OAuth callback, production
route, or deployment was created or changed by PR #1044. Remote Worker-scoped
secrets, Discord OAuth configuration, and the dedicated staging BotService
endpoint remain unverified. The local preflight remains a static check and
does not establish remote readiness.

Staging resource/configuration changes require explicit approval for the
specific operation. Production deployment requires separate approval. The
Nexus bot remains hosted on Render.


## Latest verified repository and resource checkpoint (2026-12-30, after PR #1046)

Verified `main`: `febe979a2d5a4464752d994ef72fb50a3b3be521`.

PR #1046 refreshed the route-to-service coverage checkpoint only. Its exact
head `3f5ed3c3cbf88a329bd7180f7cdf1922764846c5` passed all seven individual
checks and both required pull-request workflows. After squash merge, the
Tests and Security and Code Quality push workflows both completed
successfully on the exact merge commit above.

A fresh read-only inventory was queried through the connected Cloudflare
connector in @Upsy on 2026-12-30:
- Workers API: zero scripts.
- Workers KV: zero namespaces.
- D1: only the EU `nexus-staging` database
  (`c27f2601-fb5d-4ce2-a566-399f5b7d93fe`), with zero tables.
- Hyperdrive: zero configurations.
- R2 inventory remains unavailable: the API returned HTTP 403 (error 10042)
  and requested R2 activation in the Cloudflare dashboard. No activation was
  performed; do not infer an R2 bucket count.
- The connected @Upsy browser's Workers & Pages page displays
  "No projects found".

This is a read-only account snapshot. No Worker or Pages project, KV
namespace, D1 table/migration, Hyperdrive configuration, R2 activation,
secret, DNS record, OAuth callback, production route, or deployment was
created or changed. Remote Worker-scoped secrets, Discord OAuth configuration,
and the dedicated staging BotService endpoint remain unverified.

The local preflight remains a static check and does not establish remote
readiness. Re-query account resources and verify remote prerequisites before
any staging operation. Staging resource/configuration changes require explicit
approval for the specific operation; production deployment requires separate
approval. The Nexus bot remains hosted on Render.
