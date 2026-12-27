# Cloudflare route-to-service inventory (2026-12-22)

Baseline: `main` at `cf023900b75f272f6fcbfc3ca60b4c8291b47a66`.

This refresh supersedes the method counts in the 2026-11-28 inventory. It records current route registrations and direct BotService calls; it is a static name-level inventory, not proof of authorization, DTO, error, or behavior parity.

## Registered web surface

At this baseline, `web/app_factory.py` registers route modules from:

- `web/auth.py`
- `web/account.py`
- `web/public.py`
- `web/dashboard.py`
- `web/verify.py`
- `web/github_webhook.py`

The app factory conditionally registers the separate internal BotService dispatch endpoint only when all of its explicit service, keyring, and nonce-store inputs are provided. That endpoint is not part of the user-facing route inventory below.

The repository tree does not contain `web/rest_api.py`, and the app factory does not register a separate mobile REST API module. PR [#624](https://github.com/digravinaloris/Nexus/pull/624) deliberately removed the Nexus-side mobile REST integration, API-key management, related documentation, and tests; do not treat mobile REST parity as a current migration requirement.

The optional Google account feature was removed on 2026-12-26. Nexus authentication is Discord-only; no Google link, unlink, or sign-in routes are registered.

## Current route-to-service counts

The counts below are unique BotService method names called in each registered route module. A method used by multiple modules appears in each module count but only once in the union.

| Registered route module | Methods used |
|---|---:|
| `web/auth.py` | 5 |
| `web/account.py` | 13 |
| `web/dashboard.py` | 30 |
| `web/public.py` | 15 |
| `web/verify.py` | 6 |
| `web/github_webhook.py` | 1 |
| **Unique route-used operations** | **62** |

The 62 unique operations are:

- `web/auth.py`: `account_unlink_google_for_discord_user`, `api_audit_snapshot`, `api_record_audit`, `available_guild_ids`, `guild_presence`
- `web/account.py`: `account_complete_pending_google_link`, `account_consume_pending_google_login`, `account_create_pending_google_link`, `account_create_pending_google_login`, `account_google_link_status`, `account_pending_google_code_verifier`, `account_pending_google_discord_user_id`, `account_pending_google_login_code_verifier`, `account_pending_google_login_nonce_digest`, `account_pending_google_nonce_digest`, `account_refresh_discord_credentials`, `account_resolve_google_identity`, `api_record_audit`
- `web/dashboard.py`: `api_accept_appeal`, `api_audit_snapshot`, `api_claim_appeal_by_case`, `api_health_snapshot`, `api_log_dashboard_action`, `api_notify_appeal_result`, `api_record_audit`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `api_sanction_cases_snapshot`, `api_update_config`, `available_guild_ids`, `dashboard_add_command_role`, `dashboard_apply_template_snapshot`, `dashboard_audit_export_records`, `dashboard_config_snapshot`, `dashboard_overview_snapshot`, `dashboard_presence_ping`, `dashboard_presence_viewers`, `dashboard_public_templates_snapshot`, `dashboard_remove_command_role`, `dashboard_roles_snapshot`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `dashboard_settings_snapshot`, `dashboard_submitted_appeals_snapshot`, `dashboard_template_snapshot`, `guild_name`, `is_guild_owner`, `set_guild_locked`
- `web/public.py`: `api_get_appeal`, `api_post_appeal_for_review`, `api_record_audit`, `guild_name`, `health_snapshot`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `public_appeal_form_snapshot`, `public_get_killswitch_token`, `public_global_lock_state`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_set_global_lock`, `public_status_snapshot`, `public_submit_ban_appeal`
- `web/verify.py`: `api_grant_verified`, `api_record_audit`, `guild_name`, `verify_get_valid_challenge`, `verify_mark_used`, `verify_record_failed_attempt`
- `web/github_webhook.py`: `api_handle_github_release`

The declared `BotService` interface and `InProcessBotService` each implement all 94 interface operations, including the 62 used by these route modules.

## Remote adapter coverage by method name

| Adapter | Interface operations implemented | Current route-used operations implemented |
|---|---:|---:|
| `SignedHttpBotService` (`web/http_bot_service.py`) | 38 / 94 | 25 / 62 |
| `CloudflareFetchBotService` (`cloudflare-spike/src/bot_service_client.py`) | 37 / 94 | 23 / 62 |
| Worker capability allowlist | 37 entries, matching the Fetch client | 23 / 62 |

The Fetch client and its capability allowlist have matching operation names at this baseline. The production app still uses the in-process adapter; the Cloudflare Fetch client remains isolated in `cloudflare-spike/`.

### Route-used operations absent from Worker Fetch

These 39 names are route-used but are not both implemented in the Fetch client and present in the Worker capability allowlist:

`account_complete_pending_google_link`, `account_consume_pending_google_login`, `account_create_pending_google_link`, `account_create_pending_google_login`, `account_google_link_status`, `account_pending_google_code_verifier`, `account_pending_google_discord_user_id`, `account_pending_google_login_code_verifier`, `account_pending_google_login_nonce_digest`, `account_pending_google_nonce_digest`, `account_refresh_discord_credentials`, `account_resolve_google_identity`, `account_unlink_google_for_discord_user`, `api_accept_appeal`, `api_claim_appeal_by_case`, `api_get_appeal`, `api_grant_verified`, `api_handle_github_release`, `api_log_dashboard_action`, `api_notify_appeal_result`, `api_post_appeal_for_review`, `api_record_audit`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `api_update_config`, `dashboard_add_command_role`, `dashboard_apply_template_snapshot`, `dashboard_remove_command_role`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_set_global_lock`, `public_submit_ban_appeal`, `set_guild_locked`, `verify_get_valid_challenge`, `verify_mark_used`, `verify_record_failed_attempt`.

These include state-changing, identity-sensitive, and security-sensitive flows. Do not add them as generic method forwards. Each operation requires its own review of caller identity, bot-side authorization, input/output DTOs, audit behavior, replay/idempotency semantics, limits, and failure handling.

### Route-used operations absent from Signed HTTP

The 37 route-used names absent from `SignedHttpBotService` are:

`account_complete_pending_google_link`, `account_consume_pending_google_login`, `account_create_pending_google_link`, `account_create_pending_google_login`, `account_google_link_status`, `account_pending_google_code_verifier`, `account_pending_google_discord_user_id`, `account_pending_google_login_code_verifier`, `account_pending_google_login_nonce_digest`, `account_pending_google_nonce_digest`, `account_refresh_discord_credentials`, `account_resolve_google_identity`, `account_unlink_google_for_discord_user`, `api_accept_appeal`, `api_get_appeal`, `api_grant_verified`, `api_handle_github_release`, `api_log_dashboard_action`, `api_notify_appeal_result`, `api_post_appeal_for_review`, `api_record_audit`, `api_update_config`, `dashboard_add_command_role`, `dashboard_apply_template_snapshot`, `dashboard_remove_command_role`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `public_get_killswitch_token`, `public_global_lock_state`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_set_global_lock`, `public_submit_ban_appeal`, `set_guild_locked`, `verify_get_valid_challenge`, `verify_mark_used`, `verify_record_failed_attempt`.

## Suggested next contract slice: public appeal submission

The current public appeal POST route in `web/public.py` reads the full record through `api_get_appeal(token)`, atomically submits user text through `public_submit_ban_appeal(...)`, then passes the full record and text to `api_post_appeal_for_review(...)`. The Worker Fetch client correctly exposes none of these methods.

Do not transport `api_get_appeal` or accept a caller-supplied appeal record for review delivery. A future narrow operation should accept only a validated bearer token and bounded appeal text, then on the bot host load the authoritative record, verify its pending state, atomically transition it to submitted, and perform the existing best-effort review-channel notification from that authoritative record. The transition winner should be the only request that triggers notification, so retries cannot post duplicates. Preserve the current page's generic unknown-token response and best-effort notification behavior.

The remote result should be an exact minimal DTO containing only the public case ID and submission outcome; do not return the appeal token, user ID, guild ID, ban reason, submitted text, raw database fields, or notification error details. Before routing this through Worker Fetch, define token validation, body/response limits, rate-limit ownership, race/retry semantics, signed-request authorization, and contract/regression coverage across the in-process adapter, signed endpoint/client, and Worker capability allowlist.

## Limits and next step

- Counts describe direct method-name references in the six registered route modules at the stated commit. They do not prove that the DTOs, authorization decisions, or side effects are equivalent across adapters.
- Route calls that are currently authenticated by Flask must not become Worker calls until user identity is bound to the signed request and the bot service independently rechecks guild access.
- Read-only snapshots still require bounded, explicit DTOs. Mutations and public security flows need operation-specific semantics and regression coverage before they cross the transport boundary.
- Keep the Worker isolated. No production Worker wiring, Cloudflare resources, secrets, DNS, deployment, or traffic cutover is included in this inventory.

## Evidence

- `web/app_factory.py`: registered route modules and conditional internal endpoint registration.
- `web/bot_service.py`: declared service interface.
- `web/account.py`: optional Google link/login operations.
- `web/in_process_bot_service.py`: current in-process adapter.
- `web/http_bot_service.py`: signed HTTP adapter.
- `cloudflare-spike/src/bot_service_client.py` and `cloudflare-spike/src/worker_capabilities.py`: isolated Fetch adapter and explicit allowlist.

## Follow-up verification (2026-12-23 — main `90e7514e402a7179f30764c5a58d4448ad26008e`)

The route-to-service scan was rerun against the current `main` after PRs #744 and #745. This follow-up supersedes the earlier counts and route-used method list above; the historical baseline is retained for traceability.

- Registered route-module method counts: `web/auth.py` 5, `web/account.py` 13, `web/dashboard.py` 30, `web/public.py` 13, `web/verify.py` 6, and `web/github_webhook.py` 1.
- The current union contains **60 unique route-used BotService operations**.
- `BotService` declares 95 operations. The in-process adapter remains the production adapter and implements the current interface.
- `SignedHttpBotService` implements 40 interface operations, including 27 of the 60 route-used operations.
- `CloudflareFetchBotService` implements 39 interface operations, including 25 of the 60 route-used operations.
- The Worker capability allowlist contains 39 entries and matches the Fetch client's supported operation names; 25 of the 60 route-used operations are both implemented by Fetch and allowlisted.
- The public appeal POST route now calls only the bounded `public_submit_appeal` operation after rendering from `public_appeal_form_snapshot`. It no longer calls `api_get_appeal`, `public_submit_ban_appeal`, or `api_post_appeal_for_review` from the route. The authoritative record lookup, atomic pending-to-submitted transition, and best-effort review notification remain on the bot host.

### Remaining Worker route-used operations

The following 35 route-used operations remain outside the Worker capability allowlist:

`account_complete_pending_google_link`, `account_consume_pending_google_login`, `account_create_pending_google_link`, `account_create_pending_google_login`, `account_google_link_status`, `account_pending_google_code_verifier`, `account_pending_google_discord_user_id`, `account_pending_google_login_code_verifier`, `account_pending_google_login_nonce_digest`, `account_pending_google_nonce_digest`, `account_refresh_discord_credentials`, `account_resolve_google_identity`, `account_unlink_google_for_discord_user`, `api_accept_appeal`, `api_claim_appeal_by_case`, `api_grant_verified`, `api_handle_github_release`, `api_log_dashboard_action`, `api_notify_appeal_result`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `api_update_config`, `dashboard_add_command_role`, `dashboard_apply_template_snapshot`, `dashboard_remove_command_role`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_set_global_lock`, `set_guild_locked`, `verify_get_valid_challenge`, `verify_mark_used`, `verify_record_failed_attempt`.

PR #761 adds the narrowly scoped `api_record_audit` write to both signed transports and the Worker allowlist. It accepts only a global or snowflake guild scope, an optional snowflake actor ID, bounded actor/action/details strings, and a null result; it remains protected by the signed request and replay nonce. The updated route-used coverage is 25/60. This is name-level coverage only. It does not establish behavioral parity, session binding, guild authorization, or production readiness. Keep the Worker isolated and default-deny; do not expose the remaining operations as generic forwards. Each future slice still needs its own authorization, DTO, replay/idempotency, rate-limit, error, and regression review.

## Security transport follow-up (2026-12-24 — after PR #769)

The earlier 60-operation union and 25/60 Worker overlap in this document are historical and came from a broader inventory pass. PR #771 reran and pinned the maintained AST scanner in `cloudflare-spike/tests/test_route_operation_contract.py`; at that checkpoint it followed direct BotService calls, local aliases, and same-module helper calls. PR #773 subsequently extended it to repository-local imported helpers and imported route decorators, including nested wrappers. The pre-expansion 50/27/23 totals below are historical and must not be used as current coverage.

The Worker capability allowlist now contains **42 operations**. The increase reflects narrowly scoped security contracts, not broad method forwarding:

- `dashboard_record_audit`: guild-scoped dashboard audit writes; the bot host derives the actor from the signed session principal and enforces guild-admin authorization.
- `api_record_audit`: generic Worker writes are global-only; non-null actors must match the signed principal. Anonymous global system events remain allowed.
- `verify_challenge_form_snapshot`: returns only the guild ID and remaining attempts needed to render the public form.
- `verify_record_failed_attempt`: accepts only the challenge token and increments attempts atomically, capped at the configured maximum.
- `verify_complete`: accepts only the challenge token. The bot host atomically consumes the live challenge, derives guild/member IDs from the stored record, grants verification roles, and writes the audit event.

The `web/verify.py` route now uses the minimal form snapshot and token-only completion. It no longer reads the full challenge document in the Worker or sends caller-supplied guild/member IDs to role-grant or audit operations. The former route sequence using `verify_get_valid_challenge`, `verify_mark_used`, and `api_grant_verified` is not used by this route.

At the PR #771 checkpoint, the scanner detected **50** route-used BotService operations: **27** intersected the Worker Fetch client and allowlist, and **23** remained outside. Those values describe the pre-expansion scanner only. PR #773 now traces repository-local imported helpers and route-decorator wrappers; exact post-expansion totals have not yet been pinned. Keep the Worker default-deny and isolated. A full inventory must still account for dynamic dispatch and compare DTO behavior, authorization, persistence, replay handling, and side effects.

PRs #763–#769 add principal binding, bot-side dashboard authorization, trusted audit attribution, global audit restrictions, and token-bound Turnstile completion. PR #771 added CI assertions for the pre-expansion AST counts and token-bound verification routes. PR #773 extends the scanner across imported helpers and decorator wrappers, with regression coverage for both. PR #769 was squash-merged as `e2eb1b617039859e8d43a7b8116023b61e76e09f`; PR #771 as `5ad3b5f6f687b9a172bd75f005527d14d1bbf9c4`; PR #773 as `f5fc3aa1918ab274de7ca57cc1accc25056bc7f6`.

No deployment, Cloudflare resource creation, secret provisioning, DNS change, or production cutover was performed.


## Security transport follow-up (2026-12-24 — after PRs #775, #782–#784, and #788)

The previous section records the security transport state after PR #769 and is retained as historical evidence. The current `main` has since added more operation-specific Worker contracts and bot-host authorization checks.

- The Worker capability allowlist now contains **53 explicitly named operations**. This is an allowlist size, not a route-coverage or behavioral-parity percentage. The maintained AST scanner intentionally uses lower-bound assertions for route-use and Worker overlap; do not infer an exact coverage ratio from the allowlist count.
- PR #788 adds `account_google_link_status` as a read-only, signed-session-bound operation. The earlier **35-operation remaining list** above is a historical pre-expansion snapshot and still names some operations that have since been added or replaced; it must not be used as the current Worker gap list. Use the latest authorization and capability notes in this section, plus the maintained AST contract tests, for current review.
- `dashboard_update_numeric_settings` accepts only the documented bounded numeric AutoMod/protection/quarantine settings and `warn_escalation_enabled`; it requires a signed guild-admin principal and bot-host guild availability checks. Numeric dashboard form values no longer use the generic `api_update_config` path.
- `dashboard_update_resource_settings` accepts only the dashboard text/voice channel and role-selection keys, requires a signed guild-admin principal, and revalidates live guild channel membership, role membership/hierarchy, and distinct verification roles on the bot host. The generic `api_update_config` BotService writer has been removed.
- `account_google_link_status` is a read-only account-settings operation bound to the signed Discord session principal. The bot host requires the requested Discord ID to equal that principal and returns only `linked`/`linked_at`; it never returns Google subject or token material. The Google OAuth start, callback, unlink, and Google-login routes remain disabled on Worker.
- Dashboard configuration mutations are exposed through dedicated operations rather than unrestricted generic configuration writes. The bot host validates guild-scoped values and checks the signed Discord principal against the guild's live permission state.
- Command-role mapping changes (`dashboard_add_command_role`, `dashboard_remove_command_role`) are owner-only. The bot host validates command keys and role membership, rejects `@everyone`, and does not trust a Worker-supplied actor identity (PR #775).
- Template import now applies command-role permission deltas only through those dedicated owner-only operations. Non-owner administrators may still import portable template settings; owner-only role mappings are skipped with an explanatory notice rather than causing a partially applied import to fail (PRs #782–#783).
- Appeal case claim, release, and resolution operations (`api_claim_appeal_by_case`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`) independently require a signed Discord principal and bot-host guild-admin authorization. Regression tests cover authorized administrators, missing principals, and non-administrators (PR #784).
- The internal BotService remains opt-in and default-deny. These changes do not activate the Worker, deploy Cloudflare resources, provision secrets, change DNS, or cut over production traffic.

### Current authorization groups in `web/internal_bot_service.py`

- **Guild administrator required:** dashboard configuration/overview/roles/settings/presence reads and writes, dashboard audit attribution, submitted appeal review, moderation snapshots, and appeal case claim/release/resolve.
- **Guild owner required:** dashboard language changes, command-role mapping changes, audit export, and guild audit snapshot access.
- **Public or separately authenticated operations:** public appeal and verification token flows, health/status and guild discovery, API-key authentication, and explicitly bounded public marketplace snapshots. These operations are not substitutes for authenticated dashboard reads.
- **Generic audit writes:** `api_record_audit` remains restricted to global events; non-null actor IDs must match the signed principal. Dashboard guild audit writes use the dedicated principal-derived operation.

The route inventory is a static operation-name analysis. It does not establish that every route is enabled on Worker, that every DTO is equivalent, or that production session/OAuth behavior has been staging-validated. Continue reviewing each new operation for identity binding, live bot-side permission checks, strict argument/DTO validation, replay protection, idempotency, rate limits, audit behavior, and failure semantics before enabling any additional route.


## Current-main refresh (2026-12-26)

This section supersedes the older method counts above. The source files were re-read
from `main` at `d96d756440006b703c48d47fb3b61ccc38cd41ea` before the Google removal.

The optional Google account feature has now been removed from the Flask application:
the Google sign-in button, account settings page, link/unlink endpoints, callback,
OIDC verifier, Google-specific dependency, and route registration are gone. Discord
OAuth remains the only dashboard authentication provider.

After the removal, the five registered route modules
(`auth`, `dashboard`, `public`, `verify`, and `github_webhook`) contain
**53 distinct BotService operations**. The Worker Fetch client implements
**38 of those 53**, and all 38 are present in the Worker capability allowlist.
The remaining **15 operations are intentionally unavailable** to the Worker.

### Operations still deferred

- **Appeal review and GitHub webhook actions (8):**
  `api_accept_appeal`, `api_claim_appeal_by_case`,
  `api_handle_github_release`, `api_log_dashboard_action`,
  `api_notify_appeal_result`, `api_release_appeal_claim_by_case`,
  `api_resolve_appeal_by_case`, `dashboard_apply_template_snapshot`.
- **Owner notifications (2):**
  `notify_owner_bruteforce`, `notify_owner_killswitch`.
- **Kill-switch/global lock operations (5):**
  `public_get_killswitch_token`, `public_increment_killswitch_attempts`,
  `public_mark_killswitch_token_used`, `public_set_global_lock`,
  `set_guild_locked`.

The counts describe source-level operation coverage, not end-to-end route readiness.
The 38 implemented methods do not mean their routes are enabled: the Worker route
gate currently enables only the JSON health endpoint and the two explicit public
assets by default. Public status remains separately opt-in. OAuth, dashboard,
verification, appeals, webhook, and all other routes remain gated.

### Next safe migration sequence

1. Preserve this inventory as a drift-detection contract in CI.
2. Add and verify read-only operations only after reviewing their exact DTO, guild
   scope, privacy, size bounds, and failure semantics.
3. Review appeal resolution, template application, kill-switch, and webhook writes
   as privileged mutations; never bulk-enable them.
4. Keep Render, OAuth redirect registrations, DNS, production secrets, and Cloudflare
   resources unchanged until the separate production readiness gates are closed.


## Current-main checkpoint after Discord-only authentication cleanup (2026-12-26)

Verified baseline: `main` at `4ed6d81afb7e6590d227f817a6a8ed544308ecba` (after PR #945).

The preceding "Current-main refresh (2026-12-26)" section was captured before PRs #938–#939 completed the removal of Google authentication. Its 53/38/15 operation counts and Google-related route/operation names are historical and must not be used as the current inventory.

The current app factory registers exactly these five user-facing route modules:

- `web/auth.py`
- `web/dashboard.py`
- `web/public.py`
- `web/verify.py`
- `web/github_webhook.py`

There is no active account-link route module. Discord OAuth is the only supported authentication provider. The maintained AST scanner in `cloudflare-spike/tests/test_route_operation_contract.py` follows same-module helpers, repository-local imported helpers, and imported route decorators including nested wrappers. Its current count assertions are deliberately lower bounds, not exact coverage totals. Until an exact inventory generator is maintained and reviewed, do not quote the old 53/38/15 totals or infer a route-coverage percentage from the Worker capability allowlist.

The current Worker route gate remains default-deny. Only the JSON health endpoint and the two explicit public static endpoints are enabled by default; the optional public status endpoint remains disabled unless explicitly enabled. The existence of a supported BotService operation does not enable its Flask route or establish end-to-end parity.

A regression test now asserts that retired Google account-link/login operations do not reappear in the active route-operation scan. Any future authentication-provider change must update this contract deliberately.

No runtime behavior, Worker route enablement, Cloudflare resources, D1 schema, secrets, DNS, Render service, or production OAuth configuration is changed by this inventory refresh.


## Verified route-gate checkpoint after PR #952 (2026-12-27)

Verified `main` baseline: `db89e7f323ee2d23fcd3703b25c300f40a04f772`.

PR #951 added a Worker-native Turnstile Fetch transport and injected it into the isolated Flask Worker entry point. PR #952 added explicit contracts for `verify_page` and `verify_submit`, but both contracts remain disabled: neither is in the enabled-by-default set or the optional-public set. The optional public-status flag therefore cannot activate verification routes.

This is a route-contract and transport checkpoint, not a parity claim. The route-operation inventory remains static analysis and must not be used to infer which Flask routes are live on Worker. The Worker remains default-deny; OAuth, dashboard, verification, appeals, webhook, and other application routes are not enabled. The staging D1 remains blank and no Worker deployment, secrets, OAuth callback, DNS, production website, or Render changes have occurred.

All PR checks for #952 and all three post-merge workflows on the verified main commit completed successfully.
