"""Small authenticated client for the standalone Nexus Utils transcript API.

The archive is an optional secondary destination. Ticket close must continue
working when this service is not configured or temporarily unavailable.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

import requests


_TRANSCRIPT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_MAX_TRANSCRIPT_BYTES = 1_000_000


def _valid_html_document(value):
    if not isinstance(value, str) or not value.lstrip().lower().startswith("<!doctype html>"):
        return False
    try:
        return len(value.encode("utf-8")) <= _MAX_TRANSCRIPT_BYTES
    except UnicodeEncodeError:
        return False


class NexusUtilsError(RuntimeError):
    """Nexus Utils is unavailable or rejected a transcript upload."""


def _configuration():
    base_url = os.environ.get("NEXUS_UTILS_URL", "").strip().rstrip("/")
    api_key = os.environ.get("NEXUS_UTILS_API_KEY", "")
    if not base_url and not api_key:
        return None
    if not base_url or not isinstance(api_key, str) or not 32 <= len(api_key) <= 512:
        raise NexusUtilsError("Incomplete Nexus Utils configuration")
    if not api_key.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in api_key):
        raise NexusUtilsError("Invalid Nexus Utils API key configuration")
    try:
        parsed = urlsplit(base_url)
        port = parsed.port
    except ValueError as exc:
        raise NexusUtilsError("Invalid Nexus Utils URL") from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise NexusUtilsError("Nexus Utils URL must be a clean HTTPS origin")
    return base_url, api_key


def upload_ticket_transcript_to_utils(*, guild_id, channel_id, ticket_name, html):
    """Upload a ticket transcript and return its opaque archive identifier.

    Returns None when the optional service has not been configured.
    Never follows redirects or includes credentials in raised error messages.
    """
    config = _configuration()
    if config is None:
        return None
    if (
        not isinstance(guild_id, str)
        or not guild_id.isdigit()
        or not isinstance(channel_id, str)
        or not channel_id.isdigit()
        or not isinstance(ticket_name, str)
        or not ticket_name.strip()
        or len(ticket_name) > 100
        or not _valid_html_document(html)
    ):
        raise NexusUtilsError("Invalid ticket transcript payload")

    base_url, api_key = config
    try:
        response = requests.post(
            f"{base_url}/api/v1/transcripts",
            json={
                "guild_id": guild_id,
                "channel_id": channel_id,
                "ticket_name": ticket_name.strip(),
                "html": html,
            },
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=(3, 8),
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise NexusUtilsError("Nexus Utils request failed") from exc
    if response.status_code != 201:
        raise NexusUtilsError("Nexus Utils rejected transcript upload")
    try:
        payload = response.json()
    except (ValueError, TypeError) as exc:
        raise NexusUtilsError("Nexus Utils returned invalid JSON") from exc
    transcript_id = payload.get("transcript_id") if isinstance(payload, dict) else None
    if not isinstance(transcript_id, str) or not _TRANSCRIPT_ID_RE.fullmatch(transcript_id):
        raise NexusUtilsError("Nexus Utils returned an invalid transcript identifier")
    return transcript_id
