import asyncio

import pytest

pytest.importorskip("discord")

from cogs import github_updates


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self.payload = payload or {}
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400 and self.status_code != 404:
            raise RuntimeError("HTTP error")

    def json(self):
        return self.payload


def sample_release(**overrides):
    release = {
        "id": 123,
        "tag_name": "v2.0.0",
        "name": "Nexus 2.0",
        "html_url": "https://github.com/digravinaloris/Nexus/releases/tag/v2.0.0",
        "body": "New features and fixes.",
        "published_at": "2026-11-24T12:30:00Z",
        "draft": False,
        "prerelease": False,
    }
    release.update(overrides)
    return release


def test_build_release_message_contains_plain_text_details():
    message = github_updates.build_release_message(sample_release())

    assert message == (
        "📢 New Nexus release!\nNexus 2.0\nVersion: v2.0.0\n\n"
        "New features and fixes.\n\n"
        "https://github.com/digravinaloris/Nexus/releases/tag/v2.0.0"
    )
    assert "**" not in message
    assert "`" not in message


def test_build_release_message_handles_empty_and_long_notes():
    empty = github_updates.build_release_message(sample_release(body=""))
    long = github_updates.build_release_message(sample_release(body="x" * 5000, name="N" * 400))

    assert "No release notes provided." in empty
    assert len(long) <= github_updates.MAX_DISCORD_MESSAGE_LENGTH
    assert long.endswith(sample_release()["html_url"])
    assert "Version: v2.0.0" in long
    assert long.endswith("..." + "\n\n" + sample_release()["html_url"])


def test_fetch_latest_release_uses_fixed_github_endpoint(monkeypatch):
    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        seen["kwargs"] = kwargs
        return FakeResponse(payload=sample_release())

    monkeypatch.setattr(github_updates.requests, "get", fake_get)
    release = github_updates.fetch_latest_release()

    assert release["id"] == 123
    assert seen["url"] == github_updates.RELEASE_API
    assert seen["kwargs"]["timeout"] == 10
    assert seen["kwargs"]["headers"]["User-Agent"] == "Nexus-Discord-Bot"


def test_fetch_latest_release_returns_none_when_no_release_exists(monkeypatch):
    monkeypatch.setattr(github_updates.requests, "get", lambda *a, **k: FakeResponse(status_code=404))
    assert github_updates.fetch_latest_release() is None


@pytest.mark.parametrize("flags", [{"draft": True}, {"prerelease": True}])
def test_fetch_latest_release_ignores_drafts_and_prereleases(monkeypatch, flags):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(payload=sample_release(**flags)),
    )
    assert github_updates.fetch_latest_release() is None


def test_fetch_latest_release_rejects_incomplete_github_payload(monkeypatch):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(payload={"id": 1}),
    )
    with pytest.raises(ValueError, match="missing required fields"):
        github_updates.fetch_latest_release()


def test_fetch_latest_release_rejects_external_release_url(monkeypatch):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(payload=sample_release(html_url="https://example.com/fake-release")),
    )
    with pytest.raises(ValueError, match="URL is invalid"):
        github_updates.fetch_latest_release()


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/digravinaloris/Nexus/releases/tag/v2.0.0",
        "https://github.com.evil.example/digravinaloris/Nexus/releases/tag/v2.0.0",
        "https://github.com@evil.example/digravinaloris/Nexus/releases/tag/v2.0.0",
        "https://github.com/digravinaloris/Nexus/releases/tag/v2.0.0?next=evil",
        "https://github.com/digravinaloris/Nexus/releases/tag/v2.0.0#fragment",
        "https://github.com:444/digravinaloris/Nexus/releases/tag/v2.0.0",
        "https://github.com:not-a-port/digravinaloris/Nexus/releases/tag/v2.0.0",
        "https://github.com/digravinaloris/Nexus/releases/tag/v2.0.0/extra",
        "https://github.com/other/repo/releases/tag/v2.0.0",
    ],
)
def test_fetch_latest_release_rejects_noncanonical_release_urls(monkeypatch, url):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(payload=sample_release(html_url=url)),
    )
    with pytest.raises(ValueError, match="URL is invalid"):
        github_updates.fetch_latest_release()


