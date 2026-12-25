"""Transport-neutral bot service boundary used by the web application.

The Flask routes must depend on this small interface rather than reaching into
Discord's Gateway client directly. The first adapter deliberately preserves the
existing in-process deployment; a signed HTTP adapter can implement the same
contract in a later migration step without changing route response shapes.
"""
from typing import Dict, List, Optional
import datetime
import re
import math
import secrets
import time

from nexus_runtime import core
import discord
from catalogs.features import FEATURE_TOGGLES
from localization.i18n import TRANSLATIONS
from services.template_ops import _apply_template_base_config
from services.role_permissions import is_safe_self_service_role
from stores.template_store import get_public_template_by_code, list_public_templates
from stores.killswitch_store import get_killswitch_token, increment_killswitch_attempts, mark_killswitch_token_used
from security.verification import get_valid_challenge, mark_used, record_failed_attempt
from security.turnstile import MAX_ATTEMPTS
from stores.config_store import add_command_role, add_locked_guild_id, get_config, get_global_lock, remove_command_role, remove_locked_guild_id, set_global_lock, update_config, update_config_fields
from stores.faq_store import add_faq_entry, get_faq, remove_faq_entry, set_faq_enabled
from audit_services.audit import get_audit_log, record_audit
from audit_services.export import _get_audit_records
from services.bridge import run_coroutine
from services.discord_logging import log_ban, log_dashboard_action, log_kick, log_mute, log_unmute, log_unwarn, log_warn
from stores.sanctions_store import claim_sanction_appeal, claim_sanction_appeal_by_case, get_ban_appeal, get_dashboard_warning_counts, get_sanction_cases, get_sanction_stats, get_sanction_types, get_submitted_appeals, get_warnlist, get_warns, log_sanction, release_sanction_appeal_claim, release_sanction_appeal_claim_by_case, resolve_sanction_appeal, resolve_sanction_appeal_by_case, set_warns, submit_ban_appeal
from helpers import utils
from services.moderation_actions import _dm_user_appeal_result, post_appeal_for_review, reverse_sanction
from services.owner_notify import notify_owner_bruteforce, notify_owner_killswitch
from web.bot_service import BotService


