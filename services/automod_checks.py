"""In-memory checks used by Nexus AutoMod and anti-raid protection."""
from collections import OrderedDict
import re
import time

from helpers.utils import detect_raid_username_pattern
from stores.config_store import get_config

SPAM_MESSAGE_COUNT = 10
SPAM_WINDOW_SECONDS = 5
RAID_JOIN_COUNT = 5
RAID_WINDOW_SECONDS = 10
INVITE_LINK_RE = re.compile(r"(discord\.gg/|discord(?:app)?\.com/invite/)", re.IGNORECASE)

# Bound both the number of tracked identities and the events retained per identity.
# These are process-local safety limits; detection thresholds remain configuration-driven.
MAX_TRACKED_KEYS = 10_000
MAX_TRACKED_EVENTS = 1_001

_recent_messages = OrderedDict()
_recent_joins = OrderedDict()
_recent_raid_assessments = OrderedDict()
_recent_join_names = OrderedDict()
_media_flood_tracker = OrderedDict()
_channel_activity_tracker = OrderedDict()


def _record_window_event(store, key, now, window, event, max_events=MAX_TRACKED_EVENTS):
    """Append one event while keeping tracker memory bounded."""
    entries = store.get(key, [])
    entries = [
        item for item in entries
        if now - (item[0] if isinstance(item, tuple) else item) < window
    ]
    entries.append(event)
    entries = entries[-max(1, min(int(max_events), MAX_TRACKED_EVENTS)):]
    store[key] = entries
    store.move_to_end(key)
    while len(store) > MAX_TRACKED_KEYS:
        store.popitem(last=False)
    return entries


def is_automod_exempt(member, cfg):
    """Moderators and configured exempt roles are never auto-moderated."""
    if member.guild_permissions.manage_messages:
        return True
    allowed = set(cfg.get("allowed_roles", []))
    member_roles = {role.id for role in member.roles}
    if member_roles & allowed:
        return True
    exempt_roles = {int(role_id) for role_id in cfg.get("automod_exempt_role_ids", []) if str(role_id).isdigit()}
    return bool(member_roles & exempt_roles)


def _bounded_int(value, default, minimum, maximum):
    """Parse a configuration integer and clamp it to a safe operational range."""
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(minimum, min(parsed, maximum))


def _bounded_window(value, default, minimum=1.0, maximum=3600.0):
    """Parse a finite time window and clamp it before tracker arithmetic."""
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not (parsed == parsed and abs(parsed) != float("inf")):
        return default
    return max(minimum, min(parsed, maximum))


def _bounded_ratio(value, default, minimum=0.5, maximum=1.0):
    """Parse a finite confidence ratio and clamp it to a valid range."""
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not (parsed == parsed and abs(parsed) != float("inf")):
        return default
    return max(minimum, min(parsed, maximum))


def check_spam(guild_id, user_id, cfg=None):
    cfg = cfg or get_config(guild_id)
    spam_count = _bounded_int(cfg.get("automod_spam_count", SPAM_MESSAGE_COUNT), SPAM_MESSAGE_COUNT, 1, 1000)
    spam_window = _bounded_window(cfg.get("automod_spam_window", SPAM_WINDOW_SECONDS), SPAM_WINDOW_SECONDS)
    key = (guild_id, user_id)
    now = time.time()
    timestamps = _record_window_event(
        _recent_messages, key, now, spam_window, now, spam_count + 1
    )
    return len(timestamps) > spam_count


def check_raid(guild_id, cfg=None):
    """Return True when enough members join within the configured time window."""
    cfg = cfg or get_config(guild_id)
    raid_count = _bounded_int(cfg.get("automod_raid_count", RAID_JOIN_COUNT), RAID_JOIN_COUNT, 2, 1000)
    raid_window = _bounded_window(cfg.get("automod_raid_window", RAID_WINDOW_SECONDS), RAID_WINDOW_SECONDS, minimum=2.0)
    now = time.time()
    timestamps = _record_window_event(
        _recent_joins, guild_id, now, raid_window, now, raid_count
    )
    return len(timestamps) >= raid_count