@pytest.mark.parametrize(
    "metadata",
    [
        {"id": True},
        {"id": 0},
        {"id": "123"},
        {"tag_name": ""},
        {"tag_name": " "},
        {"tag_name": 123},
        {"tag_name": "x" * 256},
    ],
)
def test_fetch_latest_release_rejects_invalid_release_metadata(monkeypatch, metadata):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(payload=sample_release(**metadata)),
    )
    with pytest.raises(ValueError, match="metadata is invalid"):
        github_updates.fetch_latest_release()


def test_post_release_sends_plain_text_without_embed_and_records_state(monkeypatch):
    class FakeTextChannel:
        def __init__(self):
            self.sent = []

        async def send(self, **kwargs):
            self.sent.append(kwargs)

    class FakeCollection:
        def __init__(self):
            self.updates = []

        def update_one(self, query, update):
            self.updates.append((query, update))
            return type("UpdateResult", (), {"matched_count": 1})()

    class FakeGuild:
        def __init__(self, channel):
            self.channel = channel
            channel.guild = type("FakeGuildRef", (), {"id": 1})()

        def get_channel(self, channel_id):
            return self.channel if channel_id == 2 else None

    class FakeBot:
        def __init__(self, guild, collection):
            self.guild = guild
            self.db = {"bot_state": collection}

        def get_guild(self, guild_id):
            return self.guild if guild_id == 1 else None

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    channel = FakeTextChannel()
    collection = FakeCollection()
    bot = FakeBot(FakeGuild(channel), collection)
    cog = github_updates.GitHubUpdates(bot)

    sent = asyncio.run(cog.post_release("1", "2", sample_release()))

    assert sent == "sent"
    assert len(channel.sent) == 1
    payload = channel.sent[0]
    assert "embed" not in payload
    assert payload["content"] == github_updates.build_release_message(sample_release())
    assert payload["allowed_mentions"].everyone is False
    assert payload["allowed_mentions"].roles is False
    assert payload["allowed_mentions"].users is False
    assert len(collection.updates) == 2
    claim_query, claim_update = collection.updates[0]
    assert claim_query["last_release_id"] == {"$ne": "123"}
    assert claim_query["pending_release_id"] == {"$in": [None, ""]}
    assert claim_update["$set"]["pending_release_id"] == "123"
    assert claim_update["$set"]["pending_claim_token"]
    assert claim_update["$unset"]["pending_recovery_token"] == ""
    sent_query, sent_update = collection.updates[1]
    assert sent_query["pending_release_id"] == "123"
    assert sent_query["pending_claim_token"] == claim_update["$set"]["pending_claim_token"]
    assert sent_update["$set"]["last_release_id"] == "123"
    assert sent_update["$set"]["last_release_tag"] == "v2.0.0"
    assert sent_update["$set"]["last_announcement_confirmed"] is True
    assert sent_update["$unset"]["pending_release_id"] == ""


def test_poll_once_skips_already_announced_release(monkeypatch):
    class FakeCollection:
        def find_one(self, query):
            return {"_id": github_updates.STATE_ID, "guild_id": "1", "channel_id": "2", "last_release_id": "123"}

    class FakeBot:
        db = {"bot_state": FakeCollection()}

    async def unexpected_post(*args, **kwargs):
        pytest.fail("Already announced release should not be posted again.")

    cog = github_updates.GitHubUpdates(FakeBot())
    monkeypatch.setattr(github_updates, "fetch_latest_release", lambda: sample_release())
    monkeypatch.setattr(cog, "post_release", unexpected_post)

    asyncio.run(cog.poll_once())



