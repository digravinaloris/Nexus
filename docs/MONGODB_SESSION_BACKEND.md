# MongoDB-backed Flask sessions

The MongoDB session backend is **opt-in**. The normal Nexus runtime keeps its
existing Flask session behavior unless `NEXUS_SESSION_BACKEND=mongodb` is set.
This change does not configure secrets, alter a deployment, or enable the
backend by itself.

## Required environment

Set these values only in a staging environment after provisioning a dedicated
32-byte encryption key:

| Variable | Required | Default | Description |
|---|---:|---:|---|
| `NEXUS_SESSION_BACKEND` | Yes for opt-in | unset | Must be `mongodb`. |
| `NEXUS_SESSION_KEYRING_JSON` | Yes for opt-in | unset | JSON object mapping positive key versions to standard Base64-encoded 32-byte keys. |
| `NEXUS_SESSION_ACTIVE_KEY_VERSION` | No | `1` | Version used to encrypt new and refreshed sessions; it must exist in the keyring. |
| `NEXUS_SESSION_IDLE_TIMEOUT_SECONDS` | No | `1800` | Sliding idle timeout, from 60 to 86400 seconds. |
| `NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS` | No | `86400` | Absolute lifetime, from 300 to 604800 seconds. |

Example shape (replace the placeholder with a real Base64 value; do not commit
or log the key):

```dotenv
NEXUS_SESSION_BACKEND=mongodb
NEXUS_SESSION_KEYRING_JSON={"1":"<base64-encoded-32-byte-secret>"}
NEXUS_SESSION_ACTIVE_KEY_VERSION=1
NEXUS_SESSION_IDLE_TIMEOUT_SECONDS=1800
NEXUS_SESSION_ABSOLUTE_TIMEOUT_SECONDS=86400
```

Generate a key outside the repository, for example with
`openssl rand -base64 32`, and store it only in the hosting provider's secret
manager. Never reuse Flask's `SECRET_KEY` as the AES-GCM key.

## Startup and database readiness

The Flask server starts before Discord's `on_ready()` callback initializes
MongoDB. The session store therefore resolves the database lazily and creates
its indexes on the first storage operation, not while the web app is imported.

Before MongoDB is ready, requests that need an existing or new session fail
with HTTP 503 rather than falling back to an empty or client-side session.
Public pages that do not need a session remain available. Once MongoDB is
initialized, the store creates its unique session-hash, TTL, and expiry indexes
and continues normally.

The session collection is `discordbot.web_sessions`. The browser receives
only an opaque `__Host-nexus_session` identifier; the database stores its
SHA-256 digest and an AES-GCM encrypted payload. Serialized session payloads
are limited to 16 KiB by default (configurable from 1 KiB to 1 MiB when
constructing the interface). The adapter rejects oversized payloads before
encryption and oversized stored ciphertext before decryption, returning a
fail-closed service-unavailable response rather than persisting or processing
unbounded session data.

## Authenticated metadata and record compatibility

New session records use authenticated-data version 3 (aad_version: 3).
AES-GCM authentication binds the encrypted payload to the session digest,
encryption-key version, creation timestamp, absolute expiry, idle expiry, and
the exact revocation state (active or the integer revocation timestamp).
Revocation re-encrypts the existing payload with the timestamp in AAD v3 and
atomically writes that ciphertext together with revoked_at. Resetting a
revocation timestamp therefore fails AES-GCM authentication; deleting the
field makes the record ineligible for active-session lookup.

Existing version-1 and version-2 records remain readable for compatibility.
Records without an explicit aad_version are interpreted as version 1. When a
legacy session is next successfully saved or revoked, it is re-encrypted using
version 3. This upgrade is automatic and does not require manually editing
MongoDB documents. Documents must contain an explicit revoked_at field;
missing values fail closed and are never treated as active.

Do not change aad_version or lifecycle timestamps directly in MongoDB.
The record version describes the authenticated-data format, not the encryption
key version; key rotation remains controlled separately by the keyring and
NEXUS_SESSION_ACTIVE_KEY_VERSION.

## Key rotation

1. Add the new key under a new, never-reused positive version while retaining
   every old key that may still encrypt a live session.
2. Set `NEXUS_SESSION_ACTIVE_KEY_VERSION` to the new version.
3. Deploy the keyring and active version together in staging first.
4. Requests using old sessions re-encrypt their payload with the active key.
5. Remove an old key only after the maximum configured absolute session
   lifetime has elapsed and the old-key session population has been verified
   as expired or re-encrypted.

Losing an old key makes sessions encrypted with it unreadable. The adapter
fails closed with HTTP 503; it does not invent a replacement key.

## Rollout boundary

This backend is not enabled by default. Do not set the opt-in variables in
production until staging has validated OAuth login/callback, Google account
linking, logout/revocation, concurrent callbacks, MongoDB outage behavior,
key rotation, and restart/reconnect behavior. No production activation or
deployment is part of this implementation.
