import hashlib

import pytest

from web.google_oauth import (
    GOOGLE_ISSUER,
    GoogleIdentityError,
    validate_google_id_token_claims,
)


def valid_claims():
    return {
        "iss": GOOGLE_ISSUER,
        "sub": "google-subject-123",
        "aud": "google-client-id",
        "azp": "google-client-id",
        "exp": 2_000_000_100,
        "iat": 2_000_000_000,
        "nonce": "nonce-value-for-this-attempt",
        "email": "not-used@example.invalid",
    }


def nonce_digest(claims):
    return hashlib.sha256(claims["nonce"].encode()).hexdigest()


def test_verified_claims_return_only_canonical_identity():
    claims = valid_claims()
    assert validate_google_id_token_claims(
        claims,
        audience="google-client-id",
        expected_nonce_digest=nonce_digest(claims),
        now=2_000_000_000,
    ) == {"issuer": GOOGLE_ISSUER, "subject": "google-subject-123"}


@pytest.mark.parametrize("issuer", ["accounts.google.com", GOOGLE_ISSUER])
def test_legacy_and_canonical_google_issuer_are_normalized(issuer):
    claims = valid_claims()
    claims["iss"] = issuer
    assert validate_google_id_token_claims(
        claims,
        audience="google-client-id",
        expected_nonce_digest=nonce_digest(claims),
        now=2_000_000_000,
    )["issuer"] == GOOGLE_ISSUER


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("iss", "https://attacker.example"),
        ("sub", ""),
        ("aud", "another-client"),
        ("azp", "another-client"),
        ("exp", 1_999_999_999),
        ("iat", 2_000_000_100),
        ("exp", 10 ** 1000),
    ],
)
def test_invalid_identity_claims_are_rejected(field, value):
    claims = valid_claims()
    claims[field] = value
    with pytest.raises(GoogleIdentityError):
        validate_google_id_token_claims(
            claims,
            audience="google-client-id",
            expected_nonce_digest=nonce_digest(valid_claims()),
            now=2_000_000_000,
        )


def test_nonce_mismatch_is_rejected():
    claims = valid_claims()
    with pytest.raises(GoogleIdentityError, match="nonce"):
        validate_google_id_token_claims(
            claims,
            audience="google-client-id",
            expected_nonce_digest=hashlib.sha256(b"another-nonce").hexdigest(),
            now=2_000_000_000,
        )


def test_email_is_not_part_of_the_resolved_identity():
    claims = valid_claims()
    first = validate_google_id_token_claims(
        claims, audience="google-client-id",
        expected_nonce_digest=nonce_digest(claims), now=2_000_000_000,
    )
    claims["email"] = "different@example.invalid"
    second = validate_google_id_token_claims(
        claims, audience="google-client-id",
        expected_nonce_digest=nonce_digest(claims), now=2_000_000_000,
    )
    assert first == second



def test_multiple_audiences_require_matching_authorized_party():
    claims = valid_claims()
    claims["aud"] = ["google-client-id", "another-client"]
    claims.pop("azp")
    with pytest.raises(GoogleIdentityError, match="authorized party"):
        validate_google_id_token_claims(
            claims,
            audience="google-client-id",
            expected_nonce_digest=nonce_digest(claims),
            now=2_000_000_000,
        )