def test_post_release_skips_when_atomic_release_claim_was_already_taken(monkeypatch):
    class FakeTextChannel:
        async def send(self, **kwargs):
            pytest.fail("A release already claimed by another worker must not be sent twice.")

    class FakeCollection:
        def update_one(self, query, update):
            assert query["last_release_id"] == {"$ne": "123"}
            assert query["pending_release_id"] == {"$in": [None, ""]}
            return type("UpdateResult", (), {"matched_count": 0})()

        def find_one(self, query):
            return {}

    class FakeGuild:
        def get_channel(self, channel_id):
            channel = FakeTextChannel()
            channel.guild = type("FakeGuildRef", (), {"id": 1})()
            return channel

    class FakeBot:
        db = {"bot_state": FakeCollection()}

        def get_guild(self, guild_id):
            return FakeGuild()

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    cog = github_updates.GitHubUpdates(FakeBot())
    assert asyncio.run(cog.post_release("1", "2", sample_release())) == "already_pending"


def test_fetch_latest_release_uses_optional_github_token(monkeypatch):
    seen = {}
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.delenv("GH_TOKEN", raising=False)

    def fake_get(url, **kwargs):
        seen.update(kwargs)
        return FakeResponse(payload=sample_release())

    monkeypatch.setattr(github_updates.requests, "get", fake_get)
    assert github_updates.fetch_latest_release()["id"] == 123
    assert seen["headers"]["Authorization"] == "Bearer test-token"


def test_fetch_latest_release_reports_rate_limit_without_leaking_request_url(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(
            status_code=403,
            headers={"X-RateLimit-Remaining": "0"},
        ),
    )
    with pytest.raises(github_updates.GitHubRateLimitError, match="GITHUB_TOKEN"):
        github_updates.fetch_latest_release()


def test_fetch_latest_release_includes_rate_limit_reset_hint(monkeypatch):
    monkeypatch.setattr(
        github_updates.requests,
        "get",
        lambda *a, **k: FakeResponse(
            status_code=403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(github_updates.time.time()) + 120)},
        ),
    )
    with pytest.raises(github_updates.GitHubRateLimitError, match="Try again in about"):
        github_updates.fetch_latest_release()



def test_post_release_force_bypasses_already_announced_guard(monkeypatch):
    class FakeTextChannel:
        def __init__(self):
            self.sent = []

        async def send(self, **kwargs):
            self.sent.append(kwargs)

    class FakeCollection:
        def __init__(self):
            self.updates = []

        def update_one(self, query, update):
            self.updates.append((query, update))
            return type("UpdateResult", (), {"matched_count": 1})()

    class FakeGuild:
        def __init__(self, channel):
            self.channel = channel
            channel.guild = type("FakeGuildRef", (), {"id": 1})()

        def get_channel(self, channel_id):
            return self.channel if channel_id == 2 else None

    class FakeBot:
        def __init__(self, guild, collection):
            self.guild = guild
            self.db = {"bot_state": collection}

        def get_guild(self, guild_id):
            return self.guild if guild_id == 1 else None

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    channel = FakeTextChannel()
    collection = FakeCollection()
    cog = github_updates.GitHubUpdates(FakeBot(FakeGuild(channel), collection))

    result = asyncio.run(cog.post_release("1", "2", sample_release(), force=True))

    assert result == "sent"
    assert len(channel.sent) == 1
    recovery_query, recovery_update = collection.updates[0]
    assert recovery_query["pending_release_id"] == "123"
    assert recovery_query["pending_recovery_token"] == {"$exists": False}
    assert recovery_update["$set"]["pending_recovery_token"]
    completion_query, completion_update = collection.updates[1]
    assert completion_query["pending_recovery_token"] == recovery_update["$set"]["pending_recovery_token"]
    assert completion_update["$unset"]["pending_release_id"] == ""
    assert completion_update["$unset"]["pending_recovery_token"] == ""


