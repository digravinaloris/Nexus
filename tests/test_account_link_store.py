import base64

import mongomock
import pytest
from stores.account_link_store import (
    AccountLinkConflict,
    AccountLinkIntegrityError,
    AccountLinkStore,
    decode_encryption_key,
)

ISSUER = "https://accounts.google.com"
DISCORD_ID = "123456789012345678"
GOOGLE_SUB = "google-subject-123"
KEY = base64.urlsafe_b64encode(b"k" * 32).decode("ascii").rstrip("=")


def make_store():
    collection = mongomock.MongoClient().db.account_links
    store = AccountLinkStore(collection=collection, encryption_key=KEY)
    store.ensure_indexes()
    return store, collection


def test_key_requires_exactly_32_decoded_bytes():
    assert len(decode_encryption_key(KEY)) == 32
    with pytest.raises(ValueError):
        decode_encryption_key("not-a-key")
    with pytest.raises(ValueError):
        decode_encryption_key(base64.urlsafe_b64encode(b"short").decode("ascii"))


def test_link_persists_ciphertext_only_and_resolves_google_subject():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "discord-refresh-secret")
    document = collection.find_one({"_id": DISCORD_ID})
    assert document["google_issuer"] == ISSUER
    assert document["google_subject"] == GOOGLE_SUB
    assert "discord-refresh-secret" not in repr(document)
    assert store.find_discord_user_id(ISSUER, GOOGLE_SUB) == DISCORD_ID
    assert store.get_discord_refresh_token(DISCORD_ID) == "discord-refresh-secret"


def test_link_status_never_exposes_google_subject_or_token():
    store, _ = make_store()
    assert store.get_google_link_status(DISCORD_ID) == {"linked": False, "linked_at": None}
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-secret")
    status = store.get_google_link_status(DISCORD_ID)
    assert status["linked"] is True
    assert status["linked_at"] is not None
    assert "google_subject" not in status and "refresh_token" not in status


def test_each_encryption_uses_a_fresh_nonce():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-secret")
    first = collection.find_one({"_id": DISCORD_ID})["discord_refresh_token"]
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-secret")
    second = collection.find_one({"_id": DISCORD_ID})["discord_refresh_token"]
    assert first["nonce"] != second["nonce"]
    assert first["ciphertext"] != second["ciphertext"]


def test_google_identity_cannot_be_linked_to_two_discord_users():
    store, _ = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")
    with pytest.raises(AccountLinkConflict):
        store.link_google_account("223456789012345678", ISSUER, GOOGLE_SUB, "refresh-two")


def test_discord_account_cannot_silently_replace_google_link():
    store, _ = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")
    with pytest.raises(AccountLinkConflict):
        store.link_google_account(DISCORD_ID, ISSUER, "different-subject", "refresh-two")


def test_refresh_rotation_is_compare_and_swap():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")
    assert store.rotate_discord_refresh_token(DISCORD_ID, "refresh-one", "refresh-two")
    assert store.get_discord_refresh_token(DISCORD_ID) == "refresh-two"
    assert not store.rotate_discord_refresh_token(DISCORD_ID, "refresh-one", "refresh-three")


def test_unlink_after_failed_refresh_is_compare_and_delete():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")

    assert store.rotate_discord_refresh_token(DISCORD_ID, "refresh-one", "refresh-two")
    assert not store.unlink_google_account_if_refresh_token_matches(
        DISCORD_ID, "refresh-one"
    )
    assert store.get_discord_refresh_token(DISCORD_ID) == "refresh-two"

    assert store.unlink_google_account_if_refresh_token_matches(
        DISCORD_ID, "refresh-two"
    )
    assert collection.find_one({"_id": DISCORD_ID}) is None


def test_ciphertext_tampering_fails_closed():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")
    collection.update_one({"_id": DISCORD_ID}, {"$set": {"discord_refresh_token.ciphertext": "AAAA"}})
    with pytest.raises(AccountLinkIntegrityError):
        store.get_discord_refresh_token(DISCORD_ID)



