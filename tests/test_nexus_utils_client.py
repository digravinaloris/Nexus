from types import SimpleNamespace

import pytest

from services import nexus_utils_client as client


def _payload(**overrides):
    values = {
        "guild_id": "123456789012345678",
        "channel_id": "223456789012345678",
        "ticket_name": "ticket-support",
        "html": "<!DOCTYPE html><html><body>Transcript</body></html>",
    }
    values.update(overrides)
    return values


def test_unconfigured_utils_is_a_noop(monkeypatch):
    monkeypatch.delenv("NEXUS_UTILS_URL", raising=False)
    monkeypatch.delenv("NEXUS_UTILS_API_KEY", raising=False)
    assert client.upload_ticket_transcript_to_utils(**_payload()) is None


def test_upload_uses_bearer_auth_and_never_follows_redirects(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example")
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    calls = {}

    def fake_post(url, **kwargs):
        calls["url"] = url
        calls.update(kwargs)
        return SimpleNamespace(
            status_code=201,
            json=lambda: {"transcript_id": "A" * 32},
        )

    monkeypatch.setattr(client.requests, "post", fake_post)
    result = client.upload_ticket_transcript_to_utils(**_payload())
    assert result == "A" * 32
    assert calls["url"] == "https://utils.example/api/v1/transcripts"
    assert calls["headers"]["Authorization"] == "Bearer " + "s" * 40
    assert calls["allow_redirects"] is False
    assert calls["timeout"] == (3, 8)


@pytest.mark.parametrize(
    "url",
    [
        "http://utils.example",
        "https://user:pass@utils.example",
        "https://utils.example:444",
        "https://utils.example:not-a-port",
        "https://utils.example/path?token=secret",
    ],
)
def test_rejects_unsafe_utils_base_urls(monkeypatch, url):
    monkeypatch.setenv("NEXUS_UTILS_URL", url)
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload())


def test_rejects_partial_utils_configuration(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example")
    monkeypatch.delenv("NEXUS_UTILS_API_KEY", raising=False)
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload())


def test_rejects_utils_base_url_with_path(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example/api")
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload())


def test_rejects_invalid_transcript_payload_before_network_call(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example")
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    monkeypatch.setattr(
        client.requests,
        "post",
        lambda *args, **kwargs: pytest.fail("network call must not happen"),
    )
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload(guild_id="not-an-id"))
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload(html="<!DOCTYPE html>" + chr(0xD800)))


def test_rejects_redirect_response(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example")
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    monkeypatch.setattr(
        client.requests,
        "post",
        lambda *args, **kwargs: SimpleNamespace(status_code=302, json=lambda: {}),
    )
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload())


def test_rejects_malformed_response_identifier(monkeypatch):
    monkeypatch.setenv("NEXUS_UTILS_URL", "https://utils.example")
    monkeypatch.setenv("NEXUS_UTILS_API_KEY", "s" * 40)
    monkeypatch.setattr(
        client.requests,
        "post",
        lambda *args, **kwargs: SimpleNamespace(
            status_code=201, json=lambda: {"transcript_id": "../public"}
        ),
    )
    with pytest.raises(client.NexusUtilsError):
        client.upload_ticket_transcript_to_utils(**_payload())
