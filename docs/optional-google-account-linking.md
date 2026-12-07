# Optional Google sign-in for linked Discord accounts

## Product behavior

Google linking is optional and is never part of first-time Discord sign-in.

- Discord remains the canonical Nexus identity and the default sign-in method.
- An authenticated user can open **Account settings** and explicitly start **Link Google**.
- The Google callback must prove the Google identity with OpenID Connect (issuer, audience, expiry, nonce, and verified immutable subject). Email addresses are not account identifiers.
- A linked user may choose **Continue with Google** on /login. An unlinked Google identity must never create a Nexus account or be matched by email.
- Unlinking Google requires a recent authenticated Discord session and CSRF protection. If unlinking would remove the only sign-in method, require Discord re-authentication first.
- Every authenticated dashboard request continues to validate the current Discord access token and current Discord guild permissions. Google authentication must not grant permissions by itself.

## Required persistence contract

The current Discord OAuth callback deliberately discards the refresh token. A Google-only sign-in therefore cannot safely be implemented by adding a Google button: Nexus needs a durable way to recover a Discord access token.

Add a dedicated account-link store behind the BotService boundary. The route layer must not import MongoDB, PyMongo, BSON, or nexus_runtime.core.

Each record is keyed by the immutable Discord user ID and contains:
- Google OIDC issuer and immutable subject, with a unique compound identity constraint.
- An authenticated-encryption envelope for the Discord refresh token.
- Envelope schema version, creation/update timestamps, and token rotation metadata. Key rotation will require a separately designed versioned keyring before production use.

Required invariants:
- Unique index on Discord user ID and unique index on (issuer, Google subject); one Google identity cannot link to multiple Discord accounts.
- Encrypt refresh tokens with AES-256-GCM using a dedicated, high-entropy DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY, never the Flask signing key. Use a fresh random nonce for every encryption and bind the Discord user ID plus schema/key version as associated data.
- Never store or log plaintext access/refresh tokens, Google authorization codes, ID tokens, or client secrets.
- Refresh-token rotation must be persisted atomically before a newly issued access token is used. On invalid_grant, revoke/remove the unusable credential and require Discord sign-in again.
- Storage errors fail closed. Do not silently fall back to browser cookies or in-memory storage.
- The Google subject mapping and refresh-token envelope must be updated/deleted atomically during link/unlink.
- Do not expose token material through BotService DTOs, audit events, templates, logs, or Worker responses.

## OAuth flow requirements

### Link Google
1. Require an authenticated Discord session and a valid CSRF-protected POST from account settings.
2. Start Google Authorization Code + PKCE with OpenID Connect scopes only (openid profile).
3. Store a one-time state and nonce server-side, bound to the current Discord user ID and session. Consume them atomically on callback.
4. Verify the Google ID token signature against Google's published keys and validate issuer, audience, expiry, nonce, and subject.
5. Reject an already-linked Google subject or a Discord user that already has a different Google link unless the user explicitly unlinks first.
6. Persist the unique subject mapping and encrypted Discord refresh token only after all checks succeed.

### Continue with Google
1. Run Google Authorization Code + PKCE and validate state, nonce, and the OIDC ID token.
2. Resolve the exact (issuer, subject) mapping. Do not use email fallback.
3. Decrypt the linked Discord refresh token only inside the server-side service boundary, exchange it with Discord, and validate the returned Discord identity equals the stored Discord user ID.
4. Rotate and persist any replacement refresh token atomically.
5. Create a fresh authenticated Nexus session with session-ID rotation and CSRF regeneration, then redirect to the normal server selector.
6. Continue using the normal Discord guild/permission checks. If refresh, identity validation, or storage fails, deny login and provide a Discord sign-in fallback.

## Configuration and rollout

Required environment variables (no defaults, no placeholder secrets accepted):
- GOOGLE_CLIENT_ID
- GOOGLE_CLIENT_SECRET
- GOOGLE_REDIRECT_URI
- DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY

Do not enable the Google login CTA until all required configuration, durable storage, unique indexes, encryption/decryption, refresh rotation, revocation, and failure-mode tests are present. No production secrets or provider credentials belong in the repository. Deployment and Google Cloud Console configuration are separate operator-approved steps.

## Cloudflare compatibility

The Worker route gate is default-deny. Google link, callback, unlink, and login routes must remain disabled there until the remote BotService contract supports atomic account-link operations and the Worker has a compatible encrypted durable store. Do not widen the Worker route allowlist as part of a UI-only change.

## Test matrix
- Optional linking: normal Discord login works with no Google configuration.
- Google CTA is absent when the provider is not configured or the current Discord account is not linked.
- State/nonce mismatch, replay, missing parameters, duplicate parameters, wrong audience/issuer, expired ID token, invalid signature, and callback account-switch attempts fail closed.
- Email collision does not link accounts.
- One Google subject cannot link to two Discord users; one Discord user cannot silently replace an existing link.
- CSRF and recent-auth checks protect link/unlink.
- Ciphertext differs across encryptions, decrypts only with the correct key/associated data, and plaintext never appears in MongoDB documents, browser cookies, logs, or audit records.
- Discord refresh-token rotation is atomic; invalid_grant and storage outages deny login without falling back to stale tokens.
- A valid Google login creates a fresh session and still enforces current Discord guild permissions.
- Discord login and dashboard behavior remain unchanged when Google is disabled.
- Worker route-gate tests prove all Google routes remain unavailable until the complete Worker storage contract is implemented.

## Implementation order
1. Add the durable encrypted account-link store and BotService contract with unit tests.
2. Add Discord refresh-token capture/rotation only after the encrypted store is available; preserve the current no-token-in-browser-session invariant.
3. Add optional account settings and Google link/unlink OAuth flow.
4. Add Google sign-in and the login-page CTA only after identity-to-Discord token recovery is tested end to end.
5. Add Worker support in a separate migration step; keep production deployment and Google provider setup out of this PR.