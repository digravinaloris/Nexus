"""Google OpenID Connect token verification helpers.

Email claims are deliberately ignored: Nexus binds Google identities only by
the cryptographically verified issuer and subject pair.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from typing import Any, Dict

GOOGLE_ISSUER = "https://accounts.google.com"
_SUBJECT_RE = re.compile(r"^[A-Za-z0-9_-]{1,255}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class GoogleIdentityError(ValueError):
    """The Google identity token or its required claims are invalid."""


def validate_google_id_token_claims(
    claims: Dict[str, Any],
    *,
    audience: str,
    expected_nonce_digest: str,
    now: float | None = None,
) -> Dict[str, str]:
    """Validate verified OIDC claims and return only canonical issuer + subject.

    Signature verification must happen before calling this function.
    """
    if not isinstance(claims, dict) or not audience:
        raise GoogleIdentityError("Invalid Google identity claims")
    issuer = claims.get("iss")
    if issuer == "accounts.google.com":
        issuer = GOOGLE_ISSUER
    if issuer != GOOGLE_ISSUER:
        raise GoogleIdentityError("Invalid Google token issuer")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not _SUBJECT_RE.fullmatch(subject):
        raise GoogleIdentityError("Invalid Google subject")

    aud = claims.get("aud")
    if isinstance(aud, str):
        audiences = [aud]
    elif isinstance(aud, list) and all(isinstance(item, str) for item in aud):
        audiences = aud
    else:
        raise GoogleIdentityError("Invalid Google token audience")
    if audience not in audiences:
        raise GoogleIdentityError("Google token was issued for another client")
    authorized_party = claims.get("azp")
    if (
        (len(audiences) > 1 and authorized_party != audience)
        or (authorized_party is not None and authorized_party != audience)
    ):
        raise GoogleIdentityError("Invalid Google authorized party")

    current_time = time.time() if now is None else now
    expiration = claims.get("exp")
    issued_at = claims.get("iat")
    def valid_number(value):
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and (isinstance(value, int) or value == value and value not in (float("inf"), float("-inf")))
        )

    if (
        not valid_number(expiration)
        or expiration <= current_time
        or expiration > current_time + 24 * 60 * 60
        or not valid_number(issued_at)
        or issued_at < current_time - 24 * 60 * 60
        or issued_at > current_time + 60
    ):
        raise GoogleIdentityError("Expired or invalid Google token timestamps")

    nonce = claims.get("nonce")
    if (
        not isinstance(nonce, str)
        or not 1 <= len(nonce) <= 256
        or not isinstance(expected_nonce_digest, str)
        or not _DIGEST_RE.fullmatch(expected_nonce_digest)
    ):
        raise GoogleIdentityError("Invalid Google OIDC nonce")
    actual_nonce_digest = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(actual_nonce_digest, expected_nonce_digest):
        raise GoogleIdentityError("Google OIDC nonce mismatch")

    return {"issuer": GOOGLE_ISSUER, "subject": subject}


def verify_google_id_token(
    encoded_token: str,
    *,
    audience: str,
    expected_nonce_digest: str,
) -> Dict[str, str]:
    """Verify Google's JWT signature and standard claims, then enforce Nexus claims."""
    if not isinstance(encoded_token, str) or not 1 <= len(encoded_token) <= 16384:
        raise GoogleIdentityError("Invalid Google identity token")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import id_token

        claims = id_token.verify_oauth2_token(
            encoded_token, Request(), audience=audience
        )
    except Exception as exc:
        raise GoogleIdentityError("Google identity token verification failed") from exc
    return validate_google_id_token_claims(
        claims,
        audience=audience,
        expected_nonce_digest=expected_nonce_digest,
    )
