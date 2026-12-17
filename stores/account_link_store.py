"""Durable, encrypted storage for optional Google-to-Discord account links.

The web routes must use the BotService boundary; this store is used only by
the in-process adapter. No plaintext Discord refresh token is persisted.
"""
from __future__ import annotations

import base64
import hashlib
import json
import binascii
import re
import secrets
from datetime import datetime, timezone, timedelta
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
        self._pending_collection = self._collection.database["account_link_pending"]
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
        self._pending_collection.create_index(
            "state_digest", unique=True, name="uniq_google_link_state"
        )
        self._pending_collection.create_index(
            "expires_at", expireAfterSeconds=0, name="ttl_google_link_pending"
        )

    @staticmethod
    def _state_digest(state):
        if (not isinstance(state, str) or not 32 <= len(state) <= 256
                or not state.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in state)):
            raise ValueError("Invalid Google link state")
        return hashlib.sha256(state.encode("ascii")).hexdigest()

    @staticmethod
    def _pending_aad(discord_user_id, state_digest):
        return f"nexus:google-link-pending:v1:{discord_user_id}:{state_digest}".encode("ascii")

    def create_pending_google_link(
        self, discord_user_id, state, nonce, code_verifier, refresh_token, expires_in=600
    ):
        """Store a one-time OAuth attempt; every secret remains encrypted at rest."""
        if not isinstance(discord_user_id, str) or not _DISCORD_ID_RE.fullmatch(discord_user_id):
            raise ValueError("Invalid Discord user ID")
        if (not isinstance(nonce, str) or not 32 <= len(nonce) <= 256
                or not nonce.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in nonce)):
            raise ValueError("Invalid Google OIDC nonce")
        if (not isinstance(code_verifier, str) or not 43 <= len(code_verifier) <= 128
                or re.fullmatch(r"[A-Za-z0-9._~-]+", code_verifier) is None):
            raise ValueError("Invalid Google PKCE verifier")
        if type(expires_in) is not int or not 60 <= expires_in <= 900:
            raise ValueError("Invalid pending-link lifetime")
        digest = self._state_digest(state)
        payload = json.dumps({
            "discord_refresh_token": refresh_token,
            "nonce": nonce,
            "code_verifier": code_verifier,
        }, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        nonce_bytes = secrets.token_bytes(12)
        ciphertext = self._cipher.encrypt(
            nonce_bytes, payload, self._pending_aad(discord_user_id, digest)
        )
        now = datetime.now(timezone.utc)
        self._pending_collection.insert_one({
            "state_digest": digest,
            "purpose": "link",
            "discord_user_id": discord_user_id,
            "nonce_digest": hashlib.sha256(nonce.encode("ascii")).hexdigest(),
            "payload": {
                "version": 1,
                "nonce": base64.urlsafe_b64encode(nonce_bytes).decode("ascii").rstrip("="),
                "ciphertext": base64.urlsafe_b64encode(ciphertext).decode("ascii").rstrip("="),
            },
            "created_at": now,
            "expires_at": now + timedelta(seconds=expires_in),
        })
        return digest

    def get_pending_google_nonce_digest(self, state):
        """Return only a hash for callback nonce comparison, never OAuth secrets."""
        digest = self._state_digest(state)
        record = self._pending_collection.find_one(
            {"state_digest": digest, "purpose": "link", "expires_at": {"$gt": datetime.now(timezone.utc)}},
            {"nonce_digest": 1},
        )
        return record.get("nonce_digest") if record else None

    def get_pending_google_discord_user_id(self, state):
        """Return the canonical Discord ID bound to an unexpired pending attempt."""
        digest = self._state_digest(state)
        record = self._pending_collection.find_one(
            {"state_digest": digest, "purpose": "link", "expires_at": {"$gt": datetime.now(timezone.utc)}},
            {"discord_user_id": 1},
        )
        return record.get("discord_user_id") if record else None

    def get_pending_google_code_verifier(self, state):
        """Return only the PKCE verifier needed for the server-side Google token exchange."""
        digest = self._state_digest(state)
        record = self._pending_collection.find_one({
            "state_digest": digest,
            "purpose": "link",
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not record:
            return None
        try:
            envelope = record["payload"]
            if not isinstance(envelope, dict) or envelope.get("version") != 1:
                raise ValueError("Unsupported pending payload")
            nonce_bytes = base64.urlsafe_b64decode(
                envelope["nonce"] + "=" * (-len(envelope["nonce"]) % 4)
            )
            ciphertext = base64.urlsafe_b64decode(
                envelope["ciphertext"] + "=" * (-len(envelope["ciphertext"]) % 4)
            )
            payload = json.loads(self._cipher.decrypt(
                nonce_bytes, ciphertext,
                self._pending_aad(record["discord_user_id"], digest),
            ).decode("ascii"))
        except Exception as exc:
            raise AccountLinkIntegrityError("Pending Google link could not be authenticated") from exc
        verifier = payload.get("code_verifier") if isinstance(payload, dict) else None
        if (not isinstance(verifier, str) or not 43 <= len(verifier) <= 128
                or re.fullmatch(r"[A-Za-z0-9._~-]+", verifier) is None):
            raise AccountLinkIntegrityError("Invalid pending Google PKCE verifier")
        return verifier

    def complete_pending_google_link(self, state, google_issuer, google_subject):
        """Atomically consume the state and finalize the account link exactly once."""
        digest = self._state_digest(state)
        record = self._pending_collection.find_one_and_delete({
            "state_digest": digest,
            "purpose": "link",
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not record:
            return None
        try:
            envelope = record["payload"]
            if not isinstance(envelope, dict) or envelope.get("version") != 1:
                raise ValueError("Unsupported pending payload")
            nonce_bytes = base64.urlsafe_b64decode(
                envelope["nonce"] + "=" * (-len(envelope["nonce"]) % 4)
            )
            ciphertext = base64.urlsafe_b64decode(
                envelope["ciphertext"] + "=" * (-len(envelope["ciphertext"]) % 4)
            )
            payload = json.loads(self._cipher.decrypt(
                nonce_bytes, ciphertext,
                self._pending_aad(record["discord_user_id"], digest),
            ).decode("ascii"))
        except Exception as exc:
            raise AccountLinkIntegrityError("Pending Google link could not be authenticated") from exc
        if not isinstance(payload, dict) or set(payload) != {
            "discord_refresh_token", "nonce", "code_verifier"
        }:
            raise AccountLinkIntegrityError("Invalid pending Google link payload")
        self.link_google_account(
            record["discord_user_id"], google_issuer, google_subject,
            payload["discord_refresh_token"],
        )
        return record["discord_user_id"]

    def create_pending_google_login(self, state, nonce, code_verifier, expires_in=600):
        """Persist an encrypted, expiring Google login challenge without an account ID."""
        if (not isinstance(nonce, str) or not 32 <= len(nonce) <= 256
                or not nonce.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in nonce)):
            raise ValueError("Invalid Google OIDC nonce")
        if (not isinstance(code_verifier, str) or not 43 <= len(code_verifier) <= 128
                or re.fullmatch(r"[A-Za-z0-9._~-]+", code_verifier) is None):
            raise ValueError("Invalid Google PKCE verifier")
        if type(expires_in) is not int or not 60 <= expires_in <= 900:
            raise ValueError("Invalid pending-login lifetime")
        digest = self._state_digest(state)
        sentinel = "__google_login__"
        payload = json.dumps(
            {"nonce": nonce, "code_verifier": code_verifier},
            separators=(",", ":"), ensure_ascii=True,
        ).encode("ascii")
        nonce_bytes = secrets.token_bytes(12)
        ciphertext = self._cipher.encrypt(
            nonce_bytes, payload, self._pending_aad(sentinel, digest)
        )
        now = datetime.now(timezone.utc)
        self._pending_collection.insert_one({
            "state_digest": digest,
            "purpose": "login",
            "discord_user_id": sentinel,
            "nonce_digest": hashlib.sha256(nonce.encode("ascii")).hexdigest(),
            "payload": {
                "version": 1,
                "nonce": base64.urlsafe_b64encode(nonce_bytes).decode("ascii").rstrip("="),
                "ciphertext": base64.urlsafe_b64encode(ciphertext).decode("ascii").rstrip("="),
            },
            "created_at": now,
            "expires_at": now + timedelta(seconds=expires_in),
        })
        return digest

    def _get_pending_google_login(self, state):
        digest = self._state_digest(state)
        record = self._pending_collection.find_one({
            "state_digest": digest,
            "purpose": "login",
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not record:
            return None
        try:
            envelope = record["payload"]
            if not isinstance(envelope, dict) or envelope.get("version") != 1:
                raise ValueError("Unsupported pending login payload")
            nonce_bytes = base64.urlsafe_b64decode(
                envelope["nonce"] + "=" * (-len(envelope["nonce"]) % 4)
            )
            ciphertext = base64.urlsafe_b64decode(
                envelope["ciphertext"] + "=" * (-len(envelope["ciphertext"]) % 4)
            )
            payload = json.loads(self._cipher.decrypt(
                nonce_bytes, ciphertext, self._pending_aad("__google_login__", digest)
            ).decode("ascii"))
        except Exception as exc:
            raise AccountLinkIntegrityError("Pending Google login could not be authenticated") from exc
        if not isinstance(payload, dict) or set(payload) != {"nonce", "code_verifier"}:
            raise AccountLinkIntegrityError("Invalid pending Google login payload")
        return record, payload

    def get_pending_google_login_nonce_digest(self, state):
        result = self._get_pending_google_login(state)
        return result[0].get("nonce_digest") if result else None

    def get_pending_google_login_code_verifier(self, state):
        result = self._get_pending_google_login(state)
        if not result:
            return None
        verifier = result[1].get("code_verifier")
        if (not isinstance(verifier, str) or not 43 <= len(verifier) <= 128
                or re.fullmatch(r"[A-Za-z0-9._~-]+", verifier) is None):
            raise AccountLinkIntegrityError("Invalid pending Google login PKCE verifier")
        return verifier

    def consume_pending_google_login(self, state):
        """Atomically consume a verified Google login challenge exactly once."""
        digest = self._state_digest(state)
        record = self._pending_collection.find_one_and_delete({
            "state_digest": digest,
            "purpose": "login",
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        return record is not None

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

    def unlink_google_account_if_refresh_token_matches(self, discord_user_id, expected_refresh_token):
        """Delete a link only if its refresh credential is still the one that failed.

        This compare-and-delete prevents a delayed invalid_grant response from
        unlinking a credential another concurrent request has already rotated.
        """
        current = self._collection.find_one({"_id": discord_user_id})
        if not current:
            return False
        envelope = current.get("discord_refresh_token")
        if self._decrypt(discord_user_id, envelope) != expected_refresh_token:
            return False
        result = self._collection.delete_one({
            "_id": discord_user_id,
            "discord_refresh_token": envelope,
        })
        return result.deleted_count == 1

    def unlink_google_account_by_discord_user_id(self, discord_user_id):
        """Remove the complete Google link using only the authenticated Discord ID."""
        result = self._collection.delete_one({"_id": discord_user_id})
        return result.deleted_count == 1

    def unlink_google_account(self, discord_user_id, google_issuer, google_subject):
        """Atomically remove the Google mapping and encrypted Discord credential."""
        result = self._collection.delete_one({
            "_id": discord_user_id,
            "google_issuer": google_issuer,
            "google_subject": google_subject,
        })
        return result.deleted_count == 1
