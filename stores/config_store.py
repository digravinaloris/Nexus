"""config_store -- configuration par serveur (collection `config`) et verrou global.

Extrait de main.py (étape 2a). N'importe JAMAIS main.py : les collections
viennent de `core.col`. main.py ré-importe ces noms, donc tout le code existant
(`get_config(...)`, `update_config(...)`) marche sans modification.
"""
from pymongo.errors import DuplicateKeyError

from nexus_runtime.core import col



def _upsert_config(guild_id, update):
    """Apply a guild config update safely when two workers create it together."""
    query = {"guild_id": str(guild_id)}
    try:
        return col.config.update_one(query, update, upsert=True)
    except DuplicateKeyError:
        # The unique guild index means another worker won the first insert.
        result = col.config.update_one(query, update, upsert=False)
        if result.matched_count == 0:
            raise
        return result


def get_config(guild_id):
    doc = col.config.find_one({"guild_id": str(guild_id)})
    if not doc:
        doc = {
            "guild_id": str(guild_id),
            "logs_channel": "logs",
            "autorole": None,
            "allowed_roles": [],
            "automod_exempt_role_ids": [],
            "command_roles": {},
            "command_templates": {},
            "language": None,
            "log_dashboard_actions": False,
            "log_webhook_url": None,
            "log_webhook_channel_id": None,
            "tickets_enabled": False,
            "ticket_category_id": None,
            "ticket_support_role_id": None,
            "ticket_archive_category_id": None,
            "ticket_panels": [],
            "appeal_channel_id": None,
            "boost_channel_id": None,
            "detailed_logs_enabled": False,
            "banned_words": [],
            "antinuke_enabled": False,
            "antinuke_threshold": 5,
            "weekly_digest_enabled": False,
            "last_digest_sent_at": None,
            "member_count_channel_id": None,
            "min_account_age_days": 0,
            "banned_domains": [],
            "anti_link_global_enabled": False,
            "welcome_channel_id": None,
            "welcome_banner_enabled": False,
            "verification_enabled": False,
            "verified_role_id": None,
            "verification_autorole_id": None,
            "unverified_role_id": None,
            "quarantine_enabled": False,
            "quarantine_role_id": None,
            "quarantine_channel_id": None,
            "quarantine_hold_minutes": 30,
            "quarantine_suspicion_days": 7,
            "anti_mention_spam_enabled": False,
            "mention_spam_threshold": 5,
            "anti_media_flood_enabled": False,
            "media_flood_count": 5,
            "media_flood_window": 10,
            "auto_slowmode_enabled": False,
            "auto_slowmode_threshold": 10,
            "auto_slowmode_window": 10,
            "auto_slowmode_seconds": 10,
            "auto_slowmode_duration_minutes": 5,
            "anti_doxx_enabled": False,
            "raid_pattern_alert_enabled": False,
            "remindme_enabled": True,
            "serverinfo_visual_enabled": False,
            "trap_channel_enabled": False,
            "trap_channel_id": None,
            "automod_spam_count": 10,
            "automod_spam_window": 5,
            "automod_caps_ratio": 0.7,
            "automod_raid_count": 5,
            "automod_raid_window": 10,
            "warn_escalation_enabled": False,
            "warn_mute_threshold": 3,
            "warn_mute_minutes": 10,
            "warn_kick_threshold": 5,
            "jtc_channel_id": None,
            "jtc_category_id": None,
            "pending_role_menu_items": [],
        }
        try:
            col.config.insert_one(doc)
        except DuplicateKeyError:
            # Another worker created the guild defaults after our initial read.
            doc = col.config.find_one({"guild_id": str(guild_id)})
            if doc is None:
                raise
    return doc


def update_config(guild_id, key, value):
    _upsert_config(guild_id, {"$set": {key: value}})


