"""Tests for the Cloudflare Worker BotService capability boundary."""

import pytest
from werkzeug.exceptions import ServiceUnavailable

from worker_capabilities import (
    WORKER_SUPPORTED_OPERATIONS,
    require_worker_operation,
)


def test_worker_capability_allowlist_is_explicit_and_unique():
    assert len(WORKER_SUPPORTED_OPERATIONS) == 39
    assert all(name.isidentifier() for name in WORKER_SUPPORTED_OPERATIONS)


@pytest.mark.parametrize("method_name", sorted(WORKER_SUPPORTED_OPERATIONS))
def test_supported_worker_operations_are_allowed(method_name):
    assert require_worker_operation(method_name) is None


@pytest.mark.parametrize(
    "method_name",
    [
        "api_ban_member",
        "api_update_config",
        "api_record_audit",
        "api_claim_appeal_by_case",
        "dashboard_calendar_insert_event",
        "public_get_killswitch_token",
        "verify_mark_used",
        "api_handle_github_release",
        "__getattr__",
        "unknown_operation",
    ],
)
def test_unsupported_or_arbitrary_operations_fail_closed(method_name):
    with pytest.raises(ServiceUnavailable) as error:
        require_worker_operation(method_name)

    assert error.value.code == 503
    assert "not enabled" in error.value.description