def test_ciphertext_cannot_be_decrypted_with_a_different_key():
    collection = mongomock.MongoClient().db.account_links
    store = AccountLinkStore(collection=collection, encryption_key=KEY)
    store.ensure_indexes()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-secret")

    other_key = base64.urlsafe_b64encode(b"z" * 32).decode("ascii").rstrip("=")
    other_store = AccountLinkStore(collection=collection, encryption_key=other_key)
    with pytest.raises(AccountLinkIntegrityError):
        other_store.get_discord_refresh_token(DISCORD_ID)


def test_ciphertext_is_bound_to_the_discord_user_id():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-secret")
    document = collection.find_one({"_id": DISCORD_ID})
    # Copying the encrypted envelope to another account must not authenticate.
    collection.insert_one({
        "_id": "223456789012345678",
        "discord_refresh_token": document["discord_refresh_token"],
    })
    with pytest.raises(AccountLinkIntegrityError):
        store.get_discord_refresh_token("223456789012345678")



def test_pending_link_secrets_are_encrypted_and_state_is_one_time():
    store, collection = make_store()
    pending = collection.database["account_link_pending"]
    state = "s" * 48
    nonce = "n" * 48
    verifier = "v" * 64
    store.create_pending_google_link(
        DISCORD_ID, state, nonce, verifier, "refresh-secret"
    )
    record = pending.find_one({})
    assert state not in repr(record)
    assert nonce not in repr(record)
    assert verifier not in repr(record)
    assert "refresh-secret" not in repr(record)
    import hashlib
    assert store.get_pending_google_nonce_digest(state) == hashlib.sha256(
        nonce.encode("ascii")
    ).hexdigest()
    assert store.get_pending_google_code_verifier(state) == verifier
    assert store.complete_pending_google_link(state, ISSUER, GOOGLE_SUB) == DISCORD_ID
    assert store.complete_pending_google_link(state, ISSUER, GOOGLE_SUB) is None
    assert store.get_discord_refresh_token(DISCORD_ID) == "refresh-secret"


def test_pending_link_expires_and_cannot_be_consumed():
    from datetime import datetime, timezone, timedelta
    store, collection = make_store()
    pending = collection.database["account_link_pending"]
    state = "expired-state-" + ("x" * 40)
    store.create_pending_google_link(
        DISCORD_ID, state, "n" * 48, "v" * 64, "refresh-secret"
    )
    pending.update_one({}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    assert store.get_pending_google_nonce_digest(state) is None
    assert store.get_pending_google_code_verifier(state) is None
    assert store.complete_pending_google_link(state, ISSUER, GOOGLE_SUB) is None


def test_pending_link_rejects_replayed_state_and_bad_inputs():
    store, _ = make_store()
    with pytest.raises(ValueError):
        store.create_pending_google_link(DISCORD_ID, "short", "n" * 48, "v" * 64, "refresh")
    with pytest.raises(ValueError):
        store.create_pending_google_link(DISCORD_ID, "s" * 48, "n" * 48, "bad verifier", "refresh")


def test_unlink_removes_the_complete_link_record():
    store, collection = make_store()
    store.link_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB, "refresh-one")
    assert store.unlink_google_account(DISCORD_ID, ISSUER, GOOGLE_SUB)
    assert collection.find_one({"_id": DISCORD_ID}) is None
    assert store.find_discord_user_id(ISSUER, GOOGLE_SUB) is None



def test_pending_google_login_is_encrypted_purpose_scoped_and_one_time():
    import hashlib

    store, collection = make_store()
    state = "google-login-state-0123456789abcdef"
    nonce = "google-login-nonce-0123456789abcdef"
    verifier = "v" * 64
    digest = store.create_pending_google_login(state, nonce, verifier)
    record = collection.database["account_link_pending"].find_one({"state_digest": digest})
    assert record["purpose"] == "login"
    assert nonce not in repr(record)
    assert verifier not in repr(record)
    assert store.get_pending_google_nonce_digest(state) is None
    assert store.get_pending_google_login_nonce_digest(state) == hashlib.sha256(
        nonce.encode("ascii")
    ).hexdigest()
    assert store.get_pending_google_login_code_verifier(state) == verifier
    assert store.consume_pending_google_login(state) is True
    assert store.consume_pending_google_login(state) is False
