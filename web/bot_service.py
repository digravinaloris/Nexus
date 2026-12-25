"""Transport-neutral bot service boundary used by the web application.

The Flask routes must depend on this small interface rather than reaching into
Discord's Gateway client directly. The first adapter deliberately preserves the
existing in-process deployment; a signed HTTP adapter can implement the same
contract in a later migration step without changing route response shapes.
"""
from typing import Dict, List, Optional

from flask import current_app, has_app_context


class BotService:
    """Minimal interface consumed by web routes."""

    def health_snapshot(self) -> Dict[str, object]:
        raise NotImplementedError

    def guild_presence(self, guild_id: str) -> Dict[str, bool]:
        """Return bot readiness and guild presence without exposing Discord objects."""
        raise NotImplementedError

    def available_guild_ids(self, candidate_ids: List[str]) -> List[str]:
        """Return candidate guild IDs currently available to the connected bot."""
        raise NotImplementedError

    def api_guild_id_candidates(self) -> List[str]:
        """Return the connected guild IDs as strings for API-key lookup."""
        raise NotImplementedError

    def api_authenticate_key(self, provided_key: str, guild_id: str = None) -> Optional[str]:
        """Verify a per-guild API key server-side and return its authorized guild ID."""
        raise NotImplementedError

    def is_guild_owner(self, guild_id: str, user_id: str) -> bool:
        """Check ownership using the bot's current guild cache."""
        raise NotImplementedError

    def is_guild_admin(self, guild_id: str, user_id: str) -> bool:
        """Check owner or Administrator access using the current guild cache."""
        raise NotImplementedError

    def public_status_snapshot(self) -> Dict[str, object]:
        """Return minimal public status data without leaking Discord client objects."""
        raise NotImplementedError

    def guild_name(self, guild_id: str) -> str:
        """Return a display name for a guild, or a neutral fallback."""
        raise NotImplementedError

    def api_health_snapshot(self, guild_id: str = None) -> Dict[str, object]:
        """Return the existing REST health response without exposing bot objects."""
        raise NotImplementedError

    def api_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        """Return the stored guild config for API auth and config routes."""
        raise NotImplementedError

    def api_rest_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        """Return an allowlisted mobile REST config DTO without secrets or unknown fields."""
        raise NotImplementedError

    def dashboard_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        """Return an allowlisted dashboard configuration read model."""
        raise NotImplementedError

    def api_faq_snapshot(self, guild_id: str) -> Optional[Dict[str, object]]:
        """Return a guild FAQ document for the API service."""
        raise NotImplementedError

    def api_faq_add_entry(self, guild_id: str, entry: Dict[str, object]) -> None:
        """Append a validated FAQ entry for the mobile API."""
        raise NotImplementedError

    def api_faq_remove_entry(self, guild_id: str, entry_id: str) -> bool:
        """Remove one FAQ entry and report whether it existed."""
        raise NotImplementedError

    def api_faq_set_enabled(self, guild_id: str, enabled: bool) -> None:
        """Update the guild FAQ enabled state."""
        raise NotImplementedError

    def api_audit_snapshot(self, guild_id: str, limit: int = 20) -> List[Dict[str, object]]:
        """Return the merged audit feed for the mobile API."""
        raise NotImplementedError

    def api_sanction_cases_snapshot(self, guild_id: str, filter_type: str = "", limit: int = 50) -> List[Dict[str, object]]:
        """Return filtered sanction cases for the mobile API."""
        raise NotImplementedError

    def api_record_audit(self, guild_id: str, actor_id: Optional[str], actor_name: str, action: str, details: str = "") -> None:
        """Persist a bounded audit event for a guild or the global web surface."""
        raise NotImplementedError

    def dashboard_record_audit(self, guild_id: str, actor_id: Optional[str], actor_name: str, action: str, details: str = "") -> None:
        """Persist a dashboard audit event; remote adapters must derive actor identity from the signed session."""
        raise NotImplementedError

    def api_member_warnings(self, guild_id: str, user_id: str) -> int:
        """Return the persisted warning count for one member."""
        raise NotImplementedError

    def api_warnlist_snapshot(self, guild_id: str) -> List[Dict[str, object]]:
        """Return members with active warnings for the mobile API."""
        raise NotImplementedError

    def api_submitted_appeals(self, guild_id: str) -> List[Dict[str, object]]:
        """Return submitted appeals for one guild."""
        raise NotImplementedError

    def dashboard_submitted_appeals_snapshot(self, guild_id: str, limit: int = 100) -> List[Dict[str, object]]:
        """Return bounded, token-free appeal DTOs for the dashboard review queue."""
        raise NotImplementedError

    def api_get_appeal(self, token: str) -> Optional[Dict[str, object]]:
        """Return one appeal by its token."""
        raise NotImplementedError
    def public_appeal_form_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Return a strictly allowlisted public appeal-form DTO by token."""
        raise NotImplementedError


    def api_appeal_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Return a minimal, token-free appeal DTO for internal transport."""
        raise NotImplementedError

    def public_get_killswitch_token(self, token: str) -> Optional[Dict[str, object]]:
        """Look up one global kill-switch token."""
        raise NotImplementedError

    def public_increment_killswitch_attempts(self, token: str) -> Optional[int]:
        """Atomically count one failed kill-switch code attempt."""
        raise NotImplementedError

    def public_mark_killswitch_token_used(self, token: str) -> bool:
        """Atomically consume one valid kill-switch token."""
        raise NotImplementedError

    def public_global_lock_state(self) -> bool:
        """Return the persisted global bot lock state."""
        raise NotImplementedError

    def public_set_global_lock(self, locked: bool) -> None:
        """Persist the global bot lock state."""
        raise NotImplementedError

    def public_submit_ban_appeal(self, token: str, appeal_text: str, submitted_at) -> bool:
        """Atomically submit a public ban appeal."""
        raise NotImplementedError

    def public_submit_appeal(self, token: str, appeal_text: str, submitted_at) -> Optional[Dict[str, object]]:
        """Atomically submit an appeal and notify its review channel on the winning transition."""
        raise NotImplementedError

    def verify_get_valid_challenge(self, token: str) -> Optional[Dict[str, object]]:
        """Return a live, unused verification challenge."""
        raise NotImplementedError

    def verify_challenge_form_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Return only the guild ID and remaining attempts needed by the public verification form."""
        raise NotImplementedError

    def verify_record_failed_attempt(self, token: str) -> int:
        """Atomically count one failed Turnstile verification."""
        raise NotImplementedError

    def verify_mark_used(self, token: str) -> bool:
        """Atomically consume one verification challenge."""
        raise NotImplementedError

    def verify_complete(self, token: str) -> Optional[Dict[str, object]]:
        """Consume a Turnstile challenge and grant roles using identity stored on the bot host."""
        raise NotImplementedError

    def api_claim_appeal(self, guild_id: str, token: str) -> bool:
        """Atomically claim a pending appeal for review."""
        raise NotImplementedError

    def api_release_appeal_claim(self, guild_id: str, token: str) -> None:
        """Release a pending appeal review claim after a failed action."""
        raise NotImplementedError

    def api_resolve_appeal(self, guild_id: str, token: str, status: str) -> bool:
        """Resolve a claimed appeal to an accepted or denied state."""
        raise NotImplementedError

    def api_claim_appeal_by_case(self, guild_id: str, case_id: int) -> bool:
        """Atomically claim a submitted appeal by its guild-scoped case ID."""
        raise NotImplementedError

    def api_release_appeal_claim_by_case(self, guild_id: str, case_id: int) -> bool:
        """Release a case-ID appeal claim after a failed resolution action."""
        raise NotImplementedError

    def api_resolve_appeal_by_case(self, guild_id: str, case_id: int, status: str) -> bool:
        """Resolve a claimed appeal by its guild-scoped case ID."""
        raise NotImplementedError

    def api_guild_list_snapshot(self, guild_id: str = None) -> Optional[List[Dict[str, object]]]:
        """Return serializable guild list DTOs, or None when the bot is offline."""
        raise NotImplementedError

    def api_text_channels_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        """Return text channel DTOs for one guild, or None when the bot is offline."""
        raise NotImplementedError

    def api_roles_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        """Return non-default role DTOs for one guild, or None when the bot is offline."""
        raise NotImplementedError

    def dashboard_presence_ping(self, guild_id: str, user_id: str, name: str) -> None:
        """Record a dashboard viewer heartbeat for a guild."""
        raise NotImplementedError

    def dashboard_presence_viewers(self, guild_id: str) -> List[str]:
        """Return names of dashboard viewers whose heartbeat is still fresh."""
        raise NotImplementedError

    def dashboard_settings_snapshot(self, guild_id: str) -> Optional[Dict[str, object]]:
        """Return serializable guild, channel, and role data for dashboard settings."""
        raise NotImplementedError

    def dashboard_roles_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        """Return all guild roles, including @everyone, as serializable DTOs."""
        raise NotImplementedError

    def dashboard_overview_snapshot(self, guild_id: str, ticket_category_id: str = None) -> Optional[Dict[str, object]]:
        """Return serializable data needed by the main dashboard page."""
        raise NotImplementedError

    def dashboard_add_command_role(self, guild_id: str, command: str, role_id: int) -> None:
        """Add one command permission role."""
        raise NotImplementedError

    def dashboard_remove_command_role(self, guild_id: str, command: str, role_id: int) -> None:
        """Remove one command permission role."""
        raise NotImplementedError

    def dashboard_set_automod_exempt_roles(self, guild_id: str, role_ids: List[int]) -> None:
        """Replace the guild's bounded AutoMod exemption role list."""
        raise NotImplementedError

    def dashboard_set_feature_toggles(self, guild_id: str, updates: Dict[str, bool]) -> None:
        """Apply a bounded allowlist of dashboard feature toggle changes."""
        raise NotImplementedError

    def dashboard_set_autorole(self, guild_id: str, role_id: Optional[int]) -> None:
        """Set or clear the guild's safe automatic assignment role."""
        raise NotImplementedError

    def dashboard_set_logs_channel(self, guild_id: str, channel_id: int) -> None:
        """Set the guild's log channel using a live text-channel ID."""
        raise NotImplementedError

    def dashboard_update_numeric_settings(self, guild_id: str, updates: Dict[str, object]) -> None:
        """Apply allowlisted, bounded numeric dashboard settings on the bot host."""
        raise NotImplementedError

    def dashboard_update_resource_settings(self, guild_id: str, updates: Dict[str, object]) -> None:
        """Apply guild-local dashboard channel/role selections after bot-side validation."""
        raise NotImplementedError

    def dashboard_set_language(self, guild_id: str, language: str) -> None:
        """Set the guild's dashboard language; only the owner may invoke this."""
        raise NotImplementedError

    def dashboard_set_moderation_lists(
        self, guild_id: str, banned_words: Optional[List[str]], banned_domains: Optional[List[str]]
    ) -> None:
        """Replace only the supplied bounded AutoMod word/domain lists."""
        raise NotImplementedError

    def dashboard_sanction_stats_snapshot(self, guild_id: str, days: int = 30) -> List[object]:
        """Return the dashboard sanction activity series."""
        raise NotImplementedError

    def dashboard_sanction_types_snapshot(self, guild_id: str) -> List[str]:
        """Return the sanction types currently present for one guild."""
        raise NotImplementedError

    def dashboard_audit_export_records(self, guild_id: str) -> List[Dict[str, object]]:
        """Return full audit records for dashboard exports."""
        raise NotImplementedError

    def dashboard_public_templates_snapshot(self) -> List[Dict[str, object]]:
        """Return public marketplace metadata without template snapshots or creator IDs."""
        raise NotImplementedError

    def dashboard_template_snapshot(self, code: str) -> Optional[Dict[str, object]]:
        """Return one public marketplace template by share code, without creator metadata."""
        raise NotImplementedError

    def dashboard_apply_template_snapshot(self, guild_id: str, snapshot: Dict[str, object]) -> None:
        """Apply the portable part of a marketplace template."""
        raise NotImplementedError

    def api_handle_github_release(self, delivery_id: str, release: Dict[str, object]) -> str:
        """Dispatch a verified GitHub release webhook and deduplicate its delivery."""
        raise NotImplementedError

    def api_members_snapshot(self, guild_id: str) -> Optional[List[Dict[str, object]]]:
        """Return serializable member DTOs for one guild, or None when the bot is offline."""
        raise NotImplementedError

    def set_guild_locked(self, guild_id: str, locked: bool) -> bool:
        """Set a guild lock flag; false when the bot runtime is unavailable."""
        raise NotImplementedError

    def api_guild_stats_snapshot(self, guild_id: str, ticket_category_id: str = None) -> Optional[Dict[str, object]]:
        """Return Discord-derived guild stats without exposing runtime objects."""
        raise NotImplementedError

    def api_unmute_member(self, guild_id: str, user_id: str):
        """Remove a timeout from a member and log it; return success/error pair."""
        raise NotImplementedError

    def api_broadcast(self, guild_id: str, channel_id: str, message: str, mention: str = "none"):
        """Send a API broadcast; return a success/error pair."""
        raise NotImplementedError

    def api_mute_member(self, guild_id: str, user_id: str, minutes: int, reason: str):
        """Apply a timeout and write its existing sanction/log records."""
        raise NotImplementedError

    def api_ban_member(self, guild_id: str, user_id: str, reason: str):
        """Ban a member and write its existing sanction/log records."""
        raise NotImplementedError

    def api_kick_member(self, guild_id: str, user_id: str, reason: str):
        """Kick a member and write its existing sanction/log records."""
        raise NotImplementedError

    def api_warn_member(self, guild_id: str, user_id: str, reason: str):
        """Record a member warning and attempt the existing Discord log."""
        raise NotImplementedError

    def api_unwarn_member(self, guild_id: str, user_id: str):
        """Remove one warning and best-effort log the updated count."""
        raise NotImplementedError

    def api_accept_appeal(self, guild_id: str, user_id: str, sanction_type: str, case_id: int):
        """Reverse only the exact sanction case associated with the approved appeal."""
        raise NotImplementedError

    def api_notify_appeal_result(self, guild_id: str, user_id: str, case_id: str, accepted: bool, result=None):
        """Best-effort DM the user after the appeal has been resolved."""
        raise NotImplementedError

    def api_grant_verified(self, guild_id: str, user_id: str):
        """Apply verification roles without exposing Discord guild/member objects to web routes."""
        raise NotImplementedError

    def api_log_dashboard_action(self, guild_id: str, actor_name: str, action: str, details: str = ""):
        """Best-effort post of a dashboard audit event to the configured Discord log channel."""
        raise NotImplementedError

    def api_post_appeal_for_review(self, guild_id: str, appeal: Dict[str, object], appeal_text: str):
        """Forward a submitted appeal to its configured Discord review channel."""
        raise NotImplementedError

    def account_create_pending_google_login(self, state: str, nonce: str, code_verifier: str, expires_in: int = 600) -> str:
        raise NotImplementedError

    def account_pending_google_login_nonce_digest(self, state: str) -> Optional[str]:
        raise NotImplementedError

    def account_pending_google_login_code_verifier(self, state: str) -> Optional[str]:
        raise NotImplementedError

    def account_consume_pending_google_login(self, state: str) -> bool:
        raise NotImplementedError

    def account_refresh_discord_credentials(self, discord_user_id: str, client_id: str, client_secret: str) -> Optional[Dict[str, object]]:
        """Refresh Discord credentials without returning the stored refresh token."""
        raise NotImplementedError

    def account_create_pending_google_link(self, discord_user_id: str, state: str, nonce: str, code_verifier: str, discord_refresh_token: str, expires_in: int = 600) -> str:
        """Persist an encrypted, expiring, one-time Google OAuth link attempt."""
        raise NotImplementedError

    def account_pending_google_nonce_digest(self, state: str) -> Optional[str]:
        """Return only the expected nonce digest for an unexpired OAuth attempt."""
        raise NotImplementedError

    def account_pending_google_discord_user_id(self, state: str) -> Optional[str]:
        """Return the Discord ID bound to an unexpired pending association attempt."""
        raise NotImplementedError

    def account_pending_google_code_verifier(self, state: str) -> Optional[str]:
        """Return the short-lived PKCE verifier for a server-side Google code exchange."""
        raise NotImplementedError

    def account_complete_pending_google_link(self, state: str, google_issuer: str, google_subject: str) -> Optional[str]:
        """Atomically consume a pending attempt and finalize its verified identity link."""
        raise NotImplementedError

    def account_link_google(self, discord_user_id: str, google_issuer: str, google_subject: str, discord_refresh_token: str) -> None:
        """Persist a verified Google identity and encrypted Discord refresh token."""
        raise NotImplementedError

    def account_google_link_status(self, discord_user_id: str) -> Dict[str, object]:
        """Return safe link status for the authenticated account settings page."""
        raise NotImplementedError

    def account_resolve_google_identity(self, google_issuer: str, google_subject: str) -> Optional[str]:
        """Resolve a verified Google subject to its existing Discord user ID."""
        raise NotImplementedError

    def account_rotate_discord_refresh_token(self, discord_user_id: str, previous_token: str, replacement_token: str) -> bool:
        """Atomically persist a rotated Discord refresh token."""
        raise NotImplementedError

    def account_unlink_google_for_discord_user(self, discord_user_id: str) -> bool:
        """Remove the Google link for the Discord account after fresh Discord reauth."""
        raise NotImplementedError

    def account_unlink_google(self, discord_user_id: str, google_issuer: str, google_subject: str) -> bool:
        """Remove a Google identity link and its encrypted Discord credential."""
        raise NotImplementedError

    def notify_owner_bruteforce(self, ip: str):
        """Send the owner a best-effort alert for a kill-switch brute-force attempt."""
        raise NotImplementedError

    def notify_owner_killswitch(self, locked: bool):
        """Notify the owner when the global kill-switch changes state."""
        raise NotImplementedError


_service_instance: Optional[BotService] = None


def get_bot_service() -> BotService:
    """Return the app-injected adapter, or the legacy process-wide fallback."""
    if has_app_context():
        app_service = current_app.extensions.get("nexus_bot_service")
        if app_service is not None:
            return app_service

    global _service_instance
    if _service_instance is None:
        from web.in_process_bot_service import InProcessBotService
        _service_instance = InProcessBotService()
    return _service_instance
