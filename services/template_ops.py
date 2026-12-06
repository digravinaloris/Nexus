"""template_ops -- application de la partie portable d'un template de configuration.

Partagé par /template load (Discord) et l'import depuis la marketplace web.
Extrait de main.py (étape 2b-2b).
"""
import math

from stores.config_store import update_config
from catalogs.features import FEATURE_TOGGLES
from helpers.utils import normalize_banned_word, normalize_domain


TEMPLATE_AUTOMOD_KEYS = frozenset({
    "banned_words",
    "banned_domains",
    "automod_spam_count",
    "automod_spam_window",
    "automod_caps_ratio",
    "automod_raid_count",
    "automod_raid_window",
})

TEMPLATE_LIST_LIMITS = {
    "banned_words": (1000, 100, normalize_banned_word),
    "banned_domains": (500, 253, normalize_domain),
}

TEMPLATE_AUTOMOD_BOUNDS = {
    "automod_spam_count": (1, 1000),
    "automod_spam_window": (1, 3600),
    "automod_caps_ratio": (0.1, 1),
    "automod_raid_count": (2, 1000),
    "automod_raid_window": (2, 3600),
}



def _build_template_snapshot(guild, cfg):
    """Build the portable server configuration snapshot shared by Discord and web."""
    feature_toggles = {
        key: bool(cfg.get(meta["config_key"]))
        for key, meta in FEATURE_TOGGLES.items()
    }
    automod = {
        key: cfg.get(key)
        for key in (
            "banned_words", "banned_domains", "automod_spam_count",
            "automod_spam_window", "automod_caps_ratio",
            "automod_raid_count", "automod_raid_window",
        )
    }
    command_roles_by_name = {}
    for command, role_ids in cfg.get("command_roles", {}).items():
        names = [
            role.name
            for role_id in role_ids
            if (role := guild.get_role(int(role_id)))
        ]
        if names:
            command_roles_by_name[command] = names
    return {
        "feature_toggles": feature_toggles,
        "automod": automod,
        "warn_escalation_enabled": cfg.get("warn_escalation_enabled", False),
        "command_roles_by_name": command_roles_by_name,
    }

def _apply_template_base_config(guild_id, snapshot):
    """Apply only the portable, explicitly supported part of a template.

    Template documents are persisted data, so never use arbitrary keys from
    their payload as configuration paths.
    """
    if not isinstance(snapshot, dict):
        return

    feature_toggles = snapshot.get("feature_toggles", {})
    if isinstance(feature_toggles, dict):
        for key, enabled in feature_toggles.items():
            if key in FEATURE_TOGGLES and isinstance(enabled, bool):
                update_config(guild_id, FEATURE_TOGGLES[key]["config_key"], enabled)

    automod = snapshot.get("automod", {})
    if isinstance(automod, dict):
        for key, value in automod.items():
            if key not in TEMPLATE_AUTOMOD_KEYS or value is None:
                continue
            if key in TEMPLATE_LIST_LIMITS:
                max_items, max_length, normalizer = TEMPLATE_LIST_LIMITS[key]
                if isinstance(value, list) and len(value) <= max_items and all(
                    isinstance(item, str) for item in value
                ):
                    normalized = [normalizer(item) for item in value]
                    if all(len(item) <= max_length for item in normalized):
                        update_config(guild_id, key, sorted({item for item in normalized if item}))
            elif key in TEMPLATE_AUTOMOD_BOUNDS:
                minimum, maximum = TEMPLATE_AUTOMOD_BOUNDS[key]
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and minimum <= value <= maximum
                    and math.isfinite(value)
                ):
                    update_config(guild_id, key, value)

    warn_escalation_enabled = snapshot.get("warn_escalation_enabled", False)
    if isinstance(warn_escalation_enabled, bool):
        update_config(guild_id, "warn_escalation_enabled", warn_escalation_enabled)
