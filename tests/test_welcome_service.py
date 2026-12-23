import asyncio
from types import SimpleNamespace

import discord

from services import welcome


def make_member():
    guild = SimpleNamespace(id=456, name="Example Server", member_count=12)
    return SimpleNamespace(
        mention="<@123>",
        display_name="Loris",
        guild=guild,
        id=123,
        display_avatar=SimpleNamespace(
            replace=lambda **kwargs: SimpleNamespace(url="https://cdn.example/avatar.png")
        ),
    )


def test_format_welcome_message_replaces_only_supported_placeholders():
    member = make_member()

    result = welcome.format_welcome_message(
        "{user} | {username} | {server} | {count} | {unknown}",
        member,
    )

    assert result == "<@123> | Loris | Example Server | 12 | {unknown}"


def test_format_welcome_message_uses_default_for_empty_template():
    assert welcome.format_welcome_message("", make_member()) == (
        "<@123> Welcome to Example Server!"
    )


def test_format_welcome_message_respects_discord_message_limit():
    result = welcome.format_welcome_message("x" * 2500, make_member())

    assert len(result) == 2000


def test_send_welcome_still_sends_text_when_banner_generation_fails(monkeypatch):
    member = make_member()
    sent = {}

    class FakeChannel:
        async def send(self, **kwargs):
            sent.update(kwargs)

    def fail_download(_url):
        raise RuntimeError("private transport detail")

    monkeypatch.setattr(welcome, "download_avatar", fail_download)

    asyncio.run(welcome.send_welcome(member, FakeChannel(), include_banner=True))

    assert sent["content"] == "<@123> Welcome to Example Server!"
    assert "file" not in sent
    assert isinstance(sent["allowed_mentions"], discord.AllowedMentions)


def test_send_welcome_can_skip_banner_generation(monkeypatch):
    member = make_member()
    sent = {}

    class FakeChannel:
        async def send(self, **kwargs):
            sent.update(kwargs)

    def unexpected_download(_url):
        raise AssertionError("avatar download should be skipped")

    monkeypatch.setattr(welcome, "download_avatar", unexpected_download)

    asyncio.run(welcome.send_welcome(member, FakeChannel(), include_banner=False))

    assert sent["content"] == "<@123> Welcome to Example Server!"
    assert "file" not in sent