class InProcessBotService(BotService):
    """Compatibility adapter for the current single-process bot + web runtime."""

    PRESENCE_TTL_SECONDS = 25

    def __init__(self):
        self._dashboard_presence = {}
        self._account_link_store = None

    def _get_account_link_store(self):
        if self._account_link_store is None:
            from stores.account_link_store import AccountLinkStore
            store = AccountLinkStore()
            store.ensure_indexes()
            self._account_link_store = store
        return self._account_link_store

    def account_create_pending_google_login(self, state: str, nonce: str, code_verifier: str, expires_in: int = 600) -> str:
        return self._get_account_link_store().create_pending_google_login(
            state, nonce, code_verifier, expires_in
        )

    def account_pending_google_login_nonce_digest(self, state: str) -> Optional[str]:
        return self._get_account_link_store().get_pending_google_login_nonce_digest(state)

    def account_pending_google_login_code_verifier(self, state: str) -> Optional[str]:
        return self._get_account_link_store().get_pending_google_login_code_verifier(state)

    def account_consume_pending_google_login(self, state: str) -> bool:
        return self._get_account_link_store().consume_pending_google_login(state)

    def account_refresh_discord_credentials(self, discord_user_id: str, client_id: str, client_secret: str) -> Optional[Dict[str, object]]:
        """Refresh the encrypted Discord credential without exposing the refresh token."""
        import importlib
        try:
            requests_module = importlib.import_module("requests")
            store = self._get_account_link_store()
            previous_refresh_token = store.get_discord_refresh_token(discord_user_id)
            if not previous_refresh_token:
                return None
            token_response = requests_module.post(
                "https://discord.com/api/oauth2/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": previous_refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
                allow_redirects=False,
            )
            if token_response.status_code != 200:
                try:
                    error_payload = token_response.json()
                    if (
                        token_response.status_code == 400
                        and isinstance(error_payload, dict)
                        and error_payload.get("error") == "invalid_grant"
                    ):
                        store.unlink_google_account_if_refresh_token_matches(
                            discord_user_id, previous_refresh_token
                        )
                except Exception:
                    pass
                return None
            token_data = token_response.json()
            access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
            expires_in = token_data.get("expires_in") if isinstance(token_data, dict) else None
            replacement_refresh_token = token_data.get("refresh_token") if isinstance(token_data, dict) else None
            # A successful exchange can rotate the refresh token even if another
            # response field is malformed. Validate and persist the replacement
            # independently before validating the short-lived access-token fields.
            if (
                not isinstance(replacement_refresh_token, str)
                or not 1 <= len(replacement_refresh_token) <= 4096
                or re.fullmatch(r"[A-Za-z0-9._~+/=-]+", replacement_refresh_token) is None
            ):
                return None
            if not store.rotate_discord_refresh_token(
                discord_user_id, previous_refresh_token, replacement_refresh_token
            ):
                return None
            if (
                not isinstance(access_token, str)
                or len(access_token) > 4096
                or re.fullmatch(r"[A-Za-z0-9._~+/=-]+", access_token) is None
                or isinstance(expires_in, bool)
                or not isinstance(expires_in, (int, float))
                or not math.isfinite(expires_in)
                or not 0 < expires_in <= 86400
            ):
                return None
            identity_response = requests_module.get(
                "https://discord.com/api/users/@me",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
                allow_redirects=False,
            )
            if identity_response.status_code != 200:
                return None
            user_data = identity_response.json()
            if not isinstance(user_data, dict) or str(user_data.get("id", "")) != str(discord_user_id):
                # The refreshed credential did not resolve to the linked Discord
                # identity. Remove the mapping rather than keep a mismatched link.
                store.unlink_google_account_if_refresh_token_matches(
                    discord_user_id, replacement_refresh_token
                )
                return None
            return {
                "access_token": access_token,
                "expires_in": min(float(expires_in), 86400),
                "user": user_data,
            }
        except Exception:
            return None

    def account_create_pending_google_link(self, discord_user_id: str, state: str, nonce: str, code_verifier: str, discord_refresh_token: str, expires_in: int = 600) -> str:
        return self._get_account_link_store().create_pending_google_link(
            discord_user_id, state, nonce, code_verifier, discord_refresh_token, expires_in
        )

    def account_pending_google_nonce_digest(self, state: str) -> Optional[str]:
        return self._get_account_link_store().get_pending_google_nonce_digest(state)

    def account_pending_google_discord_user_id(self, state: str) -> Optional[str]:
        return self._get_account_link_store().get_pending_google_discord_user_id(state)

    def account_pending_google_code_verifier(self, state: str) -> Optional[str]:
        return self._get_account_link_store().get_pending_google_code_verifier(state)

    def account_complete_pending_google_link(self, state: str, google_issuer: str, google_subject: str) -> Optional[str]:
        return self._get_account_link_store().complete_pending_google_link(
            state, google_issuer, google_subject
        )

    def account_link_google(self, discord_user_id: str, google_issuer: str, google_subject: str, discord_refresh_token: str) -> None:
        self._get_account_link_store().link_google_account(
            discord_user_id, google_issuer, google_subject, discord_refresh_token
        )

    def account_google_link_status(self, discord_user_id: str) -> Dict[str, object]:
        return self._get_account_link_store().get_google_link_status(discord_user_id)

    def account_resolve_google_identity(self, google_issuer: str, google_subject: str) -> Optional[str]:
        return self._get_account_link_store().find_discord_user_id(google_issuer, google_subject)

    def account_rotate_discord_refresh_token(self, discord_user_id: str, previous_token: str, replacement_token: str) -> bool:
        return self._get_account_link_store().rotate_discord_refresh_token(
            discord_user_id, previous_token, replacement_token
        )

    def account_unlink_google_for_discord_user(self, discord_user_id: str) -> bool:
        return self._get_account_link_store().unlink_google_account_by_discord_user_id(
            discord_user_id
        )

    def account_unlink_google(self, discord_user_id: str, google_issuer: str, google_subject: str) -> bool:
        return self._get_account_link_store().unlink_google_account(
            discord_user_id, google_issuer, google_subject
        )

    def dashboard_presence_ping(self, guild_id: str, user_id: str, name: str) -> None:
        now = time.time()
        entries = self._dashboard_presence.setdefault(str(guild_id), {})
        expired = [key for key, (_, last_seen) in entries.items() if now - last_seen >= self.PRESENCE_TTL_SECONDS]
        for key in expired:
            entries.pop(key, None)
        entries[str(user_id)] = (str(name), now)

    def dashboard_presence_viewers(self, guild_id: str) -> List[str]:
        now = time.time()
        guild_id = str(guild_id)
        entries = self._dashboard_presence.get(guild_id, {})
        expired = [key for key, (_, last_seen) in entries.items() if now - last_seen >= self.PRESENCE_TTL_SECONDS]
        for key in expired:
            entries.pop(key, None)
        if not entries:
            self._dashboard_presence.pop(guild_id, None)
        return [name for name, _ in entries.values()]

    def is_guild_owner(self, guild_id: str, user_id: str) -> bool:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False
        guild = bot.get_guild(int(guild_id))
        return bool(guild is not None and str(guild.owner_id) == str(user_id))

    def is_guild_admin(self, guild_id: str, user_id: str) -> bool:
        """Confirm owner or Administrator access using the current Discord cache."""
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False
        try:
            guild = bot.get_guild(int(guild_id))
            if guild is None:
                return False
            if str(guild.owner_id) == str(user_id):
                return True
            member = guild.get_member(int(user_id))
            return bool(member is not None and member.guild_permissions.administrator)
        except (AttributeError, TypeError, ValueError):
            return False

    def available_guild_ids(self, candidate_ids: List[str]) -> List[str]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return []
        available = {str(guild.id) for guild in bot.guilds}
        return [guild_id for guild_id in candidate_ids if guild_id in available]

    def api_guild_id_candidates(self) -> List[str]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return []
        return [str(guild.id) for guild in bot.guilds]

    def api_authenticate_key(self, provided_key: str, guild_id: str = None) -> Optional[str]:
        if (not isinstance(provided_key, str) or not provided_key.isascii()
            or not 0 < len(provided_key) <= 512):
            return None
        candidates = [str(guild_id)] if guild_id is not None else self.api_guild_id_candidates()
        for candidate in candidates:
            expected = get_config(candidate).get("api_key")
            if (isinstance(expected, str) and expected.isascii() and 0 < len(expected) <= 512
                and secrets.compare_digest(provided_key, expected)):
                return candidate
        return None

    def guild_presence(self, guild_id: str) -> Dict[str, bool]:
        bot = core.bot
        bot_ready = bool(bot is not None and bot.is_ready())
        guild_present = bool(bot_ready and bot.get_guild(int(guild_id)) is not None)
        return {"bot_ready": bot_ready, "guild_present": guild_present}

    def guild_name(self, guild_id: str) -> str:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return "the server"
        guild = bot.get_guild(int(guild_id))
        return guild.name if guild is not None else "the server"

    def api_health_snapshot(self, guild_id: str = None) -> Dict[str, object]:
        bot = core.bot
        online = bool(bot is not None and bot.is_ready())
        locked_guilds = getattr(bot, "locked_guilds", set()) if bot is not None else set()
        if guild_id:
            return {
                "online": online,
                "locked": int(guild_id) in locked_guilds,
                "guild_count": 1,
            }
        return {
            "online": online,
            "locked": bool(locked_guilds),
            "guild_count": len(bot.guilds) if online else 0,
        }

    def api_guild_list_snapshot(self, guild_id: str = None) -> Optional[List[Dict[str, object]]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None

        def serialize(guild):
            return {
                "id": str(guild.id),
                "name": guild.name,
                "member_count": guild.member_count,
                "icon_url": str(guild.icon.url) if guild.icon else None,
            }

        if guild_id:
            guild = bot.get_guild(int(guild_id))
            return [serialize(guild)] if guild is not None else []
        return [serialize(guild) for guild in bot.guilds]

    def api_text_channels_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return []
        return [{"id": str(channel.id), "name": channel.name} for channel in guild.text_channels]

    def api_roles_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return []
        return [{"id": str(role.id), "name": role.name} for role in guild.roles if not role.is_default()]

    def dashboard_settings_snapshot(self, guild_id: str) -> Optional[Dict[str, object]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return None
        return {
            "id": str(guild.id),
            "name": guild.name,
            "owner_id": str(guild.owner_id),
            "text_channels": [
                {"id": str(channel.id), "name": channel.name}
                for channel in guild.text_channels
            ],
            "voice_channels": [
                {"id": str(channel.id), "name": channel.name}
                for channel in guild.voice_channels
            ],
            "roles": [
                {
                    "id": str(role.id), "name": role.name,
                    "safe_for_assignment": is_safe_self_service_role(role, guild.me),
                }
                for role in guild.roles if not role.is_default()
            ],
        }

    def dashboard_roles_snapshot(self, guild_id: str) -> Optional[List[Dict[str, str]]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return None
        return [{"id": str(role.id), "name": role.name} for role in guild.roles]

    def api_handle_github_release(self, delivery_id: str, release: Dict[str, object]) -> str:
        db = core.db
        bot = core.bot
        if db is None or bot is None or not bot.is_ready():
            return "unavailable"
        from pymongo.errors import DuplicateKeyError

        deliveries = db["github_webhook_deliveries"]
        # Claim the delivery before sending. A read-then-send-then-insert sequence
        # lets concurrent GitHub retries both pass the read and post duplicates.
        claimed_at = datetime.datetime.now(datetime.timezone.utc)
        try:
            deliveries.insert_one({
                "_id": delivery_id,
                "status": "processing",
                "claimed_at": claimed_at,
            })
        except DuplicateKeyError:
            try:
                existing = deliveries.find_one({"_id": delivery_id})
                if not isinstance(existing, dict):
                    return "delivery_failed"
                if existing.get("status") == "processing":
                    # Never steal an in-flight claim based only on its age: a slow
                    # Discord/API operation could still complete and emit a duplicate.
                    return "delivery_failed"
                return "duplicate"
            except Exception:
                return "delivery_failed"
        except Exception:
            return "delivery_failed"

        def release_claim():
            try:
                deliveries.delete_one({"_id": delivery_id, "status": "processing"})
            except Exception:
                # Keep the claim if storage is unavailable; this is safer than
                # allowing a retry to send the same release twice.
                pass

        cog = bot.get_cog("GitHubUpdates")
        if cog is None:
            release_claim()
            return "handler_unavailable"
        try:
            sent = run_coroutine(cog.handle_webhook_release(release))
        except Exception:
            # The handler may have sent the Discord message before a later
            # persistence/API operation failed. The outcome is ambiguous, so
            # retain the processing claim rather than risk a duplicate post.
            return "delivery_failed"
        if not sent:
            release_claim()
            return "ignored"
        try:
            result = deliveries.update_one(
                {"_id": delivery_id, "status": "processing"},
                {"$set": {"status": "sent"}},
            )
            if result.matched_count != 1:
                # The Discord announcement was sent, but the durable claim did
                # not transition. Keep the claim state fail-closed and report it.
                return "record_failed"
        except Exception:
            # The release is already announced and the processing claim remains,
            # so retries cannot emit a duplicate Discord message.
            return "record_failed"
        return "sent"

    def dashboard_overview_snapshot(self, guild_id: str, ticket_category_id: str = None) -> Optional[Dict[str, object]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return None
        permission_names = ("administrator", "manage_guild", "ban_members", "kick_members", "manage_roles")
        roles = [{
            "id": str(role.id),
            "name": role.name,
            "permissions": {
                name: bool(getattr(role.permissions, name, False))
                for name in permission_names
            },
            "safe_for_autorole": is_safe_self_service_role(role, guild.me),
        } for role in guild.roles if not role.is_default()]
        open_tickets = []
        if ticket_category_id and str(ticket_category_id).isdigit():
            category = guild.get_channel(int(ticket_category_id))
            if isinstance(category, discord.CategoryChannel):
                open_tickets = [
                    {"id": str(channel.id), "name": channel.name}
                    for channel in category.text_channels
                ]
        return {
            "id": str(guild.id),
            "name": guild.name,
            "owner_id": str(guild.owner_id),
            "text_channels": [
                {"id": str(channel.id), "name": channel.name}
                for channel in guild.text_channels
            ],
            "roles": roles,
            "role_names": {str(role.id): role.name for role in guild.roles},
            "open_tickets": open_tickets,
        }

    def api_members_snapshot(self, guild_id: str) -> Optional[List[Dict[str, object]]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return []
        return [{
            "id": str(member.id),
            "name": member.display_name,
            "username": str(member),
            "avatar_url": member.display_avatar.url,
            "is_muted": member.is_timed_out(),
        } for member in guild.members if not member.bot]

    def set_guild_locked(self, guild_id: str, locked: bool) -> bool:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False
        locked_guilds = getattr(bot, "locked_guilds", None)
        if locked_guilds is None:
            return False
        try:
            normalized_guild_id = int(guild_id)
            if normalized_guild_id <= 0:
                return False
            if locked:
                # Apply the runtime guard immediately; a storage failure must not
                # silently undo a dashboard lock for the current process.
                locked_guilds.add(normalized_guild_id)
                add_locked_guild_id(normalized_guild_id)
            else:
                # Do not release the runtime guard unless durable state is cleared.
                remove_locked_guild_id(normalized_guild_id)
                locked_guilds.discard(normalized_guild_id)
        except Exception:
            return False
        return True

    def api_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        return get_config(guild_id)


    def dashboard_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        """Project dashboard settings onto an explicit, bounded, secret-free DTO."""
        allowed = {
            "guild_id", "logs_channel", "autorole", "language", "tickets_enabled",
            "ticket_category_id", "appeal_channel_id", "boost_channel_id",
            "member_count_channel_id", "welcome_channel_id", "welcome_banner_enabled",
            "verification_enabled", "verified_role_id", "unverified_role_id",
            "quarantine_enabled", "quarantine_role_id", "quarantine_channel_id",
            "trap_channel_enabled", "trap_channel_id", "jtc_channel_id",
            "detailed_logs_enabled", "antinuke_enabled", "weekly_digest_enabled",
            "log_dashboard_actions", "anti_link_global_enabled",
            "anti_mention_spam_enabled", "anti_media_flood_enabled",
            "auto_slowmode_enabled", "anti_doxx_enabled", "raid_pattern_alert_enabled",
            "automod_spam_count", "automod_spam_window", "automod_caps_ratio",
            "automod_raid_count", "automod_raid_window", "mention_spam_threshold",
            "media_flood_count", "media_flood_window", "auto_slowmode_threshold",
            "auto_slowmode_window", "auto_slowmode_seconds",
            "auto_slowmode_duration_minutes", "warn_escalation_enabled",
            "warn_mute_threshold", "warn_mute_minutes", "warn_kick_threshold",
            "min_account_age_days", "antinuke_threshold",
            "quarantine_suspicion_days", "quarantine_hold_minutes", "remindme_enabled",
            "serverinfo_visual_enabled", "banned_words", "banned_domains",
            "command_roles", "command_templates",
        }
        source = get_config(guild_id)
        result = {key: source[key] for key in allowed if key in source}
        for key in ("banned_words", "banned_domains"):
            if key in result:
                value = result[key]
                if (not isinstance(value, list) or len(value) > 1000
                    or any(not isinstance(item, str) or len(item) > 253 for item in value)):
                    result.pop(key)
        for key in ("command_roles", "command_templates"):
            if key in result:
                value = result[key]
                valid = (
                    isinstance(value, dict) and len(value) <= 100
                    and all(
                        isinstance(name, str) and 0 < len(name) <= 100
                        and isinstance(items, list) and len(items) <= 100
                        and all(
                            (isinstance(item, str) and len(item) <= 100)
                            or (key == "command_roles" and type(item) is int and 0 < item < 2**64)
                            for item in items
                        )
                        for name, items in value.items()
                    )
                )
                if not valid:
                    result.pop(key)
        for key, value in list(result.items()):
            if key in {
                "guild_id", "banned_words", "banned_domains", "command_roles", "command_templates",
            }:
                continue
            if value is not None and type(value) not in {bool, int, float, str}:
                result.pop(key)
            elif isinstance(value, str) and len(value) > 4096:
                result.pop(key)
        if result.get("guild_id") != str(guild_id):
            result["guild_id"] = str(guild_id)
        return result

    def api_rest_config_snapshot(self, guild_id: str) -> Dict[str, object]:
        """Project the legacy config document onto a bounded legacy API schema."""
        allowed_fields = {
            "guild_id", "logs_channel", "autorole", "allowed_roles",
            "automod_exempt_role_ids", "command_roles", "command_templates",
            "language", "log_dashboard_actions", "log_webhook_channel_id",
            "tickets_enabled", "ticket_category_id", "ticket_support_role_id",
            "ticket_archive_category_id", "ticket_panels", "appeal_channel_id",
            "boost_channel_id", "detailed_logs_enabled", "banned_words",
            "antinuke_enabled", "antinuke_threshold", "weekly_digest_enabled",
            "last_digest_sent_at", "member_count_channel_id", "min_account_age_days",
            "banned_domains", "anti_link_global_enabled", "welcome_channel_id",
            "welcome_banner_enabled", "verification_enabled", "verified_role_id",
            "verification_autorole_id", "unverified_role_id", "quarantine_enabled",
            "quarantine_role_id", "quarantine_channel_id", "quarantine_hold_minutes",
            "quarantine_suspicion_days", "anti_mention_spam_enabled",
            "mention_spam_threshold", "anti_media_flood_enabled", "media_flood_count",
            "media_flood_window", "auto_slowmode_enabled", "auto_slowmode_threshold",
            "auto_slowmode_window", "auto_slowmode_seconds",
            "auto_slowmode_duration_minutes", "anti_doxx_enabled",
            "serverinfo_visual_enabled", "trap_channel_enabled", "trap_channel_id",
            "automod_spam_count", "automod_spam_window", "automod_caps_ratio",
            "automod_raid_count", "automod_raid_window", "warn_escalation_enabled",
            "warn_mute_threshold", "warn_mute_minutes", "warn_kick_threshold",
            "jtc_channel_id", "jtc_category_id", "pending_role_menu_items",
        }
        config = get_config(guild_id)
        return {key: config[key] for key in allowed_fields if key in config}

    def api_faq_snapshot(self, guild_id: str) -> Optional[Dict[str, object]]:
        return get_faq(guild_id)

    def api_faq_add_entry(self, guild_id: str, entry: Dict[str, object]) -> None:
        add_faq_entry(guild_id, entry)

    def api_faq_remove_entry(self, guild_id: str, entry_id: str) -> bool:
        return remove_faq_entry(guild_id, entry_id)

    def api_faq_set_enabled(self, guild_id: str, enabled: bool) -> None:
        set_faq_enabled(guild_id, enabled)

    def api_audit_snapshot(self, guild_id: str, limit: int = 20) -> List[Dict[str, object]]:
        return get_audit_log(guild_id, limit=limit)

    def api_sanction_cases_snapshot(self, guild_id: str, filter_type: str = "", limit: int = 50) -> List[Dict[str, object]]:
        return get_sanction_cases(guild_id, filter_type, limit)

    def api_record_audit(self, guild_id: str, actor_id: str, actor_name: str, action: str, details: str = "") -> None:
        record_audit(guild_id, actor_id, actor_name, action, details)

    def dashboard_record_audit(self, guild_id: str, actor_id: str, actor_name: str, action: str, details: str = "") -> None:
        self.api_record_audit(guild_id, actor_id, actor_name, action, details)

    def api_member_warnings(self, guild_id: str, user_id: str) -> int:
        return get_warns(guild_id, user_id)

    def api_warnlist_snapshot(self, guild_id: str) -> List[Dict[str, object]]:
        return get_warnlist(guild_id, limit=1000)

    def api_submitted_appeals(self, guild_id: str) -> List[Dict[str, object]]:
        return get_submitted_appeals(guild_id)

    def dashboard_submitted_appeals_snapshot(self, guild_id: str, limit: int = 100) -> List[Dict[str, object]]:
        fields = ("case_id", "sanction_type", "user_name", "user_id", "ban_reason", "appeal_text", "submitted_at")
        return [
            {key: appeal[key] for key in fields}
            for appeal in get_submitted_appeals(guild_id, limit)
            if all(key in appeal for key in fields)
        ]

    def api_get_appeal(self, token: str) -> Optional[Dict[str, object]]:
        return get_ban_appeal(token)
    def public_appeal_form_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Project the public appeal form fields only; reject malformed source records."""
        if (
            not isinstance(token, str) or not token.isascii()
            or not 1 <= len(token) <= 256
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in token)
        ):
            raise ValueError("Invalid public appeal form token")
        appeal = get_ban_appeal(token)
        if appeal is None:
            return None
        if not isinstance(appeal, dict):
            raise ValueError("Malformed public appeal form record")
        guild_id = appeal.get("guild_id")
        case_id = appeal.get("case_id")
        status = appeal.get("status")
        ban_reason = appeal.get("ban_reason", "")
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 1 <= int(guild_id) <= (2**64 - 1)
            or type(case_id) is not int or not 1 <= case_id <= (2**63 - 1)
            or not isinstance(status, str)
            or status not in {"pending", "submitted", "processing", "accepted", "denied"}
            or not isinstance(ban_reason, str) or len(ban_reason) > 1000
        ):
            # Keep malformed stored records distinct from an unknown token:
            # the signed dispatch maps this exception to a controlled 503.
            raise ValueError("Malformed public appeal form record")
        return {"guild_id": guild_id, "case_id": case_id, "status": status, "ban_reason": ban_reason}


    def api_appeal_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Project an appeal onto the fields required by remote decision flows."""
        appeal = get_ban_appeal(token)
        if not isinstance(appeal, dict):
            return None
        guild_id = appeal.get("guild_id")
        user_id = appeal.get("user_id")
        case_id = appeal.get("case_id")
        sanction_type = appeal.get("sanction_type")
        status = appeal.get("status")
        if (
            not isinstance(guild_id, str) or not guild_id.isdecimal()
            or not 1 <= len(guild_id) <= 20 or int(guild_id) <= 0
            or not isinstance(user_id, str) or not user_id.isdecimal()
            or not 1 <= len(user_id) <= 20 or int(user_id) <= 0
            or type(case_id) is not int or not 1 <= case_id <= (2**63 - 1)
            or not isinstance(sanction_type, str)
            or not 1 <= len(sanction_type) <= 32
            or not isinstance(status, str)
            or status not in {"pending", "submitted", "processing", "accepted", "denied"}
        ):
            return None
        return {
            "guild_id": guild_id,
            "case_id": case_id,
            "sanction_type": sanction_type,
            "user_id": user_id,
            "status": status,
        }

    def api_claim_appeal(self, guild_id: str, token: str) -> bool:
        return claim_sanction_appeal(guild_id, token)

    def api_release_appeal_claim(self, guild_id: str, token: str) -> None:
        release_sanction_appeal_claim(guild_id, token)

    def api_resolve_appeal(self, guild_id: str, token: str, status: str) -> bool:
        return resolve_sanction_appeal(guild_id, token, status)

    def api_claim_appeal_by_case(self, guild_id: str, case_id: int) -> bool:
        return claim_sanction_appeal_by_case(guild_id, case_id)

    def api_release_appeal_claim_by_case(self, guild_id: str, case_id: int) -> bool:
        return release_sanction_appeal_claim_by_case(guild_id, case_id)

    def api_resolve_appeal_by_case(self, guild_id: str, case_id: int, status: str) -> bool:
        return resolve_sanction_appeal_by_case(guild_id, case_id, status)

    @staticmethod
    def _validate_dashboard_command_role_args(guild_id: str, command: str, role_id: int) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(command, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", command) is None
            or type(role_id) is not int
            or not 0 < role_id <= (2**64 - 1)
        ):
            raise ValueError("Invalid dashboard command-role arguments")

    def dashboard_add_command_role(self, guild_id: str, command: str, role_id: int) -> None:
        self._validate_dashboard_command_role_args(guild_id, command, role_id)
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError("Discord guild is unavailable")
        if role_id == int(guild_id) or guild.get_role(role_id) is None:
            raise ValueError("Dashboard role does not belong to this guild")
        add_command_role(guild_id, command, role_id)

    def dashboard_remove_command_role(self, guild_id: str, command: str, role_id: int) -> None:
        self._validate_dashboard_command_role_args(guild_id, command, role_id)
        remove_command_role(guild_id, command, role_id)

    def dashboard_set_automod_exempt_roles(self, guild_id: str, role_ids: List[int]) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(role_ids, list)
            or len(role_ids) > 500
            or any(type(role_id) is not int or not 0 < role_id <= (2**64 - 1) for role_id in role_ids)
            or len(set(role_ids)) != len(role_ids)
        ):
            raise ValueError("Invalid AutoMod exemption role arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError("Discord guild is unavailable")
        guild_role_ids = {role.id for role in guild.roles}
        if any(role_id not in guild_role_ids for role_id in role_ids):
            raise ValueError("AutoMod exemption role does not belong to this guild")
        update_config_fields(guild_id, {"allowed_roles": list(role_ids)})

    def dashboard_set_feature_toggles(self, guild_id: str, updates: Dict[str, bool]) -> None:
        allowed_keys = {meta["config_key"] for meta in FEATURE_TOGGLES.values()}
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(updates, dict)
            or not updates
            or len(updates) > len(allowed_keys)
            or not set(updates).issubset(allowed_keys)
            or any(type(value) is not bool for value in updates.values())
        ):
            raise ValueError("Invalid dashboard feature toggle arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        if bot.get_guild(int(guild_id)) is None:
            raise RuntimeError("Discord guild is unavailable")
        update_config_fields(guild_id, dict(updates))

    def dashboard_set_autorole(self, guild_id: str, role_id: Optional[int]) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or (role_id is not None and (
                type(role_id) is not int or not 0 < role_id <= (2**64 - 1)
            ))
        ):
            raise ValueError("Invalid dashboard autorole arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError("Discord guild is unavailable")
        if role_id is not None:
            role = guild.get_role(role_id)
            if role is None or not is_safe_self_service_role(role, guild.me):
                raise ValueError("Dashboard autorole is not safe for automatic assignment")
        update_config_fields(guild_id, {"autorole": role_id})

    def dashboard_set_logs_channel(self, guild_id: str, channel_id: int) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or type(channel_id) is not int
            or not 0 < channel_id <= (2**64 - 1)
        ):
            raise ValueError("Invalid dashboard logs channel arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError("Discord guild is unavailable")
        channel = next((item for item in guild.text_channels if item.id == channel_id), None)
        if channel is None or not isinstance(channel.name, str) or not 1 <= len(channel.name) <= 100:
            raise ValueError("Dashboard logs channel does not belong to this guild")
        update_config_fields(guild_id, {"logs_channel": channel.name})

    def dashboard_set_language(self, guild_id: str, language: str) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(language, str)
            or language not in TRANSLATIONS
        ):
            raise ValueError("Invalid dashboard language arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        if bot.get_guild(int(guild_id)) is None:
            raise RuntimeError("Discord guild is unavailable")
        update_config_fields(guild_id, {"language": language})

    def dashboard_update_numeric_settings(self, guild_id: str, updates: Dict[str, object]) -> None:
        bounds = {
            "automod_spam_count": (1, 1000), "automod_spam_window": (1, 3600),
            "automod_caps_ratio": (0.1, 1.0), "automod_raid_count": (2, 1000),
            "automod_raid_window": (2, 3600), "mention_spam_threshold": (2, 100),
            "media_flood_count": (2, 100), "media_flood_window": (2, 3600),
            "auto_slowmode_threshold": (3, 1000), "auto_slowmode_window": (2, 3600),
            "auto_slowmode_seconds": (1, 21600), "auto_slowmode_duration_minutes": (1, 10080),
            "warn_mute_threshold": (1, 100), "warn_mute_minutes": (1, 40320),
            "warn_kick_threshold": (2, 200), "min_account_age_days": (0, 365),
            "antinuke_threshold": (2, 20), "quarantine_suspicion_days": (1, 365),
            "quarantine_hold_minutes": (1, 1440),
        }
        boolean_keys = {"warn_escalation_enabled"}
        if (
            not isinstance(guild_id, str) or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(updates, dict) or not updates
            or len(updates) > len(bounds) + len(boolean_keys)
            or not set(updates).issubset(set(bounds) | boolean_keys)
        ):
            raise ValueError("Invalid dashboard numeric settings arguments")
        for key, value in updates.items():
            if key in boolean_keys:
                if type(value) is not bool:
                    raise ValueError("Invalid dashboard numeric settings arguments")
                continue
            minimum, maximum = bounds[key]
            if key == "automod_caps_ratio":
                if type(value) not in {int, float} or not minimum <= value <= maximum:
                    raise ValueError("Invalid dashboard numeric settings arguments")
            elif type(value) is not int or not minimum <= value <= maximum:
                raise ValueError("Invalid dashboard numeric settings arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        if bot.get_guild(int(guild_id)) is None:
            raise RuntimeError("Discord guild is unavailable")
        update_config_fields(guild_id, dict(updates))

    def dashboard_update_resource_settings(self, guild_id: str, updates: Dict[str, object]) -> None:
        text_channel_keys = {
            "welcome_channel_id", "appeal_channel_id", "boost_channel_id",
            "trap_channel_id", "quarantine_channel_id",
        }
        voice_channel_keys = {"member_count_channel_id", "jtc_channel_id"}
        role_keys = {"quarantine_role_id", "verified_role_id", "unverified_role_id"}
        allowed_keys = text_channel_keys | voice_channel_keys | role_keys
        if (
            not isinstance(guild_id, str) or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(updates, dict) or not updates
            or len(updates) > len(allowed_keys)
            or not set(updates).issubset(allowed_keys)
            or any(value is not None and (type(value) is not int or not 0 < value <= (2**64 - 1)) for value in updates.values())
        ):
            raise ValueError("Invalid dashboard resource settings arguments")
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError("Discord guild is unavailable")
        text_channel_ids = {channel.id for channel in guild.text_channels}
        voice_channel_ids = {channel.id for channel in guild.voice_channels}
        for key, value in updates.items():
            if value is None:
                continue
            if key in text_channel_keys and value not in text_channel_ids:
                raise ValueError("Dashboard text channel does not belong to this guild")
            if key in voice_channel_keys and value not in voice_channel_ids:
                raise ValueError("Dashboard voice channel does not belong to this guild")
            if key in role_keys:
                role = guild.get_role(value)
                if role is None or not is_safe_self_service_role(role, guild.me):
                    raise ValueError("Dashboard role is not safe for bot assignment")
        if "verified_role_id" in updates or "unverified_role_id" in updates:
            config = get_config(guild_id)
            verified = updates.get("verified_role_id", config.get("verified_role_id"))
            unverified = updates.get("unverified_role_id", config.get("unverified_role_id"))
            if verified is not None and unverified is not None and str(verified) == str(unverified):
                raise ValueError("Verification roles must be different")
        update_config_fields(guild_id, dict(updates))

    def dashboard_set_moderation_lists(
        self, guild_id: str, banned_words: Optional[List[str]], banned_domains: Optional[List[str]]
    ) -> None:
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or (banned_words is None and banned_domains is None)
        ):
            raise ValueError("Invalid dashboard moderation-list arguments")
        updates = {}
        for key, values, normalizer, maximum, max_length in (
            ("banned_words", banned_words, utils.normalize_banned_word, 1000, 100),
            ("banned_domains", banned_domains, utils.normalize_domain, 500, 253),
        ):
            if values is None:
                continue
            if (
                not isinstance(values, list)
                or len(values) > maximum
                or any(
                    not isinstance(item, str)
                    or not item
                    or len(item) > max_length
                    or normalizer(item) != item
                    for item in values
                )
                or len(set(values)) != len(values)
                or values != sorted(values)
            ):
                raise ValueError("Invalid dashboard moderation-list arguments")
            updates[key] = list(values)
        bot = core.bot
        if bot is None or not bot.is_ready():
            raise RuntimeError("Discord bot is unavailable")
        if bot.get_guild(int(guild_id)) is None:
            raise RuntimeError("Discord guild is unavailable")
        update_config_fields(guild_id, updates)

    def dashboard_sanction_stats_snapshot(self, guild_id: str, days: int = 30) -> List[object]:
        return get_sanction_stats(guild_id, days=days)

    def dashboard_sanction_types_snapshot(self, guild_id: str) -> List[str]:
        return get_sanction_types(guild_id)

    def dashboard_audit_export_records(self, guild_id: str) -> List[Dict[str, object]]:
        return _get_audit_records(guild_id, limit=500)

    def public_get_killswitch_token(self, token: str) -> Optional[Dict[str, object]]:
        return get_killswitch_token(token)

    def public_increment_killswitch_attempts(self, token: str) -> Optional[int]:
        return increment_killswitch_attempts(token)

    def public_mark_killswitch_token_used(self, token: str) -> bool:
        return mark_killswitch_token_used(token)

    def public_global_lock_state(self) -> bool:
        return get_global_lock()

    def public_set_global_lock(self, locked: bool) -> None:
        set_global_lock(locked)

    def public_submit_ban_appeal(self, token: str, appeal_text: str, submitted_at) -> bool:
        return submit_ban_appeal(token, appeal_text, submitted_at)

    def public_submit_appeal(self, token: str, appeal_text: str, submitted_at) -> Optional[Dict[str, object]]:
        """Submit from the authoritative bot-host record and notify only once."""
        if (
            not isinstance(token, str) or not token.isascii()
            or not 1 <= len(token) <= 256
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in token)
        ):
            raise ValueError("Invalid public appeal submission token")
        if not isinstance(appeal_text, str):
            raise ValueError("Invalid public appeal text")
        appeal_text = appeal_text.strip()
        if not appeal_text or len(appeal_text) > 1000:
            raise ValueError("Invalid public appeal text")
        if (
            not isinstance(submitted_at, datetime.datetime)
            or submitted_at.tzinfo is None
            or submitted_at.utcoffset() != datetime.timedelta(0)
        ):
            raise ValueError("Invalid public appeal submission timestamp")

        appeal = get_ban_appeal(token)
        if appeal is None:
            return None
        if not isinstance(appeal, dict):
            raise ValueError("Malformed public appeal record")
        guild_id = appeal.get("guild_id")
        case_id = appeal.get("case_id")
        user_id = appeal.get("user_id")
        user_name = appeal.get("user_name")
        ban_reason = appeal.get("ban_reason", "")
        sanction_type = appeal.get("sanction_type", "ban")
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 1 <= int(guild_id) <= (2**64 - 1)
            or type(case_id) is not int or not 1 <= case_id <= (2**63 - 1)
            or not isinstance(user_id, str)
            or re.fullmatch(r"[0-9]{1,20}", user_id) is None
            or not isinstance(user_name, str) or not 1 <= len(user_name) <= 100
            or not isinstance(ban_reason, str) or len(ban_reason) > 1000
            or not isinstance(sanction_type, str) or not 1 <= len(sanction_type) <= 32
        ):
            raise ValueError("Malformed public appeal record")

        if appeal.get("status") != "pending":
            return {"submitted": False, "case_id": case_id}
        if not submit_ban_appeal(token, appeal_text, submitted_at):
            return {"submitted": False, "case_id": case_id}

        bot = core.bot
        if bot is not None and bot.is_ready():
            guild = bot.get_guild(int(guild_id))
            if guild is not None:
                try:
                    run_coroutine(post_appeal_for_review(guild, appeal, appeal_text))
                except Exception as exc:
                    # Notification is best-effort; never expose provider details.
                    print(
                        f"[APPEAL] Review notification failed ({type(exc).__name__})",
                        flush=True,
                    )
        return {"submitted": True, "case_id": case_id}

    def verify_get_valid_challenge(self, token: str) -> Optional[Dict[str, object]]:
        return get_valid_challenge(token)

    def verify_challenge_form_snapshot(self, token: str) -> Optional[Dict[str, object]]:
        """Project a live challenge onto the public form's minimal read-only fields."""
        if (
            not isinstance(token, str) or not token.isascii()
            or not 1 <= len(token) <= 256
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in token)
        ):
            raise ValueError("Invalid verification form token")
        doc = get_valid_challenge(token)
        if doc is None:
            return None
        guild_id = doc.get("guild_id")
        attempts = doc.get("attempts", 0)
        max_attempts = doc.get("max_attempts", MAX_ATTEMPTS)
        if (
            not isinstance(guild_id, str)
            or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 1 <= int(guild_id) <= (2**64 - 1)
            or type(attempts) is not int or not 0 <= attempts <= 10
            or type(max_attempts) is not int or not 1 <= max_attempts <= 10
        ):
            raise ValueError("Malformed verification challenge")
        return {"guild_id": guild_id, "attempts_left": max(0, max_attempts - attempts)}

    def verify_record_failed_attempt(self, token: str) -> int:
        return record_failed_attempt(token)

    def verify_mark_used(self, token: str) -> bool:
        return mark_used(token)

    def verify_complete(self, token: str) -> Optional[Dict[str, object]]:
        """Consume a live challenge and derive guild/member identity exclusively from its stored record."""
        if (
            not isinstance(token, str) or not token.isascii()
            or not 1 <= len(token) <= 256
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in token)
        ):
            raise ValueError("Invalid verification completion token")
        doc = get_valid_challenge(token)
        if doc is None or not mark_used(token):
            return None
        guild_id = doc.get("guild_id")
        user_id = doc.get("user_id")
        if (
            not isinstance(guild_id, str) or re.fullmatch(r"[0-9]{1,20}", guild_id) is None
            or not 0 < int(guild_id) <= (2**64 - 1)
            or not isinstance(user_id, str) or re.fullmatch(r"[0-9]{1,20}", user_id) is None
            or not 0 < int(user_id) <= (2**64 - 1)
        ):
            return {"granted": False, "error": "The verification link is invalid. Please request a new one."}
        granted, error = self.api_grant_verified(guild_id, user_id)
        if not granted:
            safe_error = error if isinstance(error, str) and 1 <= len(error) <= 500 else "Verification could not be completed."
            return {"granted": False, "error": safe_error}
        try:
            self.api_record_audit(
                guild_id, user_id, "Member (web verification)",
                "Verified via Cloudflare Turnstile",
            )
        except Exception as exc:
            print(f"[VERIFY] audit write failed ({type(exc).__name__})", flush=True)
        return {"granted": True, "error": None}

    def dashboard_public_templates_snapshot(self) -> List[Dict[str, object]]:
        """Project public templates into a bounded, metadata-only dashboard DTO."""
        documents = list_public_templates(limit=50)
        result = []
        for document in documents:
            if not isinstance(document, dict) or document.get("public") is not True:
                continue
            snapshot = document.get("snapshot")
            if not isinstance(snapshot, dict):
                snapshot = {}
            feature_toggles = snapshot.get("feature_toggles")
            command_roles = snapshot.get("command_roles_by_name")
            result.append({
                "code": str(document.get("code") or "")[:32],
                "name": str(document.get("name") or "Untitled template")[:100],
                "created_guild_name": str(document.get("created_guild_name") or "Unknown server")[:100],
                "created_at": document.get("created_at") if isinstance(document.get("created_at"), datetime.datetime) else datetime.datetime.min.replace(tzinfo=datetime.timezone.utc),
                "feature_toggle_count": len(feature_toggles) if isinstance(feature_toggles, (list, tuple, dict)) else 0,
                "command_role_count": len(command_roles) if isinstance(command_roles, (list, tuple, dict)) else 0,
            })
        return result

    def dashboard_template_snapshot(self, code: str) -> Optional[Dict[str, object]]:
        return get_public_template_by_code(code)

    def dashboard_apply_template_snapshot(self, guild_id: str, snapshot: Dict[str, object]) -> None:
        _apply_template_base_config(guild_id, snapshot)

    def api_guild_stats_snapshot(self, guild_id: str, ticket_category_id: str = None) -> Optional[Dict[str, object]]:
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return {}

        async def collect_counts():
            bans = [ban async for ban in guild.bans()]
            muted = [member for member in guild.members if member.is_timed_out()]
            return len(bans), len(muted)

        ban_count, muted_count = run_coroutine(collect_counts())
        open_tickets_count = 0
        if ticket_category_id:
            category = guild.get_channel(int(ticket_category_id))
            if isinstance(category, discord.CategoryChannel):
                open_tickets_count = len(category.text_channels)
        today_start = datetime.datetime.now(datetime.timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        warning_counts = get_dashboard_warning_counts(guild_id, today_start)
        warned_count = warning_counts["warned_count"]
        warns_today = warning_counts["warns_today"]
        activity_7d = [count for _, count in get_sanction_stats(guild_id, days=7)]
        return {
            "guild_id": str(guild.id),
            "name": guild.name,
            "member_count": guild.member_count,
            "ban_count": ban_count,
            "muted_count": muted_count,
            "open_tickets_count": open_tickets_count,
            "warned_count": warned_count,
            "warns_today": warns_today,
            "activity_7d": activity_7d,
            "locked": int(guild_id) in getattr(bot, "locked_guilds", set()),
        }

    def api_unmute_member(self, guild_id: str, user_id: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"

        async def unmute():
            member = guild.get_member(int(user_id))
            if member is None:
                return False, "Member not found"
            await member.timeout(None)
            try:
                await log_unmute(guild, member)
            except Exception as exc:
                print(f"[API] Failed to send unmute log ({type(exc).__name__})", flush=True)
            return True, None

        return run_coroutine(unmute())

    def api_broadcast(self, guild_id: str, channel_id: str, message: str, mention: str = "none"):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"
        channel = guild.get_channel(int(channel_id))
        if channel is None:
            return False, "Channel not found"

        if mention == "everyone":
            ping = "@everyone"
        elif mention == "here":
            ping = "@here"
        else:
            role = discord.utils.get(guild.roles, name=mention)
            ping = role.mention if role else None

        embed = discord.Embed(description=message, color=0x3399ff)
        embed.set_footer(text="📢 Sent from Nexus")

        async def send():
            await channel.send(content=ping, embed=embed)

        run_coroutine(send())
        return True, None

    def api_mute_member(self, guild_id: str, user_id: str, minutes: int, reason: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"

        async def mute():
            member = guild.get_member(int(user_id))
            if member is None:
                return False, "Member not found"
            if member.top_role >= guild.me.top_role:
                return False, "Role too high"
            duration = datetime.timedelta(minutes=minutes)
            await member.timeout(duration, reason=reason)
            try:
                log_sanction(guild_id, user_id, "mute", f"{reason} ({minutes} min)", "mobile_app")
            except Exception as exc:
                print(f"[API] Failed to persist mute sanction ({type(exc).__name__})", flush=True)
            try:
                await log_mute(guild, member, minutes, reason)
            except Exception as exc:
                print(f"[API] Failed to send mute log ({type(exc).__name__})", flush=True)
            return True, None

        return run_coroutine(mute())

    def api_ban_member(self, guild_id: str, user_id: str, reason: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"

        async def ban():
            member = guild.get_member(int(user_id))
            if member is None:
                return False, "Member not found"
            if member.top_role >= guild.me.top_role:
                return False, "Role too high"
            await member.ban(reason=reason)
            try:
                log_sanction(guild_id, user_id, "ban", reason, "mobile_app")
            except Exception as exc:
                print(f"[API] Failed to persist ban sanction ({type(exc).__name__})", flush=True)
            try:
                await log_ban(guild, member, reason)
            except Exception as exc:
                print(f"[API] Failed to send ban log ({type(exc).__name__})", flush=True)
            return True, None

        return run_coroutine(ban())

    def api_kick_member(self, guild_id: str, user_id: str, reason: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"

        async def kick():
            member = guild.get_member(int(user_id))
            if member is None:
                return False, "Member not found"
            if member.top_role >= guild.me.top_role:
                return False, "Role too high"
            await member.kick(reason=reason)
            try:
                log_sanction(guild_id, user_id, "kick", reason, "mobile_app")
            except Exception as exc:
                print(f"[API] Failed to persist kick sanction ({type(exc).__name__})", flush=True)
            try:
                await log_kick(guild, member, reason)
            except Exception as exc:
                print(f"[API] Failed to send kick log ({type(exc).__name__})", flush=True)
            return True, None

        return run_coroutine(kick())

    def api_warn_member(self, guild_id: str, user_id: str, reason: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return None
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"

        member = guild.get_member(int(user_id))
        if member is None:
            return False, "Member not found"
        count = get_warns(guild_id, user_id) + 1
        set_warns(guild_id, user_id, count)
        try:
            log_sanction(guild_id, user_id, "warn", reason, "mobile_app")
        except Exception as exc:
            print(f"[API] Failed to persist warn sanction ({type(exc).__name__})", flush=True)
        try:
            run_coroutine(log_warn(guild, member, reason, count))
        except Exception as exc:
            # The warning is already recorded; Discord logging is secondary.
            print(f"[API] Failed to send warn log ({type(exc).__name__})", flush=True)
        return True, count

    def api_unwarn_member(self, guild_id: str, user_id: str):
        count = get_warns(guild_id, user_id)
        if count <= 0:
            return False, "No warnings to remove"
        count -= 1
        set_warns(guild_id, user_id, count)

        bot = core.bot
        if bot is not None and bot.is_ready():
            guild = bot.get_guild(int(guild_id))
            member = guild.get_member(int(user_id)) if guild is not None else None
            if member is not None:
                try:
                    run_coroutine(log_unwarn(guild, member, count))
                except Exception as exc:
                    # Warning removal is already persisted; logging is secondary.
                    print(f"[API] Failed to send unwarn log ({type(exc).__name__})", flush=True)
        return True, count

    def api_accept_appeal(self, guild_id: str, user_id: str, sanction_type: str, case_id: int):
        if type(case_id) is not int or case_id <= 0:
            return False, "Invalid appeal case"
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False, "Bot not ready"
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"
        try:
            result = run_coroutine(reverse_sanction(guild, sanction_type, user_id, case_id))
        except Exception:
            return False, "Unable to resolve appeal"
        return True, result

    def api_notify_appeal_result(self, guild_id: str, user_id: str, case_id: str, accepted: bool, result=None):
        bot = core.bot
        guild_name = "the server"
        if bot is not None and bot.is_ready():
            guild = bot.get_guild(int(guild_id))
            if guild is not None:
                guild_name = guild.name
        try:
            run_coroutine(_dm_user_appeal_result(int(user_id), guild_name, case_id, accepted, result))
        except Exception as exc:
            print(f"[APPEAL] Failed to DM user ({type(exc).__name__})", flush=True)
        return True, None

    def api_grant_verified(self, guild_id: str, user_id: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False, "Bot not ready"
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"
        if int(guild_id) in getattr(bot, "locked_guilds", set()):
            return False, "Verification is temporarily paused while this server is protected against a raid."
        from security.verification import grant_verified
        return run_coroutine(grant_verified(guild, user_id))

    def api_log_dashboard_action(self, guild_id: str, actor_name: str, action: str, details: str = ""):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False, "Bot not ready"
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"
        coro = log_dashboard_action(guild, actor_name, action, details)
        if coro is not None:
            run_coroutine(coro)
        return True, None

    def api_post_appeal_for_review(self, guild_id: str, appeal: Dict[str, object], appeal_text: str):
        bot = core.bot
        if bot is None or not bot.is_ready():
            return False, "Bot not ready"
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False, "Guild not found"
        run_coroutine(post_appeal_for_review(guild, appeal, appeal_text))
        return True, None

    def notify_owner_bruteforce(self, ip: str):
        return run_coroutine(notify_owner_bruteforce(ip))

    def notify_owner_killswitch(self, locked: bool):
        return run_coroutine(notify_owner_killswitch(locked))

    def public_status_snapshot(self) -> Dict[str, object]:
        bot = core.bot
        online = bool(bot is not None and bot.is_ready())
        uptime = utils.format_uptime(time.time() - bot.start_time) if online and hasattr(bot, "start_time") else "unknown"
        latency = getattr(bot, "latency", float("nan")) if online else float("nan")
        latency_ms = round(latency * 1000) if isinstance(latency, (int, float)) and math.isfinite(latency) else "—"
        return {"online": online, "guild_count": len(bot.guilds) if online else 0, "latency_ms": latency_ms, "uptime": uptime}

    def health_snapshot(self) -> Dict[str, object]:
        bot = core.bot
        bot_ready = bool(bot is not None and bot.is_ready())

        mongo_ok = False
        try:
            if core.mongo is not None:
                core.mongo.admin.command("ping")
                mongo_ok = True
        except Exception:
            # Health remains a liveness response; dependency state is reported
            # in the payload rather than turning a transient outage into a 5xx.
            pass

        return {
            "status": "alive",
            "discord_gateway": "connected" if bot_ready else "disconnected",
            "mongodb": "connected" if mongo_ok else "unreachable",
            "guild_count": len(bot.guilds) if bot_ready else 0,
        }