def update_config_fields(guild_id, updates):
    """Atomically apply multiple top-level configuration fields for one guild."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("updates must be a non-empty dictionary")
    _upsert_config(guild_id, {"$set": updates})


def add_command_role(guild_id, command_name, role_id):
    """Autorise un rôle à utiliser une commande spécifique pour ce serveur."""
    _upsert_config(guild_id, {"$addToSet": {f"command_roles.{command_name}": role_id}})


def remove_command_role(guild_id, command_name, role_id):
    """Retire l'autorisation d'un rôle pour une commande spécifique sur ce serveur."""
    _upsert_config(guild_id, {"$pull": {f"command_roles.{command_name}": role_id}})


def set_command_template(guild_id, template_name, commands_list):
    """Crée ou remplace un template de permissions propre à ce serveur."""
    _upsert_config(guild_id, {"$set": {f"command_templates.{template_name}": commands_list}})


def get_global_lock():
    doc = col.bot_state.find_one({"_id": "global"})
    if doc is None:
        return False
    locked = doc.get("locked", False)
    if not isinstance(locked, bool):
        raise ValueError("persisted global lock state must be a boolean")
    return locked


def set_global_lock(locked: bool):
    if not isinstance(locked, bool):
        raise ValueError("global lock state must be a boolean")
    col.bot_state.update_one({"_id": "global"}, {"$set": {"locked": locked}}, upsert=True)


def get_locked_guild_ids():
    """Return persisted per-guild bot locks, rejecting corrupt snapshots."""
    doc = col.bot_state.find_one({"_id": "guild_locks"})
    if doc is None:
        return set()
    if not isinstance(doc, dict):
        raise ValueError("persisted guild lock document must be a mapping")

    values = doc.get("locked_guild_ids", [])
    if not isinstance(values, list):
        raise ValueError("persisted guild lock IDs must be a list")

    locked = set()
    for value in values:
        # Keep legacy behavior for individual malformed entries: ignore them,
        # but never discard valid locks from the same snapshot. Match the
        # strict ASCII decimal format used for new writes; int() alone would
        # silently accept floats and Unicode decimal digits.
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            guild_id = value
        elif (
            isinstance(value, str)
            and value.isascii()
            and value.isdecimal()
            and len(value) <= 20
        ):
            guild_id = int(value)
        else:
            continue
        if 0 < guild_id <= (1 << 64) - 1:
            locked.add(guild_id)
    return locked


def _validate_guild_lock_id(guild_id):
    """Accept only positive integer IDs or decimal Discord ID strings."""
    if isinstance(guild_id, bool) or not (
        isinstance(guild_id, int)
        or (isinstance(guild_id, str) and guild_id.isascii() and guild_id.isdecimal())
    ):
        raise ValueError("guild_id must be a positive integer")
    if isinstance(guild_id, str) and len(guild_id) > 20:
        raise ValueError("guild_id must be a positive integer")
    value = int(guild_id)
    if not 0 < value <= (1 << 64) - 1:
        raise ValueError("guild_id must be a positive integer")
    return value


def add_locked_guild_id(guild_id):
    """Persist a guild lock without overwriting locks from other guilds."""
    guild_id = _validate_guild_lock_id(guild_id)
    col.bot_state.update_one(
        {"_id": "guild_locks"},
        {"$addToSet": {"locked_guild_ids": str(guild_id)}},
        upsert=True,
    )


def remove_locked_guild_id(guild_id):
    """Remove only the selected guild's persisted lock."""
    guild_id = _validate_guild_lock_id(guild_id)
    col.bot_state.update_one(
        {"_id": "guild_locks"},
        {
            "$pull": {
                "locked_guild_ids": {"$in": [str(guild_id), guild_id]}
            }
        },
        upsert=True,
    )



def toggle_global_lock() -> bool:
    """Atomically invert and return the persisted global lock state.

    A compare-and-set loop makes each successful toggle observe the state
    written by the previous toggle, including when multiple web workers race.
    """
    while True:
        doc = col.bot_state.find_one({"_id": "global"})
        if doc is None:
            try:
                # The unique _id makes initialization itself a single-winner CAS.
                col.bot_state.insert_one({"_id": "global", "locked": True})
                return True
            except DuplicateKeyError:
                continue

        current = doc.get("locked", False)
        if not isinstance(current, bool):
            # Never turn an ambiguous/corrupt persisted state into an unlock.
            raise ValueError("persisted global lock state must be a boolean")
        query = {"_id": "global"}
        if "locked" in doc:
            query["locked"] = doc["locked"]
        else:
            query["locked"] = {"$exists": False}

        new_state = not current
        result = col.bot_state.update_one(
            query, {"$set": {"locked": new_state}}, upsert=False
        )
        if result.matched_count == 1:
            return new_state
