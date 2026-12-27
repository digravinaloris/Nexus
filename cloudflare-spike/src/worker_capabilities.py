"""Fail-closed capability boundary for the Cloudflare Worker BotService adapter.

This is an interim operation allowlist, not proof of route or behavioral parity.
Only methods implemented by CloudflareFetchBotService may cross this boundary.
Identity-based authorization checks are enabled only through the signed session
principal; the bot host derives the user ID and checks Discord permissions.
"""

from werkzeug.exceptions import ServiceUnavailable


WORKER_SUPPORTED_OPERATIONS = frozenset({
    "health_snapshot",
    "api_handle_github_release",
    "public_status_snapshot",
    "public_appeal_form_snapshot",
    "public_submit_appeal",
    "verify_challenge_form_snapshot",
    "verify_record_failed_attempt",
    "verify_complete",
    "public_global_lock_state",
    "guild_presence",
    "guild_name",
    "api_health_snapshot",
    "api_authenticate_key",
    "api_guild_list_snapshot",
    "api_guild_id_candidates",
    "available_guild_ids",
    "api_text_channels_snapshot",
    "api_roles_snapshot",
    "api_guild_stats_snapshot",
    "api_faq_snapshot",
    "api_members_snapshot",
    "api_rest_config_snapshot",
    "dashboard_config_snapshot",
    "dashboard_public_templates_snapshot",
    "dashboard_template_snapshot",
    "dashboard_presence_ping",
    "dashboard_presence_viewers",
    "dashboard_submitted_appeals_snapshot",
    "api_claim_appeal_by_case",
    "api_release_appeal_claim_by_case",
    "api_resolve_appeal_by_case",
    "api_accept_appeal_by_case",
    "api_notify_appeal_result_by_case",
    "api_appeal_snapshot",
    "api_member_warnings",
    "api_warnlist_snapshot",
    "api_sanction_cases_snapshot",
    "api_audit_snapshot",
    "api_record_audit",
    "dashboard_record_audit",
    "dashboard_add_command_role",
    "dashboard_remove_command_role",
    "dashboard_set_automod_exempt_roles",
    "dashboard_set_feature_toggles",
    "dashboard_apply_template_snapshot",
    "dashboard_set_autorole",
    "dashboard_set_logs_channel",
    "dashboard_set_language",
    "dashboard_set_moderation_lists",
    "dashboard_update_numeric_settings",
    "dashboard_update_resource_settings",
    "dashboard_audit_export_records",
    "dashboard_overview_snapshot",
    "dashboard_sanction_stats_snapshot",
    "dashboard_sanction_types_snapshot",
    "dashboard_roles_snapshot",
    "dashboard_settings_snapshot",
    "is_guild_owner",
    "is_guild_admin",
})


def require_worker_operation(method_name: str) -> None:
    """Reject operations not explicitly supported by the Worker transport."""
    if method_name not in WORKER_SUPPORTED_OPERATIONS:
        raise ServiceUnavailable(
            description="This operation is not enabled on the Cloudflare Worker."
        )
