# Cloudflare route-to-service inventory (refreshed 2026-11-29)

Audit baseline: `main` commit `b0d3a9b32e1285592fd6fc86d8869c0053ef0152`. This inventory is regenerated from the current source declarations and route call sites. It is a method-name comparison only, not behavioral parity or cutover certification.

## Executive summary

- `BotService` declares 82 public operations.
- `InProcessBotService` declares 82 public methods and covers 82 of 82 interface operations.
- The six Flask route modules reference 78 distinct BotService operations.
- `SignedHttpBotService` declares 39 public methods.
- `CloudflareFetchBotService` declares 38 public methods.
- 35 of the 78 route-used operation names exist on the Worker Fetch client; 43 route-used operations remain absent.
- The Worker client also contains 3 methods not directly called by these Flask route modules (including spike/internal-only transport operations).
- A matching method name does not prove equivalent authorization, error mapping, schema, mutation idempotency, audit behavior, or route response parity.

## Route usage by module

### `web/dashboard.py` — 35 operations

`available_guild_ids`, `is_guild_owner`, `guild_name`, `api_health_snapshot`, `dashboard_config_snapshot`, `api_update_config`, `api_audit_snapshot`, `api_sanction_cases_snapshot`, `api_record_audit`, `dashboard_submitted_appeals_snapshot`, `api_claim_appeal_by_case`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `dashboard_presence_ping`, `dashboard_presence_viewers`, `dashboard_settings_snapshot`, `dashboard_roles_snapshot`, `dashboard_overview_snapshot`, `dashboard_add_command_role`, `dashboard_remove_command_role`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `dashboard_calendar_has_duplicate_event`, `dashboard_calendar_insert_event`, `dashboard_calendar_delete_event`, `dashboard_calendar_upcoming_events`, `dashboard_audit_export_records`, `dashboard_public_templates_snapshot`, `dashboard_template_snapshot`, `dashboard_apply_template_snapshot`, `set_guild_locked`, `api_accept_appeal`, `api_notify_appeal_result`, `api_announce_calendar_event`, `api_log_dashboard_action`

### `web/public.py` — 15 operations