def test_updates_status_fetches_channel_when_not_cached(monkeypatch):
    class FakeTextChannel:
        mention = "<#2>"

        def __init__(self):
            self.guild = type("FakeGuildRef", (), {"id": 1})()

    class FakeCollection:
        def find_one(self, query):
            return {
                "_id": github_updates.STATE_ID,
                "guild_id": "1",
                "channel_id": "2",
                "last_release_tag": "v2.0.0",
            }

    class FakeResponse:
        def __init__(self):
            self.message = None

        async def send_message(self, message, **kwargs):
            self.message = message
            assert kwargs["ephemeral"] is True

    class FakeGuild:
        id = 1
        owner_id = 10

        def get_channel(self, channel_id):
            return None

    class FakeBot:
        db = {"bot_state": FakeCollection()}

        async def is_owner(self, user):
            return True

        async def fetch_channel(self, channel_id):
            assert channel_id == 2
            return FakeTextChannel()

    class FakeInteraction:
        guild = FakeGuild()
        guild_id = 1
        user = type("FakeUser", (), {"id": 10})()

        def __init__(self):
            self.response = FakeResponse()

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    interaction = FakeInteraction()
    cog = github_updates.GitHubUpdates(FakeBot())

    asyncio.run(cog.status.callback(cog, interaction))

    assert "GitHub announcements: <#2>" in interaction.response.message
    assert "v2.0.0" in interaction.response.message

def test_resend_is_a_top_level_slash_command():
    command = github_updates.GitHubUpdates.resend_latest
    assert command.name == "resend"
    assert command.parent is None



def test_post_release_force_does_not_steal_an_existing_recovery_claim(monkeypatch):
    class FakeTextChannel:
        async def send(self, **kwargs):
            pytest.fail("A concurrent recovery claim must not send a duplicate.")

    class FakeCollection:
        def __init__(self):
            self.queries = []

        def update_one(self, query, update):
            self.queries.append(query)
            return type("UpdateResult", (), {"matched_count": 0})()

        def find_one(self, query):
            return {"pending_release_id": "123", "pending_recovery_token": "held"}

    class FakeGuild:
        def get_channel(self, channel_id):
            channel = FakeTextChannel()
            channel.guild = type("FakeGuildRef", (), {"id": 1})()
            return channel

    class FakeBot:
        db = {"bot_state": None}

        def __init__(self, collection):
            self.db = {"bot_state": collection}

        def get_guild(self, guild_id):
            return FakeGuild()

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    collection = FakeCollection()
    cog = github_updates.GitHubUpdates(FakeBot(collection))

    result = asyncio.run(cog.post_release("1", "2", sample_release(), force=True))

    assert result == "already_pending"
    assert len(collection.queries) == 2
    assert collection.queries[0]["pending_recovery_token"] == {"$exists": False}
    assert collection.queries[1]["pending_release_id"] == {"$in": [None, ""]}

 
@pytest.mark.parametrize("force", [False, True])
def test_post_release_does_not_replace_a_different_pending_release(monkeypatch, force):
    class FakeTextChannel:
        async def send(self, **kwargs):
            pytest.fail("A different pending release must never be overwritten.")

    class FakeCollection:
        def __init__(self):
            self.queries = []

        def update_one(self, query, update):
            self.queries.append(query)
            pending_filter = query.get("pending_release_id")
            if isinstance(pending_filter, dict) and "$in" in pending_filter:
                assert "456" not in pending_filter["$in"]
                return type("UpdateResult", (), {"matched_count": 0})()
            return type("UpdateResult", (), {"matched_count": 0})()

        def find_one(self, query):
            return {"pending_release_id": "456"}

    class FakeGuild:
        def get_channel(self, channel_id):
            channel = FakeTextChannel()
            channel.guild = type("FakeGuildRef", (), {"id": 1})()
            return channel

    class FakeBot:
        def __init__(self, collection):
            self.db = {"bot_state": collection}

        def get_guild(self, guild_id):
            return FakeGuild()

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    collection = FakeCollection()
    cog = github_updates.GitHubUpdates(FakeBot(collection))
    result = asyncio.run(cog.post_release("1", "2", sample_release(), force=force))
    assert result == "already_pending"
    assert collection.queries
    assert collection.queries[-1]["pending_release_id"] == {"$in": [None, ""]}


