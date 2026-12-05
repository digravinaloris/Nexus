"""Reject malformed HTTP status values from the Workers Fetch response."""
import pathlib
import sys
import types

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import pytest  # noqa: E402
import oauth_fetch_transport as transport  # noqa: E402


class _Headers:
    def get(self, name):
        return "application/json"


@pytest.mark.parametrize(
    "status",
    [
        True,
        False,
        "200",
        float("nan"),
        float("inf"),
        float("-inf"),
        199,
        600,
        200.5,
    ],
)
def test_response_reader_rejects_invalid_http_status_values(status):
    response = types.SimpleNamespace(
        status=status,
        headers=_Headers(),
        body=None,
    )

    with pytest.raises(transport.OAuthFetchTransportError):
        transport._response_json(response)


def test_response_reader_rejects_missing_body_after_valid_status():
    response = types.SimpleNamespace(
        status=200,
        headers=_Headers(),
        body=None,
    )

    with pytest.raises(transport.OAuthFetchTransportError, match="empty response"):
        transport._response_json(response)
