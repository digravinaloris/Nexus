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
INVITE_LINK_RE = re.compile(r"(discord\\.gg/|discord(?:app)?\\.com/invite/)", re.IGNORECASE)

# Bound both the number of tracked identities and the events retained per identity.
# These are process-local safety limits; detection thresholds remain configuration-driven.
MAX_TRACKED_KEYS = 10_000
MAX_TRACKED_EVENTS = 1_001

_recent_messages = OrderedDict()
_recent_joins = OrderedDict()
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


def check_spam(guild_id, user_id, cfg=None):
    cfg = cfg or get_config(guild_id)
    spam_count = cfg.get("automod_spam_count", SPAM_MESSAGE_COUNT)
    spam_window = cfg.get("automod_spam_window", SPAM_WINDOW_SECONDS)
    key = (guild_id, user_id)
    now = time.time()
    timestamps = _record_window_event(
        _recent_messages, key, now, spam_window, now, spam_count + 1
    )
    return len(timestamps) > spam_count


def check_raid(guild_id, cfg=None):
    """Return True when enough members join within the configured time window."""
    cfg = cfg or get_config(guild_id)
    raid_count = cfg.get("automod_raid_count", RAID_JOIN_COUNT)
    raid_window = cfg.get("automod_raid_window", RAID_WINDOW_SECONDS)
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


def check_media_flood(guild_id, user_id, cfg):
    count_threshold = cfg.get("media_flood_count", 5)
    window = cfg.get("media_flood_window", 10)
    now = time.time()
    key = (guild_id, user_id)
    timestamps = _record_window_event(
        _media_flood_tracker, key, now, window, now, count_threshold + 1
    )
    return len(timestamps) > count_threshold


def check_channel_burst(channel_id, cfg):
    """Return True when a channel receives too many messages too quickly."""
    threshold = cfg.get("auto_slowmode_threshold", 10)
    window = cfg.get("auto_slowmode_window", 10)
    now = time.time()
    timestamps = _record_window_event(
        _channel_activity_tracker, channel_id, now, window, now, threshold + 1
    )
    return len(timestamps) > threshold


def check_invite_link(content):
    return bool(INVITE_LINK_RE.search(content))
