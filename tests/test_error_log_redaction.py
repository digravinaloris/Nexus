"""Regression tests for redaction of provider and database errors in logs."""

import asyncio
import builtins
import types

import discord
import yaml

from localization import i18n
from services import discord_logging
from stores import sanctions_store


SENSITIVE_DETAILS = "mongodb://private-user:private-password@db.internal"


def test_locale_yaml_error_does_not_log_parser_details(monkeypatch, capsys):
    def fail_open(*args, **kwargs):
        raise yaml.YAMLError(SENSITIVE_DETAILS)

    monkeypatch.setattr(builtins, "open", fail_open)
    assert i18n._load_locale_file("private.yml") == {}
    output = capsys.readouterr().out
    assert "Failed to parse locale file (YAMLError)" in output
    assert SENSITIVE_DETAILS not in output


def test_sanction_stats_failure_does_not_log_database_error(monkeypatch, capsys):
    class FailingSanctions:
        def aggregate(self, pipeline):
            raise RuntimeError(SENSITIVE_DETAILS)

    monkeypatch.setattr(sanctions_store, "col", types.SimpleNamespace(sanctions=FailingSanctions()))
    assert sanctions_store.get_sanction_stats("123", days=1) == []
    output = capsys.readouterr().out
    assert "[STATS] Failed to aggregate sanctions (RuntimeError)" in output
    assert SENSITIVE_DETAILS not in output


def test_webhook_creation_failure_does_not_log_http_details(monkeypatch, capsys):
    secret = "https://discord.example/api/webhooks/private-token"

    class SensitiveHTTPException(discord.HTTPException):
        def __init__(self):
            Exception.__init__(self, secret)

        def __str__(self):
            return secret

    class Channel:
        id = 456

        async def create_webhook(self, **kwargs):
            raise SensitiveHTTPException()

    guild = types.SimpleNamespace(id=123)
    monkeypatch.setattr(discord_logging, "get_config", lambda guild_id: {})
    assert asyncio.run(discord_logging.get_or_create_log_webhook(guild, Channel())) is None
    output = capsys.readouterr().out
    assert "[WEBHOOK] Failed to create log webhook in guild 123 (SensitiveHTTPException)" in output
    assert secret not in output
