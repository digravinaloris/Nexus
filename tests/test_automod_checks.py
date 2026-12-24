"""Tests for the in-memory AutoMod and anti-raid checks."""
from collections import OrderedDict
from types import SimpleNamespace

from services import automod_checks


def test_automod_exempt_checks_permissions_and_configured_roles():
    moderator = SimpleNamespace(
        guild_permissions=SimpleNamespace(manage_messages=True),
        roles=[],
    )
    assert automod_checks.is_automod_exempt(moderator, {}) is True

    member = SimpleNamespace(
        guild_permissions=SimpleNamespace(manage_messages=False),
        roles=[SimpleNamespace(id=42)],
    )
    assert automod_checks.is_automod_exempt(member, {"allowed_roles": [42]}) is True
    assert automod_checks.is_automod_exempt(member, {"automod_exempt_role_ids": ["42"]}) is True
    assert automod_checks.is_automod_exempt(member, {}) is False


def test_spam_and_raid_checks_use_configured_thresholds(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 100.0)
    cfg = {"automod_spam_count": 2, "automod_spam_window": 5}
    assert automod_checks.check_spam(8001, 1, cfg) is False
    assert automod_checks.check_spam(8001, 1, cfg) is False
    assert automod_checks.check_spam(8001, 1, cfg) is True

    raid_cfg = {"automod_raid_count": 2, "automod_raid_window": 10}
    assert automod_checks.check_raid(8002, raid_cfg) is False
    assert automod_checks.check_raid(8002, raid_cfg) is True


def test_media_flood_and_channel_burst_thresholds(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 200.0)
    media_cfg = {"media_flood_count": 1, "media_flood_window": 5}
    assert automod_checks.check_media_flood(8003, 1, media_cfg) is False
    assert automod_checks.check_media_flood(8003, 1, media_cfg) is True

    burst_cfg = {"auto_slowmode_threshold": 1, "auto_slowmode_window": 5}
    assert automod_checks.check_channel_burst(8004, burst_cfg) is False
    assert automod_checks.check_channel_burst(8004, burst_cfg) is True


def test_join_name_pattern_and_invite_detection(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 300.0)
    guild_id = 8005
    assert automod_checks.record_join_name_and_check_pattern(guild_id, "raiduser-one") is False
    assert automod_checks.record_join_name_and_check_pattern(guild_id, "raiduser-two") is False
    assert automod_checks.record_join_name_and_check_pattern(guild_id, "raiduser-three") is True

    assert automod_checks.check_invite_link("Join discord.gg/example") is True
    assert automod_checks.check_invite_link("No invite here") is False


def test_trackers_evict_oldest_identity_when_key_limit_is_reached(monkeypatch):
    monkeypatch.setattr(automod_checks, "MAX_TRACKED_KEYS", 2)
    monkeypatch.setattr(automod_checks, "_recent_messages", OrderedDict())
    monkeypatch.setattr(automod_checks.time, "time", lambda: 400.0)
    cfg = {"automod_spam_count": 5, "automod_spam_window": 10}

    automod_checks.check_spam(1, 1, cfg)
    automod_checks.check_spam(1, 2, cfg)
    automod_checks.check_spam(1, 3, cfg)

    assert list(automod_checks._recent_messages) == [(1, 2), (1, 3)]


def test_tracker_event_history_is_capped_without_changing_detection(monkeypatch):
    monkeypatch.setattr(automod_checks, "MAX_TRACKED_EVENTS", 2)
    monkeypatch.setattr(automod_checks, "_recent_messages", OrderedDict())
    monkeypatch.setattr(automod_checks.time, "time", lambda: 500.0)
    cfg = {"automod_spam_count": 1, "automod_spam_window": 10}

    assert automod_checks.check_spam(2, 1, cfg) is False
    assert automod_checks.check_spam(2, 1, cfg) is True
    assert automod_checks.check_spam(2, 1, cfg) is True
    assert len(automod_checks._recent_messages[(2, 1)]) == 2


