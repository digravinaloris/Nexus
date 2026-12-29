# Cloudflare resource audit — 2026-12-29

## Scope and method

This is a read-only account and repository checkpoint. Cloudflare account resources were queried through the connected Upsy integration, and the Workers & Pages dashboard was inspected in the Upsy browser. No resources, settings, secrets, DNS records, OAuth callbacks, or deployments were changed.

Repository: `digravinaloris/Nexus`  
Verified `main`: `27b440eeafb8edeebba2c5cc2bab1cdb20171b68` (after PR #1033).

## Observed Cloudflare state

| Resource | Observed state |
| --- | --- |
| Workers | 0 scripts returned |
| Workers & Pages projects | Dashboard says “No projects found” |
| KV namespaces | 0 returned |
| D1 databases | One database: `nexus-staging`, EU jurisdiction |
| D1 tables | API reports `num_tables: 0` |
| Hyperdrive configurations | 0 returned |
| R2 buckets | Listing could not be completed: Cloudflare API returned HTTP 403, error 10042, “Please enable R2 through the Cloudflare Dashboard.” |

The existing D1 database is `nexus-staging` (ID `c27f2601-fb5d-4ce2-a566-399f5b7d93fe`). Its reported table count remains zero. This audit did not query or mutate its schema.

The Workers & Pages dashboard showed 0 requests and 0 observability events for the displayed UTC day. These are account usage counters, not a deployment health signal.

The R2 error is recorded as an inability to list buckets. It must not be interpreted as proof that no buckets exist.

## Readiness conclusion

- No Cloudflare Worker or Pages project is currently visible in the account.
- The dedicated EU staging D1 database exists but reports zero tables.
- No KV namespace or Hyperdrive configuration was returned.
- R2 inventory remains unknown because the API requires R2 to be enabled through the dashboard.
- The staging Worker, staging secrets, dedicated Discord OAuth callback, and HTTPS staging BotService endpoint are not demonstrated by this inventory.
- The repository's local/CI D1 migration remains un-applied. Do not apply it remotely as part of this audit.
- Keep the Worker route gate default-deny. Do not enable OAuth, dashboard, moderation, verification, appeals, or webhook routes until their end-to-end contracts and security checks are complete.
- Nexus bot hosting remains on Render. This audit does not authorize creating Cloudflare resources, configuring secrets, deploying a Worker, changing DNS/OAuth, or moving production traffic.

## Repository validation checkpoint

PR #1033, `fix(cloudflare): constrain staging migration paths`, is merged. Its post-merge workflows on the exact merge commit `27b440eeafb8edeebba2c5cc2bab1cdb20171b68` completed successfully:

- Tests
- Security and Code Quality
- Cloudflare Worker Spike

The migration preflight now rejects empty migration directories and migration paths that escape the staging project/migrations directory through symlinks.

## Next safe steps

1. Continue code-only parity and security work on isolated branches, with pull requests and green checks before merge.
2. Re-query the Cloudflare inventory before any staging operation.
3. Resolve R2 inventory separately through the Cloudflare dashboard if R2 becomes a required component.
4. Obtain explicit approval before creating any staging resource or performing a remote D1 migration.
5. Keep production DNS, production OAuth, live guild data, and the Render bot service untouched until a separately approved cutover plan passes staging validation.


## Repository checkpoint after PR #1035 (2026-12-29)

Verified `main`: `98af65cf883f43aabc29d7baf1ed4da0b2bdbb5d`.

PR #1035, `security(cloudflare): reject plaintext secrets in Wrangler vars`,
is merged. The read-only staging preflight now rejects sensitive values placed
in committed Wrangler `vars`, reports setting names only, and fails closed
when `vars` is not an object. Regression tests cover the sensitive setting
names and verify that supplied values are never echoed.

The PR checks and all three post-merge workflows (Tests, Cloudflare Worker
Spike, and Security and Code Quality) completed successfully on the exact
merge commit above.

This repository update does not change the observed Cloudflare resource state
recorded earlier in this audit. No Worker or Pages project was created, the
existing EU `nexus-staging` D1 remains the only reported database with zero
application tables, and no KV namespace or Hyperdrive configuration was
returned. R2 remains unverified. No secret, migration, resource, DNS, OAuth
callback, deployment, production traffic, or Render setting was changed.
