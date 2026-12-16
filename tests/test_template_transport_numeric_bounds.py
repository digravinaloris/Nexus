"""Regression tests for oversized numbers in public template DTOs."""

import pytest

from web.template_transport import _portable_snapshot


@pytest.mark.parametrize(
    "value",
    [10**1000, -(10**1000)],
)
def test_public_template_rejects_extreme_automod_numbers_without_overflow(value):
    snapshot = {
        "feature_toggles": {"tickets": True},
        "automod": {"automod_spam_count": value},
        "warn_escalation_enabled": False,
        "command_roles_by_name": {},
    }

    with pytest.raises(ValueError, match="automod value"):
        _portable_snapshot(snapshot)
