import requests

from web.in_process_bot_service import InProcessBotService


DISCORD_ID = "123456789012345678"


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeAccountLinkStore:
    def __init__(self, rotate=True):
        self.rotate = rotate
        self.rotated = None
        self.unlinked = None
        self.unlinked_token = None

    def get_discord_refresh_token(self, discord_user_id):
        assert discord_user_id == DISCORD_ID
        return "old-refresh-token"

    def rotate_discord_refresh_token(self, discord_user_id, previous, replacement):
        self.rotated = (discord_user_id, previous, replacement)
        return self.rotate

    def unlink_google_account_if_refresh_token_matches(self, discord_user_id, expected_token):
        self.unlinked = discord_user_id
        self.unlinked_token = expected_token
        return True


def make_service(monkeypatch, *, token_response=None, identity_response=None, rotate=True):
    store = FakeAccountLinkStore(rotate=rotate)
    service = InProcessBotService()
    monkeypatch.setattr(service, "_get_account_link_store", lambda: store)
    calls = {}

    def fake_post(url, **kwargs):
        calls["post"] = (url, kwargs)
        return token_response or FakeResponse(200, {
            "access_token": "discord-access-token",
            "refresh_token": "rotated-refresh-token",
            "expires_in": 3600,
        })

    def fake_get(url, **kwargs):
        calls["get"] = (url, kwargs)
        return identity_response or FakeResponse(200, {
            "id": DISCORD_ID,
            "username": "nexus-user",
        })

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests, "get", fake_get)
    return service, store, calls


def test_google_login_refreshes_and_rotates_discord_token_before_returning_session(monkeypatch):
    service, store, calls = make_service(monkeypatch)
    result = service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    )
    assert result == {
        "access_token": "discord-access-token",
        "expires_in": 3600.0,
        "user": {"id": DISCORD_ID, "username": "nexus-user"},
    }
    assert store.rotated == (
        DISCORD_ID, "old-refresh-token", "rotated-refresh-token"
    )
    assert "old-refresh-token" not in repr(result)
    assert calls["post"][1]["allow_redirects"] is False
    assert calls["get"][1]["allow_redirects"] is False


def test_google_login_rejects_a_discord_identity_mismatch_and_unlinks(monkeypatch):
    service, store, _ = make_service(
        monkeypatch,
        identity_response=FakeResponse(200, {
            "id": "999999999999999999",
            "username": "other-user",
        }),
    )
    assert service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    ) is None
    assert store.rotated == (
        DISCORD_ID, "old-refresh-token", "rotated-refresh-token"
    )
    assert store.unlinked == DISCORD_ID
    assert store.unlinked_token == "rotated-refresh-token"


def test_transient_discord_profile_failure_keeps_rotated_refresh_token(monkeypatch):
    service, store, _ = make_service(
        monkeypatch,
        identity_response=FakeResponse(503, {"message": "temporarily unavailable"}),
    )
    assert service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    ) is None
    assert store.rotated == (
        DISCORD_ID, "old-refresh-token", "rotated-refresh-token"
    )
    assert store.unlinked is None


def test_invalid_discord_refresh_grant_removes_unusable_google_link(monkeypatch):
    service, store, _ = make_service(
        monkeypatch,
        token_response=FakeResponse(400, {"error": "invalid_grant"}),
    )
    assert service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    ) is None
    assert store.unlinked == DISCORD_ID
    assert store.unlinked_token == "old-refresh-token"


def test_concurrent_refresh_rotation_conflict_fails_closed(monkeypatch):
    service, store, _ = make_service(monkeypatch, rotate=False)
    assert service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    ) is None
    assert store.rotated == (
        DISCORD_ID, "old-refresh-token", "rotated-refresh-token"
    )



def test_account_link_store_indexes_are_initialized_once_on_first_use(monkeypatch):
    from stores import account_link_store
    from web.in_process_bot_service import InProcessBotService

    instances = []

    class FakeStore:
        def __init__(self):
            self.index_calls = 0
            instances.append(self)

        def ensure_indexes(self):
            self.index_calls += 1

    monkeypatch.setattr(account_link_store, "AccountLinkStore", FakeStore)
    service = InProcessBotService()
    first = service._get_account_link_store()
    second = service._get_account_link_store()
    assert first is second
    assert len(instances) == 1
    assert first.index_calls == 1

def test_successful_exchange_persists_rotated_token_before_access_token_validation(monkeypatch):
    service, store, calls = make_service(
        monkeypatch,
        token_response=FakeResponse(200, {
            "access_token": "invalid access token",
            "refresh_token": "rotated-refresh-token",
            "expires_in": 3600,
        }),
    )
    assert service.account_refresh_discord_credentials(
        DISCORD_ID, "discord-client", "discord-secret"
    ) is None
    assert store.rotated == (
        DISCORD_ID, "old-refresh-token", "rotated-refresh-token"
    )
    assert "get" not in calls

