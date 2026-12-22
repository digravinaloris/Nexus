"""Standalone, authenticated API for storing and retrieving ticket transcripts.

The service is deliberately independent from Discord and the main Nexus Flask
application. A future bot-side adapter can call this API without importing the
bot process or sharing its Mongo client.
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
from datetime import datetime, timezone

from flask import Flask, jsonify, request
from pymongo import MongoClient


MAX_TRANSCRIPT_BYTES = 1_000_000
# JSON escaping can expand a 1 MB UTF-8 HTML document to roughly 6 MB.
MAX_REQUEST_BYTES = 6_100_000
_TRANSCRIPT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
_DISCORD_ID_RE = re.compile(r"^[0-9]{1,25}$")


def _valid_html_document(value) -> bool:
    if not isinstance(value, str) or not value.lstrip().lower().startswith("<!doctype html>"):
        return False
    try:
        return len(value.encode("utf-8")) <= MAX_TRANSCRIPT_BYTES
    except UnicodeEncodeError:
        return False


def _valid_api_key(value) -> bool:
    return (
        isinstance(value, str)
        and 32 <= len(value) <= 512
        and value.isascii()
        and all(33 <= ord(char) <= 126 for char in value)
    )


def create_app(*, config=None, collection=None) -> Flask:
    """Create the standalone service app.

    ``collection`` is injectable for tests or alternate persistence adapters.
    In normal operation the service uses its own Mongo URI and database; it does
    not reuse Nexus's bot database connection or import ``main.py``.
    """
    app = Flask(__name__)
    app.config.update(
        NEXUS_UTILS_API_KEY=os.environ.get("NEXUS_UTILS_API_KEY", ""),
        NEXUS_UTILS_MONGODB_URI=os.environ.get("NEXUS_UTILS_MONGODB_URI", ""),
        NEXUS_UTILS_DB_NAME=os.environ.get("NEXUS_UTILS_DB_NAME", "nexus_utils"),
        MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES,
    )
    if config:
        app.config.update(config)

    transcripts = collection
    if transcripts is None and app.config["NEXUS_UTILS_MONGODB_URI"]:
        client = MongoClient(app.config["NEXUS_UTILS_MONGODB_URI"], serverSelectionTimeoutMS=3000)
        app.extensions["nexus_utils_mongo_client"] = client
        transcripts = client[app.config["NEXUS_UTILS_DB_NAME"]]["ticket_transcripts"]
    app.extensions["nexus_utils_transcripts"] = transcripts

    @app.after_request
    def prevent_transcript_caching(response):
        """Ticket transcripts contain private data and must never be cached."""
        if request.path.startswith("/api/v1/transcripts"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.get("/")
    @app.get("/healthz")
    def health():
        return jsonify({"service": "nexus-utils", "status": "ok"})

    @app.get("/readyz")
    def readiness():
        """Report whether transcript persistence can currently serve requests."""
        if transcripts is None or not _valid_api_key(app.config.get("NEXUS_UTILS_API_KEY")):
            return jsonify({"service": "nexus-utils", "status": "not_ready"}), 503
        database = getattr(transcripts, "database", None)
        if database is not None:
            try:
                database.command("ping")
            except Exception:
                app.logger.warning("Nexus Utils readiness check failed")
                return jsonify({"service": "nexus-utils", "status": "not_ready"}), 503
        return jsonify({"service": "nexus-utils", "status": "ready"}), 200

    def authorized():
        configured_key = app.config.get("NEXUS_UTILS_API_KEY")
        supplied = request.headers.get("Authorization", "")
        if not _valid_api_key(configured_key):
            return False
        expected = f"Bearer {configured_key}"
        return hmac.compare_digest(supplied, expected)

    def unavailable():
        if not authorized():
            return jsonify({"error": "unauthorized"}), 401
        if transcripts is None:
            return jsonify({"error": "transcript storage unavailable"}), 503
        return None

    @app.post("/api/v1/transcripts")
    def create_transcript():
        error = unavailable()
        if error is not None:
            return error
        if not request.is_json:
            return jsonify({"error": "application/json required"}), 415
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid JSON body"}), 400

        guild_id = payload.get("guild_id")
        channel_id = payload.get("channel_id")
        ticket_name = payload.get("ticket_name")
        html = payload.get("html")
        if (
            not isinstance(guild_id, str)
            or not _DISCORD_ID_RE.fullmatch(guild_id)
            or not isinstance(channel_id, str)
            or not _DISCORD_ID_RE.fullmatch(channel_id)
            or not isinstance(ticket_name, str)
            or not ticket_name.strip()
            or len(ticket_name) > 100
            or not _valid_html_document(html)
        ):
            return jsonify({"error": "invalid transcript payload"}), 400

        transcript_id = secrets.token_urlsafe(24)
        created_at = datetime.now(timezone.utc)
        document = {
            "transcript_id": transcript_id,
            "guild_id": guild_id,
            "channel_id": channel_id,
            "ticket_name": ticket_name.strip(),
            "html": html,
            "created_at": created_at,
        }
        try:
            transcripts.insert_one(document)
        except Exception as exc:
            app.logger.error(
                "Nexus Utils transcript persistence failed (%s)", type(exc).__name__
            )
            return jsonify({"error": "transcript storage failed"}), 503
        return jsonify({
            "transcript_id": transcript_id,
            "created_at": created_at.isoformat(),
        }), 201

    @app.get("/api/v1/transcripts/<transcript_id>")
    def get_transcript(transcript_id):
        error = unavailable()
        if error is not None:
            return error
        if not _TRANSCRIPT_ID_RE.fullmatch(transcript_id):
            return jsonify({"error": "transcript not found"}), 404
        try:
            document = transcripts.find_one(
                {"transcript_id": transcript_id},
                {"_id": False, "transcript_id": True, "guild_id": True,
                 "channel_id": True, "ticket_name": True, "html": True,
                 "created_at": True},
            )
        except Exception as exc:
            app.logger.error(
                "Nexus Utils transcript retrieval failed (%s)", type(exc).__name__
            )
            return jsonify({"error": "transcript storage failed"}), 503
        if document is None:
            return jsonify({"error": "transcript not found"}), 404
        created_at = document.get("created_at")
        if hasattr(created_at, "isoformat"):
            document["created_at"] = created_at.isoformat()
        return jsonify(document), 200

    return app