@pytest.mark.parametrize(
    "confirmation_result",
    [
        pytest.param(type("UpdateResult", (), {"matched_count": 0})(), id="zero-matched"),
        pytest.param(object(), id="missing-matched-count"),
    ],
)
def test_post_release_raises_when_sent_announcement_cannot_be_confirmed(monkeypatch, confirmation_result):
    class FakeTextChannel:
        def __init__(self):
            self.sent = []

        async def send(self, **kwargs):
            self.sent.append(kwargs)

    class FakeCollection:
        def __init__(self):
            self.updates = 0

        def update_one(self, query, update):
            self.updates += 1
            if self.updates == 1:
                return type("UpdateResult", (), {"matched_count": 1})()
            return confirmation_result

    class FakeGuild:
        def __init__(self, channel):
            self.channel = channel
            channel.guild = type("FakeGuildRef", (), {"id": 1})()

        def get_channel(self, channel_id):
            return self.channel if channel_id == 2 else None

    class FakeBot:
        def __init__(self, guild, collection):
            self.guild = guild
            self.db = {"bot_state": collection}

        def get_guild(self, guild_id):
            return self.guild if guild_id == 1 else None

    monkeypatch.setattr(github_updates.discord, "TextChannel", FakeTextChannel)
    channel = FakeTextChannel()
    collection = FakeCollection()
    cog = github_updates.GitHubUpdates(FakeBot(FakeGuild(channel), collection))
    with pytest.raises(RuntimeError, match="state could not be confirmed"):
        asyncio.run(cog.post_release("1", "2", sample_release()))
    assert len(channel.sent) == 1
    assert collection.updates == 2



def test_scheduler_does_not_log_raw_poll_exception_details(monkeypatch, capsys):
    sensitive_details = "https://api.github.com/private?token=do-not-log"

    class FakeBot:
        def __init__(self):
            self.db = object()
            self.closed_checks = 0

        async def wait_until_ready(self):
            return None

        def is_closed(self):
            self.closed_checks += 1
            return self.closed_checks > 2

    async def fail_poll():
        raise RuntimeError(sensitive_details)

    async def no_sleep(_seconds):
        return None

    bot = FakeBot()
    cog = github_updates.GitHubUpdates(bot)
    monkeypatch.setattr(cog, "poll_once", fail_poll)
    monkeypatch.setattr(github_updates.asyncio, "sleep", no_sleep)

    asyncio.run(cog.scheduler())

    output = capsys.readouterr().out
    assert "[GITHUB UPDATES] Poll failed (RuntimeError)" in output
    assert sensitive_details not in output



def test_scheduler_waits_for_mongo_initialization_before_first_poll(monkeypatch):
    class FakeBot:
        def __init__(self):
            self.db = None
            self.closed_checks = 0

        async def wait_until_ready(self):
            return None

        def is_closed(self):
            self.closed_checks += 1
            return self.closed_checks > 3

    bot = FakeBot()
    cog = github_updates.GitHubUpdates(bot)
    polls = []
    sleeps = 0

    async def no_sleep(_seconds):
        nonlocal sleeps
        sleeps += 1
        if bot.db is None:
            bot.db = object()

    async def record_poll():
        polls.append(True)

    monkeypatch.setattr(cog, "poll_once", record_poll)
    monkeypatch.setattr(github_updates.asyncio, "sleep", no_sleep)

    asyncio.run(cog.scheduler())

    assert bot.db is not None
    assert polls == [True]
    assert sleeps == 2
