"""Fail-closed capability boundary for the Cloudflare Worker BotService adapter.

This is an interim operation allowlist, not proof of route or behavioral parity.
Only methods implemented by CloudflareFetchBotService may cross this boundary.
Identity-based authorization checks stay disabled until a trusted authenticated
principal is bound to the signed request and independently checked by the bot.
"""

from werkzeug.exceptions import ServiceUnavailable


WORKER_SUPPORTED_OPERATIONS = frozenset({
    "health_snapshot",
    "public_status_snapshot",
    "public_appeal_form_snapshot",
    "public_submit_appeal",
    "verify_challenge_form_snapshot",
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
    "api_appeal_snapshot",
    "api_member_warnings",
    "api_warnlist_snapshot",
    "api_sanction_cases_snapshot",
    "api_audit_snapshot",
    "api_record_audit",
    "dashboard_audit_export_records",
    "dashboard_overview_snapshot",
    "dashboard_sanction_stats_snapshot",
    "dashboard_sanction_types_snapshot",
    "dashboard_roles_snapshot",
    "dashboard_settings_snapshot",
})


def require_worker_operation(method_name: str) -> None:
    """Reject operations not explicitly supported by the Worker transport."""
    if method_name not in WORKER_SUPPORTED_OPERATIONS:
        raise ServiceUnavailable(
            description="This operation is not enabled on the Cloudflare Worker."
        )
}