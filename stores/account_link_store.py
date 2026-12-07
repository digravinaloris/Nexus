"""Durable, encrypted storage for optional Google-to-Discord account links.

The web routes must use the BotService boundary; this store is used only by
the in-process adapter. No plaintext Discord refresh token is persisted.
"""
from __future__ import annotations

import base64
import binascii
import re
import secrets
from datetime import datetime, timezone
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pymongo.errors import DuplicateKeyError

from nexus_runtime.core import col

_GOOGLE_ISSUER = "https://accounts.google.com"
_DISCORD_ID_RE = re.compile(r"^[0-9]{17,20}$")
_MAX_REFRESH_TOKEN_LENGTH = 4096
_ENVELOPE_VERSION = 1


class AccountLinkError(RuntimeError):
    """Base error for account-link storage failures."""


class AccountLinkConflict(AccountLinkError):
    """The Discord or Google identity is already linked elsewhere."""


class AccountLinkIntegrityError(AccountLinkError):
    """Stored ciphertext cannot be authenticated or decoded."""


def decode_encryption_key(value: str) -> bytes:
    """Decode a canonical URL-safe base64 key and require exactly 32 bytes."""
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError("A 32-byte URL-safe base64 encryption key is required")
    try:
        raw = base64.b64decode(value.encode("ascii") + b"=" * (-len(value) % 4),
                               altchars=b"-_", validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise ValueError("Invalid account-link encryption key") from exc
    if len(raw) != 32:
        raise ValueError("Account-link encryption key must decode to 32 bytes")
    return raw


class AccountLinkStore:
    """Mongo-backed account-link storage with authenticated encryption."""

    def __init__(self, collection=None, encryption_key: Optional[str] = None):
        self._collection = collection if collection is not None else col.account_links
        if encryption_key is None:
            import os
            encryption_key = os.environ.get("DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY", "")
        self._key = decode_encryption_key(encryption_key)
        self._cipher = AESGCM(self._key)

    @staticmethod
    def _validate_identity(discord_user_id, google_issuer, google_subject):
        if not isinstance(discord_user_id, str) or not _DISCORD_ID_RE.fullmatch(discord_user_id):
            raise ValueError("Invalid Discord user ID")
        if google_issuer != _GOOGLE_ISSUER:
            raise ValueError("Unsupported Google identity issuer")
        if (not isinstance(google_subject, str) or not google_subject
                or len(google_subject) > 255 or not google_subject.isascii()):
            raise ValueError("Invalid Google subject")

    @staticmethod
    def _associated_data(discord_user_id):
        return f"nexus:discord-refresh:v{_ENVELOPE_VERSION}:{discord_user_id}".encode("ascii")

    def _encrypt(self, discord_user_id, refresh_token):
        if (not isinstance(refresh_token, str) or not refresh_token
                or len(refresh_token) > _MAX_REFRESH_TOKEN_LENGTH
                or not refresh_token.isascii()
                or any(ord(char) < 33 or ord(char) > 126 for char in refresh_token)):
            raise ValueError("Invalid Discord refresh token")
        nonce = secrets.token_bytes(12)
        ciphertext = self._cipher.encrypt(
            nonce, refresh_token.encode("ascii"), self._associated_data(discord_user_id)
        )
        return {
            "version": _ENVELOPE_VERSION,
            "nonce": base64.urlsafe_b64encode(nonce).decode("ascii").rstrip("="),
            "ciphertext": base64.urlsafe_b64encode(ciphertext).decode("ascii").rstrip("="),
        }

    def _decrypt(self, discord_user_id, envelope):
        if not isinstance(envelope, dict) or envelope.get("version") != _ENVELOPE_VERSION:
            raise AccountLinkIntegrityError("Unsupported refresh-token envelope")
        try:
            nonce = base64.urlsafe_b64decode(envelope["nonce"] + "=" * (-len(envelope["nonce"]) % 4))
            ciphertext = base64.urlsafe_b64decode(
                envelope["ciphertext"] + "=" * (-len(envelope["ciphertext"]) % 4)
            )
            if len(nonce) != 12 or not ciphertext:
                raise ValueError("Invalid encrypted envelope")
            plaintext = self._cipher.decrypt(
                nonce, ciphertext, self._associated_data(discord_user_id)
            ).decode("ascii")
        except Exception as exc:
            raise AccountLinkIntegrityError("Refresh-token authentication failed") from exc
        if not plaintext or len(plaintext) > _MAX_REFRESH_TOKEN_LENGTH:
            raise AccountLinkIntegrityError("Invalid decrypted refresh token")
        return plaintext

    def ensure_indexes(self):
        """Create uniqueness constraints before account-link writes are accepted."""
        self._collection.create_index(
            [("google_issuer", 1), ("google_subject", 1)],
            unique=True,
            name="uniq_google_identity",
        )

    def link_google_account(self, discord_user_id, google_issuer, google_subject, refresh_token):
        """Create or refresh the same existing link; never silently replace identities."""
        self._validate_identity(discord_user_id, google_issuer, google_subject)
        envelope = self._encrypt(discord_user_id, refresh_token)
        existing = self._collection.find_one({"_id": discord_user_id})
        if existing:
            if (existing.get("google_issuer"), existing.get("google_subject")) != (
                google_issuer, google_subject
            ):
                raise AccountLinkConflict("This Discord account already has a Google link")
            result = self._collection.update_one(
                {"_id": discord_user_id, "google_issuer": google_issuer,
                 "google_subject": google_subject},
                {"$set": {"discord_refresh_token": envelope, "updated_at": datetime.now(timezone.utc)}},
            )
            if result.matched_count != 1:
                raise AccountLinkConflict("Account link changed concurrently")
            return
        try:
            self._collection.insert_one({
                "_id": discord_user_id,
                "google_issuer": google_issuer,
                "google_subject": google_subject,
                "discord_refresh_token": envelope,
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            })
        except DuplicateKeyError as exc:
            # Duplicate-key errors are deliberately normalized; callers must not
            # disclose whether a Google identity belongs to another Discord user.
            if self._collection.find_one({"_id": discord_user_id}) is not None:
                raise AccountLinkConflict("Discord account already linked") from exc
            raise AccountLinkConflict("Google identity already linked") from exc

    def get_google_link_status(self, discord_user_id):
        """Return safe account-settings metadata without subject or token material."""
        record = self._collection.find_one({"_id": discord_user_id}, {"created_at": 1})
        if not record:
            return {"linked": False, "linked_at": None}
        return {"linked": True, "linked_at": record.get("created_at")}

    def find_discord_user_id(self, google_issuer, google_subject):
        """Resolve only the canonical Discord ID; never return token material."""
        if google_issuer != _GOOGLE_ISSUER or not isinstance(google_subject, str):
            return None
        record = self._collection.find_one(
            {"google_issuer": google_issuer, "google_subject": google_subject},
            {"_id": 1},
        )
        return record.get("_id") if record else None

    def get_discord_refresh_token(self, discord_user_id):
        """Decrypt a token for the server-side Discord refresh exchange only."""
        record = self._collection.find_one({"_id": discord_user_id})
        if not record:
            return None
        return self._decrypt(discord_user_id, record.get("discord_refresh_token"))

    def rotate_discord_refresh_token(self, discord_user_id, previous_token, replacement_token):
        """Compare-and-swap a rotated token so concurrent refreshes cannot overwrite."""
        current = self._collection.find_one({"_id": discord_user_id})
        if not current:
            return False
        previous = current.get("discord_refresh_token")
        if self._decrypt(discord_user_id, previous) != previous_token:
            return False
        replacement = self._encrypt(discord_user_id, replacement_token)
        result = self._collection.update_one(
            {"_id": discord_user_id, "discord_refresh_token": previous},
            {"$set": {"discord_refresh_token": replacement, "updated_at": datetime.now(timezone.utc)}},
        )
        return result.modified_count == 1

    def unlink_google_account(self, discord_user_id, google_issuer, google_subject):
        """Atomically remove the Google mapping and encrypted Discord credential."""
        result = self._collection.delete_one({
            "_id": discord_user_id,
            "google_issuer": google_issuer,
            "google_subject": google_subject,
        })
        return result.deleted_count == 1