def record_join_name_and_check_pattern(guild_id, display_name, window_seconds=30):
    """Track recent display names and detect repeated raid-style patterns."""
    now = time.time()
    entries = _record_window_event(
        _recent_join_names, guild_id, now, window_seconds, (now, display_name)
    )
    return detect_raid_username_pattern([name for _, name in entries])


def record_join_and_assess_raid(
    guild_id,
    member_id,
    account_age_days,
    inviter_id=None,
    username_pattern_detected=False,
    cfg=None,
):
    """Record a unique join and return an explainable raid-risk snapshot.

    The legacy join-count threshold remains the trigger by default. Servers may
    opt into signal-gated automatic locking with automod_raid_require_signal.
    """
    cfg = cfg or get_config(guild_id)
    try:
        threshold = _bounded_int(cfg.get("automod_raid_count", RAID_JOIN_COUNT), RAID_JOIN_COUNT, 2, 500)
        window = _bounded_window(cfg.get("automod_raid_window", RAID_WINDOW_SECONDS), RAID_WINDOW_SECONDS)
        young_days = _bounded_int(cfg.get("automod_raid_young_account_days", 7), 7, 0, 3650)
        signal_ratio = _bounded_ratio(cfg.get("automod_raid_signal_ratio", 0.6), 0.6)
        age_days = _bounded_int(account_age_days, 0, 0, 36500)

    if member_id is None:
        return None

    now = time.time()
    key = guild_id
    entries = [
        item for item in _recent_raid_assessments.get(key, [])
        if now - item[0] < window
    ]
    member_key = str(member_id)
    # Discord can dispatch duplicate gateway events; count each member once.
    if not any(item[1] == member_key for item in entries):
        entries.append((now, member_key, age_days, str(inviter_id) if inviter_id else None))
    entries = entries[-MAX_TRACKED_EVENTS:]
    _recent_raid_assessments[key] = entries
    _recent_raid_assessments.move_to_end(key)
    while len(_recent_raid_assessments) > MAX_TRACKED_KEYS:
        _recent_raid_assessments.popitem(last=False)

    if len(entries) < threshold:
        return None

    young_count = sum(1 for item in entries if item[2] <= young_days)
    inviter_counts = {}
    for item in entries:
        if item[3]:
            inviter_counts[item[3]] = inviter_counts.get(item[3], 0) + 1
    same_inviter_count = max(inviter_counts.values(), default=0)
    young_ratio = young_count / len(entries)
    inviter_ratio = same_inviter_count / len(entries)
    signals = []
    if young_ratio >= signal_ratio:
        signals.append("new_accounts")
    if inviter_ratio >= signal_ratio and same_inviter_count >= 2:
        signals.append("shared_inviter")
    if username_pattern_detected:
        signals.append("username_pattern")

    if cfg.get("automod_raid_require_signal") and not signals:
        return None

    risk_level = "high" if len(signals) >= 2 else "elevated" if signals else "burst"
    return {
        "join_count": len(entries),
        "window_seconds": window,
        "young_account_count": young_count,
        "young_account_ratio": round(young_ratio, 2),
        "shared_inviter_count": same_inviter_count,
        "shared_inviter_ratio": round(inviter_ratio, 2),
        "signals": signals,
        "risk_level": risk_level,
    }


def check_media_flood(guild_id, user_id, cfg):
    cfg = cfg or {}
    count_threshold = _bounded_int(cfg.get("media_flood_count", 5), 5, 1, 1000)
    window = _bounded_window(cfg.get("media_flood_window", 10), 10)
    now = time.time()
    key = (guild_id, user_id)
    timestamps = _record_window_event(
        _media_flood_tracker, key, now, window, now, count_threshold + 1
    )
    return len(timestamps) > count_threshold


def check_channel_burst(channel_id, cfg):
    """Return True when a channel receives too many messages too quickly."""
    cfg = cfg or {}
    threshold = _bounded_int(cfg.get("auto_slowmode_threshold", 10), 10, 1, 1000)
    window = _bounded_window(cfg.get("auto_slowmode_window", 10), 10)
    now = time.time()
    timestamps = _record_window_event(
        _channel_activity_tracker, channel_id, now, window, now, threshold + 1
    )
    return len(timestamps) > threshold


def check_invite_link(content):
    return bool(INVITE_LINK_RE.search(content))