`health_snapshot`, `public_status_snapshot`, `guild_name`, `api_record_audit`, `public_appeal_form_snapshot`, `api_get_appeal`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_global_lock_state`, `public_set_global_lock`, `public_submit_ban_appeal`, `api_post_appeal_for_review`, `notify_owner_bruteforce`, `notify_owner_killswitch`

### `web/verify.py` — 6 operations

`guild_name`, `api_record_audit`, `verify_get_valid_challenge`, `verify_record_failed_attempt`, `verify_mark_used`, `api_grant_verified`

### `web/rest_api.py` — 34 operations

`guild_presence`, `api_authenticate_key`, `api_health_snapshot`, `api_rest_config_snapshot`, `api_update_config`, `api_faq_snapshot`, `api_faq_add_entry`, `api_faq_remove_entry`, `api_faq_set_enabled`, `api_audit_snapshot`, `api_sanction_cases_snapshot`, `api_record_audit`, `api_member_warnings`, `api_warnlist_snapshot`, `api_submitted_appeals`, `api_get_appeal`, `api_claim_appeal`, `api_release_appeal_claim`, `api_resolve_appeal`, `api_guild_list_snapshot`, `api_text_channels_snapshot`, `api_roles_snapshot`, `api_members_snapshot`, `set_guild_locked`, `api_guild_stats_snapshot`, `api_unmute_member`, `api_broadcast`, `api_mute_member`, `api_ban_member`, `api_kick_member`, `api_warn_member`, `api_unwarn_member`, `api_accept_appeal`, `api_notify_appeal_result`

### `web/auth.py` — 1 operations

`guild_presence`

### `web/github_webhook.py` — 1 operations

`api_handle_github_release`

## Current declared client surfaces

### BotService interface (83)

`health_snapshot`, `guild_presence`, `available_guild_ids`, `api_guild_id_candidates`, `api_authenticate_key`, `is_guild_owner`, `is_guild_admin`, `public_status_snapshot`, `public_appeal_form_snapshot`, `guild_name`, `api_health_snapshot`, `api_config_snapshot`, `api_rest_config_snapshot`, `dashboard_config_snapshot`, `api_update_config`, `api_faq_snapshot`, `api_faq_add_entry`, `api_faq_remove_entry`, `api_faq_set_enabled`, `api_audit_snapshot`, `api_sanction_cases_snapshot`, `api_record_audit`, `api_member_warnings`, `api_warnlist_snapshot`, `api_submitted_appeals`, `dashboard_submitted_appeals_snapshot`, `api_get_appeal`, `api_appeal_snapshot`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_global_lock_state`, `public_set_global_lock`, `public_submit_ban_appeal`, `verify_get_valid_challenge`, `verify_challenge_form_snapshot`, `verify_record_failed_attempt`, `verify_mark_used`, `api_claim_appeal`, `api_release_appeal_claim`, `api_resolve_appeal`, `api_claim_appeal_by_case`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `api_guild_list_snapshot`, `api_text_channels_snapshot`, `api_roles_snapshot`, `dashboard_presence_ping`, `dashboard_presence_viewers`, `dashboard_settings_snapshot`, `dashboard_roles_snapshot`, `dashboard_overview_snapshot`, `dashboard_add_command_role`, `dashboard_remove_command_role`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `dashboard_calendar_has_duplicate_event`, `dashboard_calendar_insert_event`, `dashboard_calendar_delete_event`, `dashboard_calendar_upcoming_events`, `dashboard_audit_export_records`, `dashboard_public_templates_snapshot`, `dashboard_template_snapshot`, `dashboard_apply_template_snapshot`, `api_handle_github_release`, `api_members_snapshot`, `set_guild_locked`, `api_guild_stats_snapshot`, `api_unmute_member`, `api_broadcast`, `api_mute_member`, `api_ban_member`, `api_kick_member`, `api_warn_member`, `api_unwarn_member`, `api_accept_appeal`, `api_notify_appeal_result`, `api_announce_calendar_event`, `api_grant_verified`, `api_log_dashboard_action`, `api_post_appeal_for_review`, `notify_owner_bruteforce`, `notify_owner_killswitch`

### In-process adapter (83)

