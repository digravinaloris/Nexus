# Cloudflare migration coverage checkpoint (2026-12-28)

Baseline: `main` at `dc55de5b365ddb60eefe26f3e8a4650e474eb881` (after PR #1017).

This checkpoint refreshes the high-level migration state from the executable
route/service contracts, template inventory, and asset inventory at this baseline. It does not claim that the Worker is
ready for staging or production. The source tests remain authoritative and
must be updated alongside any future route or capability change.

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

PR #1017 was squash-merged. Its exact merge commit is the current `main`
baseline above. All six post-merge check-runs and both push-triggered workflows
completed successfully on that commit.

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
- The staging resource-state snapshot was last independently verified on
  2026-12-27. Re-query Cloudflare before any staging operation; the D1 database
  must not be assumed unchanged from that older snapshot.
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
2. Select a narrow, already-reviewed read-only contract only if it closes a
   real supported-route gap; verify DTO privacy, guild scope, bot-host
   authorization, bounds, and regression coverage before implementation.
3. Re-query the Cloudflare staging resource state before any staging setup.
   Complete the separate OAuth, BotService endpoint, secrets, and preflight
   prerequisites with explicit approval.
4. Prove complete supported-site parity in staging, including templates,
   static assets, localization, responsive layouts, and critical user flows.
5. Only after all acceptance gates pass, prepare the separately approved
   production deployment and cutover described in Phase 7 of
   `docs/cloudflare-full-site-migration.md`.

This document is a source-backed progress checkpoint, not a deployment
authorization or a declaration of 100% completion.
