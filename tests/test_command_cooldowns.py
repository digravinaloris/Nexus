from services.command_cooldowns import prune_expired_command_cooldowns


def test_prune_expired_command_cooldowns_removes_only_expired_entries():
    cooldowns = {
        1: 90.0,
        2: 98.5,
        3: 99.0,
    }

    last_cleanup = prune_expired_command_cooldowns(
        cooldowns,
        now=100.0,
        cooldown_seconds=2.0,
        last_cleanup=0.0,
        cleanup_interval_seconds=60.0,
    )

    assert last_cleanup == 100.0
    assert cooldowns == {2: 98.5, 3: 99.0}


def test_prune_expired_command_cooldowns_skips_scan_until_interval():
    cooldowns = {1: 90.0, 2: 159.0}

    last_cleanup = prune_expired_command_cooldowns(
        cooldowns,
        now=159.0,
        cooldown_seconds=2.0,
        last_cleanup=100.0,
        cleanup_interval_seconds=60.0,
    )

    assert last_cleanup == 100.0
    assert cooldowns == {1: 90.0, 2: 159.0}


def test_prune_expired_command_cooldowns_scans_when_interval_elapses():
    cooldowns = {1: 90.0, 2: 159.0}

    last_cleanup = prune_expired_command_cooldowns(
        cooldowns,
        now=160.0,
        cooldown_seconds=2.0,
        last_cleanup=100.0,
        cleanup_interval_seconds=60.0,
    )

    assert last_cleanup == 160.0
    assert cooldowns == {2: 159.0}