`dashboard_presence_ping`, `dashboard_presence_viewers`, `is_guild_owner`, `is_guild_admin`, `available_guild_ids`, `api_guild_id_candidates`, `api_authenticate_key`, `guild_presence`, `guild_name`, `public_appeal_form_snapshot`, `api_health_snapshot`, `api_guild_list_snapshot`, `api_text_channels_snapshot`, `api_roles_snapshot`, `dashboard_settings_snapshot`, `dashboard_roles_snapshot`, `api_handle_github_release`, `dashboard_overview_snapshot`, `api_members_snapshot`, `set_guild_locked`, `api_config_snapshot`, `dashboard_config_snapshot`, `api_rest_config_snapshot`, `api_update_config`, `api_faq_snapshot`, `api_faq_add_entry`, `api_faq_remove_entry`, `api_faq_set_enabled`, `api_audit_snapshot`, `api_sanction_cases_snapshot`, `api_record_audit`, `api_member_warnings`, `api_warnlist_snapshot`, `api_submitted_appeals`, `dashboard_submitted_appeals_snapshot`, `api_get_appeal`, `api_appeal_snapshot`, `api_claim_appeal`, `api_release_appeal_claim`, `api_resolve_appeal`, `api_claim_appeal_by_case`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `dashboard_add_command_role`, `dashboard_remove_command_role`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `dashboard_calendar_has_duplicate_event`, `dashboard_calendar_insert_event`, `dashboard_calendar_delete_event`, `dashboard_calendar_upcoming_events`, `dashboard_audit_export_records`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_global_lock_state`, `public_set_global_lock`, `public_submit_ban_appeal`, `verify_get_valid_challenge`, `verify_challenge_form_snapshot`, `verify_record_failed_attempt`, `verify_mark_used`, `dashboard_public_templates_snapshot`, `dashboard_template_snapshot`, `dashboard_apply_template_snapshot`, `api_guild_stats_snapshot`, `api_unmute_member`, `api_broadcast`, `api_mute_member`, `api_ban_member`, `api_kick_member`, `api_warn_member`, `api_unwarn_member`, `api_accept_appeal`, `api_notify_appeal_result`, `api_grant_verified`, `api_log_dashboard_action`, `api_post_appeal_for_review`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `api_announce_calendar_event`, `public_status_snapshot`, `health_snapshot`

### Signed HTTP adapter (40)

`health_snapshot`, `public_status_snapshot`, `public_appeal_form_snapshot`, `verify_challenge_form_snapshot`, `available_guild_ids`, `api_guild_id_candidates`, `is_guild_owner`, `is_guild_admin`, `guild_presence`, `guild_name`, `api_text_channels_snapshot`, `api_roles_snapshot`, `api_faq_snapshot`, `api_members_snapshot`, `api_guild_list_snapshot`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `api_rest_config_snapshot`, `dashboard_config_snapshot`, `dashboard_public_templates_snapshot`, `dashboard_template_snapshot`, `dashboard_presence_ping`, `dashboard_presence_viewers`, `dashboard_calendar_has_duplicate_event`, `dashboard_calendar_upcoming_events`, `dashboard_audit_export_records`, `api_authenticate_key`, `api_member_warnings`, `api_warnlist_snapshot`, `api_audit_snapshot`, `dashboard_submitted_appeals_snapshot`, `api_claim_appeal_by_case`, `api_release_appeal_claim_by_case`, `api_resolve_appeal_by_case`, `api_sanction_cases_snapshot`, `dashboard_roles_snapshot`, `dashboard_settings_snapshot`, `dashboard_overview_snapshot`, `api_guild_stats_snapshot`, `api_health_snapshot`

### Cloudflare Worker Fetch adapter (39)

`health_snapshot`, `public_status_snapshot`, `public_appeal_form_snapshot`, `verify_challenge_form_snapshot`, `public_global_lock_state`, `is_guild_owner`, `is_guild_admin`, `guild_presence`, `guild_name`, `api_health_snapshot`, `api_authenticate_key`, `api_guild_list_snapshot`, `api_guild_id_candidates`, `available_guild_ids`, `api_text_channels_snapshot`, `api_roles_snapshot`, `api_guild_stats_snapshot`, `api_faq_snapshot`, `api_members_snapshot`, `api_rest_config_snapshot`, `dashboard_config_snapshot`, `dashboard_public_templates_snapshot`, `dashboard_template_snapshot`, `dashboard_presence_ping`, `dashboard_presence_viewers`, `dashboard_submitted_appeals_snapshot`, `api_appeal_snapshot`, `api_member_warnings`, `api_warnlist_snapshot`, `api_sanction_cases_snapshot`, `api_audit_snapshot`, `dashboard_audit_export_records`, `dashboard_calendar_has_duplicate_event`, `dashboard_calendar_upcoming_events`, `dashboard_overview_snapshot`, `dashboard_sanction_stats_snapshot`, `dashboard_sanction_types_snapshot`, `dashboard_roles_snapshot`, `dashboard_settings_snapshot`

## Route-used operations absent from Worker Fetch (43)

`api_accept_appeal`, `api_announce_calendar_event`, `api_ban_member`, `api_broadcast`, `api_claim_appeal`, `api_claim_appeal_by_case`, `api_faq_add_entry`, `api_faq_remove_entry`, `api_faq_set_enabled`, `api_get_appeal`, `api_grant_verified`, `api_handle_github_release`, `api_kick_member`, `api_log_dashboard_action`, `api_mute_member`, `api_notify_appeal_result`, `api_post_appeal_for_review`, `api_record_audit`, `api_release_appeal_claim`, `api_release_appeal_claim_by_case`, `api_resolve_appeal`, `api_resolve_appeal_by_case`, `api_submitted_appeals`, `api_unmute_member`, `api_unwarn_member`, `api_update_config`, `api_warn_member`, `dashboard_add_command_role`, `dashboard_apply_template_snapshot`, `dashboard_calendar_delete_event`, `dashboard_calendar_insert_event`, `dashboard_remove_command_role`, `notify_owner_bruteforce`, `notify_owner_killswitch`, `public_get_killswitch_token`, `public_increment_killswitch_attempts`, `public_mark_killswitch_token_used`, `public_set_global_lock`, `public_submit_ban_appeal`, `set_guild_locked`, `verify_get_valid_challenge`, `verify_mark_used`, `verify_record_failed_attempt`

## Security review of remaining read paths

The remaining read operations are not safe to expose by simply adding their existing BotService methods to the Worker client. They return records containing bearer credentials or member/appeal details:

| Existing operation | Data/risk observed | Migration decision |
| --- | --- | --- |
| `verify_get_valid_challenge` | Returns the stored challenge document, including its bearer token, guild and user IDs, attempt counters, expiry/creation timestamps, and used state. | Best next candidate, but only through a dedicated `verify_challenge_form_snapshot` projection. The GET form needs `guild_id` and `attempts_left`; it does not need `user_id`, the token, timestamps, or raw storage fields. Keep verification POST, failed-attempt writes, token consumption, Turnstile secret use, and role granting on the bot host. |
| `api_get_appeal` | Returns the full appeal record used by the submission/review flow, including private member and appeal content. | Do not expose through Worker Fetch. Design a separate purpose-specific DTO for any future read UI; never return the appeal token or private appeal text by default. |
| `api_submitted_appeals` | Returns submitted appeal records rather than a bounded, public-safe view. | Keep on the bot host until a consumer-specific, bounded DTO and authorization check are defined. The existing dashboard snapshot is a separate contract and must not be treated as interchangeable. |
| `public_get_killswitch_token` | Reads the token record used by the email + TOTP kill-switch flow. | Keep on the bot host. The record is part of a security-sensitive, state-changing confirmation flow; do not expose it as a generic read endpoint. |

The verification form snapshot is now implemented in this PR as a dedicated `verify_challenge_form_snapshot` operation and a separately gated Worker GET endpoint at `/api/public/verify/<token>`. Its response is exactly `{guild_id, attempts_left}`, with strict validation and a bounded attempt count. The bearer token is accepted only as the lookup argument and is never echoed; the user ID and raw storage metadata stay on the bot host. The endpoint requires `NEXUS_PUBLIC_VERIFY_READ_ENABLED=true`, and the disposable smoke workflow enables that flag only for its local fixture. Worker responses use `Cache-Control: no-store` and `Referrer-Policy: no-referrer`. This is not a production deployment or traffic cutover.

Verification POST, failed-attempt writes, challenge consumption, Turnstile secret use, and role granting remain on the persistent bot host. The existing `verify_get_valid_challenge` method is not added to the Worker transport.

## Next sequence

1. Verify the new DTO through the signed dispatch, Worker client, and local smoke tests; keep the new Worker route opt-in and disabled unless explicitly configured.
2. Keep verification POST, failed-attempt writes, challenge consumption, Turnstile secret use, role grants, appeals, killswitch operations, configuration writes, moderation, calendar writes, role changes, and webhook delivery on the persistent bot host until their individual security contracts are approved.
3. Complete production opaque/encrypted OAuth sessions before moving any identity-bearing route to a Worker.
4. Inject a remote adapter into a separately testable Worker app only after route, template, static asset, environment, and failure-mode parity tests pass.

## Scope and reproducibility

Generated from source at PR branch commit `055237271b9c114ac8920a5cbaf5ca240d97f2f9` (based on main `b0d3a9b32e1285592fd6fc86d8869c0053ef0152`). Route call sites scanned in `web/dashboard.py`, `web/public.py`, `web/verify.py`, `web/rest_api.py`, `web/auth.py`, and `web/github_webhook.py`; declarations scanned in `web/bot_service.py`, `web/in_process_bot_service.py`, `web/http_bot_service.py`, and `cloudflare-spike/src/bot_service_client.py`.

The scan matches calls to declared BotService method names in each route module. It intentionally counts method names, not runtime execution paths or behavioral parity. The signed internal dispatch allowlist is a separate security boundary and must be reviewed independently for every new operation. Regenerate after route or service contract changes.