def test_join_name_tracker_event_history_is_capped(monkeypatch):
    monkeypatch.setattr(automod_checks, "MAX_TRACKED_EVENTS", 2)
    monkeypatch.setattr(automod_checks, "_recent_join_names", OrderedDict())
    monkeypatch.setattr(automod_checks.time, "time", lambda: 600.0)

    automod_checks.record_join_name_and_check_pattern(3, "member-one")
    automod_checks.record_join_name_and_check_pattern(3, "member-two")
    automod_checks.record_join_name_and_check_pattern(3, "member-three")

    assert len(automod_checks._recent_join_names[3]) == 2



def test_raid_assessment_reports_new_account_and_shared_inviter_signals(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1000.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {
        "automod_raid_count": 3,
        "automod_raid_window": 10,
        "automod_raid_young_account_days": 7,
        "automod_raid_signal_ratio": 0.6,
    }
    assert automod_checks.record_join_and_assess_raid(90, 1, 1, 44, cfg=cfg) is None
    assert automod_checks.record_join_and_assess_raid(90, 2, 2, 44, cfg=cfg) is None
    result = automod_checks.record_join_and_assess_raid(90, 3, 90, 99, cfg=cfg)
    assert result["join_count"] == 3
    assert result["young_account_count"] == 2
    assert result["shared_inviter_count"] == 2
    assert result["signals"] == ["new_accounts", "shared_inviter"]
    assert result["risk_level"] == "high"


def test_raid_assessment_deduplicates_gateway_join_events(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1100.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {"automod_raid_count": 2, "automod_raid_window": 10}
    assert automod_checks.record_join_and_assess_raid(91, 123, 30, cfg=cfg) is None
    assert automod_checks.record_join_and_assess_raid(91, 123, 30, cfg=cfg) is None
    result = automod_checks.record_join_and_assess_raid(91, 456, 30, cfg=cfg)
    assert result["join_count"] == 2
    assert result["risk_level"] == "burst"


def test_raid_assessment_can_require_a_confidence_signal(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1200.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {
        "automod_raid_count": 2,
        "automod_raid_window": 10,
        "automod_raid_require_signal": True,
    }
    assert automod_checks.record_join_and_assess_raid(92, 1, 100, cfg=cfg) is None
    # A third join sharing the inviter crosses the configured concentration threshold.
    assert automod_checks.record_join_and_assess_raid(92, 2, 100, inviter_id=7, cfg=cfg) is None
    result = automod_checks.record_join_and_assess_raid(92, 3, 100, inviter_id=7, cfg=cfg)
    assert result["signals"] == ["shared_inviter"]


def test_raid_assessment_detects_username_pattern_signal(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1300.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {"automod_raid_count": 2, "automod_raid_window": 10, "automod_raid_require_signal": True}
    assert automod_checks.record_join_and_assess_raid(
        93, 1, 100, username_pattern_detected=True, cfg=cfg
    ) is None
    result = automod_checks.record_join_and_assess_raid(
        93, 2, 100, username_pattern_detected=True, cfg=cfg
    )
    assert result["signals"] == ["username_pattern"]


def test_raid_assessment_expires_old_joins_and_bounds_tracked_guilds(monkeypatch):
    now = [1400.0]
    monkeypatch.setattr(automod_checks.time, "time", lambda: now[0])
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {"automod_raid_count": 2, "automod_raid_window": 5}
    assert automod_checks.record_join_and_assess_raid(94, 1, 100, cfg=cfg) is None
    now[0] += 6
    assert automod_checks.record_join_and_assess_raid(94, 2, 100, cfg=cfg) is None
    monkeypatch.setattr(automod_checks, "MAX_TRACKED_KEYS", 1)
    automod_checks.record_join_and_assess_raid(95, 1, 100, cfg=cfg)
    assert list(automod_checks._recent_raid_assessments) == [95]



def test_guild_lock_state_fails_closed_until_snapshot_is_ready():
    from services.guild_lock_state import is_guild_locked

    locks = {101}
    assert is_guild_locked(locks, False, 202) is True
    assert is_guild_locked(locks, False, 101) is True
    assert is_guild_locked(locks, True, 101) is True
    assert is_guild_locked(locks, True, 202) is False


def test_malformed_and_extreme_automod_thresholds_are_bounded(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 2000.0)
    monkeypatch.setattr(automod_checks, "_recent_messages", OrderedDict())
    monkeypatch.setattr(automod_checks, "_recent_joins", OrderedDict())
    monkeypatch.setattr(automod_checks, "_media_flood_tracker", OrderedDict())
    monkeypatch.setattr(automod_checks, "_channel_activity_tracker", OrderedDict())

    # Invalid values fall back to defaults instead of crashing the message handler.
    for _ in range(automod_checks.SPAM_MESSAGE_COUNT):
        assert automod_checks.check_spam(7001, 1, {
            "automod_spam_count": "not-a-number",
            "automod_spam_window": float("nan"),
        }) is False
    assert automod_checks.check_spam(7001, 1, {
        "automod_spam_count": "not-a-number",
        "automod_spam_window": float("nan"),
    }) is True

    # Booleans are not accepted as numeric thresholds; invalid values use defaults.
    for _ in range(automod_checks.RAID_JOIN_COUNT - 1):
        assert automod_checks.check_raid(7002, {
            "automod_raid_count": True,
            "automod_raid_window": float("inf"),
        }) is False
    assert automod_checks.check_raid(7002, {
        "automod_raid_count": True,
        "automod_raid_window": float("inf"),
    }) is True

    assert automod_checks.check_media_flood(7003, 1, {
        "media_flood_count": -100,
        "media_flood_window": -1,
    }) is False
    assert automod_checks.check_media_flood(7003, 1, {
        "media_flood_count": -100,
        "media_flood_window": -1,
    }) is True

    assert automod_checks.check_channel_burst(7004, {
        "auto_slowmode_threshold": 0,
        "auto_slowmode_window": 0,
    }) is False
    assert automod_checks.check_channel_burst(7004, {
        "auto_slowmode_threshold": 0,
        "auto_slowmode_window": 0,
    }) is True


def test_automod_thresholds_accept_numeric_strings_and_clamp_large_values(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 2100.0)
    monkeypatch.setattr(automod_checks, "_recent_messages", OrderedDict())
    cfg = {"automod_spam_count": "1", "automod_spam_window": "5"}
    assert automod_checks.check_spam(7005, 1, cfg) is False
    assert automod_checks.check_spam(7005, 1, cfg) is True

    # A huge threshold is capped, so tracker storage remains bounded.
    assert automod_checks._bounded_int(10**100, 10, 1, 1000) == 1000


def test_raid_assessment_uses_safe_defaults_for_malformed_config(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1500.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {
        "automod_raid_count": "not-a-number",
        "automod_raid_window": float("inf"),
        "automod_raid_young_account_days": float("nan"),
        "automod_raid_signal_ratio": float("nan"),
    }

    for member_id in range(1, automod_checks.RAID_JOIN_COUNT):
        assert automod_checks.record_join_and_assess_raid(
            96, member_id, 100, cfg=cfg
        ) is None

    result = automod_checks.record_join_and_assess_raid(96, 5, 100, cfg=cfg)
    assert result is not None
    assert result["join_count"] == automod_checks.RAID_JOIN_COUNT
    assert result["window_seconds"] == automod_checks.RAID_WINDOW_SECONDS
    assert result["young_account_count"] == 0
    assert result["signals"] == []
    assert result["risk_level"] == "burst"


def test_raid_assessment_clamps_extreme_numeric_config(monkeypatch):
    monkeypatch.setattr(automod_checks.time, "time", lambda: 1600.0)
    monkeypatch.setattr(automod_checks, "_recent_raid_assessments", OrderedDict())
    cfg = {
        "automod_raid_count": -100,
        "automod_raid_window": -5,
        "automod_raid_young_account_days": 999999,
        "automod_raid_signal_ratio": 0,
    }
    result = None
    for member_id in range(1, 3):
        result = automod_checks.record_join_and_assess_raid(
            97, member_id, 100, cfg=cfg
        )
    assert result is not None
    assert result["join_count"] == 2
    assert result["window_seconds"] == 2.0
