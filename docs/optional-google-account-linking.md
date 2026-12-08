# Optional Google sign-in for linked Discord accounts

## Product behavior

- Discord remains the canonical Nexus identity and the default sign-in method.
- Google linking is optional and is started only from authenticated **Account settings**.
- Linking always begins with a fresh Discord authorization using PKCE and the `identify guilds` scopes. Nexus verifies that the returned Discord user ID is the same account already signed in.
- Google sign-in uses the same configured Google redirect URI as account linking. The login button appears only when Google client ID and redirect URI are configured; an unlinked Google identity receives a sign-in-with-Discord instruction and never creates a new Nexus account.
- Google identities are resolved only by the verified `(issuer, sub)` pair. Email is never used for account matching.
- Unlinking always requires a fresh Discord authorization and removes the Google mapping and encrypted refresh credential. Discord remains available as the recovery method.

## Persistence and cryptography

The BotService boundary owns access to the Mongo-backed store. Web routes never import MongoDB or read plaintext refresh tokens.

- Account links are keyed by immutable Discord user ID.
- A unique compound index protects Google `issuer + subject`; a separate unique index protects one-time OAuth state digests.
- Discord refresh tokens are encrypted with AES-256-GCM using a dedicated, high-entropy `DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY`, never the Flask session key.
- Each encryption uses a fresh 96-bit nonce. Associated data binds the encrypted payload to its Discord user ID and envelope version.
- Pending Google link and login challenges are purpose-separated, expire after 10 minutes, store only a SHA-256 state digest, and encrypt the nonce and PKCE verifier. Link challenges additionally encrypt the Discord refresh token.
- Pending challenges are consumed atomically. Replayed callbacks cannot complete a second association or login.
- Refresh-token rotation uses compare-and-swap. A replacement token is persisted before its access token is returned to the web route. If Discord returns `invalid_grant`, the unusable link record is deleted and the user must sign in with Discord and link again.
- The refresh token is never placed in a browser session, cookie, template, audit event, or log. The refresh-token exchange adapter returns only the short-lived access token, expiry, and verified Discord user profile.

## OAuth flows

### Link Google

1. An authenticated user submits a CSRF-protected action on `/account`.
2. Nexus redirects to Discord for fresh authorization with PKCE and `identify guilds`.
3. The callback validates Discord state, PKCE, and that the returned user ID matches the signed-in Discord account.
4. Nexus encrypts the Discord refresh token in an expiring pending record and redirects to Google Authorization Code + PKCE with `openid`.
5. Google returns to `/account/google/callback`. Nexus verifies Google's ID-token signature, issuer, audience, timestamps, nonce, and immutable subject.
6. Nexus atomically consumes the pending state and persists the unique subject mapping plus encrypted refresh token.

### Sign in with Google

1. `/login/google` creates an expiring, encrypted, one-time state/nonce/PKCE challenge and redirects to Google with the `openid` scope.
2. The shared Google callback verifies the ID-token signature and all required OIDC claims.
3. Nexus atomically consumes the login challenge and resolves the exact Google issuer/subject mapping. No email lookup or account creation occurs.
4. The in-process service decrypts the Discord refresh token internally, exchanges it with Discord, and verifies that `/users/@me` returns the canonical Discord ID from the mapping.
5. The service compare-and-swap rotates the refresh token before returning a short-lived access token and safe profile DTO.
6. Nexus rotates the session identifier, creates a fresh session and CSRF token, then redirects to the normal server selector. Existing Discord guild-permission checks remain in force.

### Unlink Google

1. An authenticated user submits a CSRF-protected unlink action on `/account`.
2. Nexus requires fresh Discord OAuth authorization with PKCE.
3. The callback verifies the same Discord user ID and then deletes the link record and encrypted refresh token.
4. The user returns to account settings with Discord sign-in intact.

## Configuration and rollout

Required environment variables:

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REDIRECT_URI` — register the exact public URL ending in `/account/google/callback` in the Google OAuth client.
- `DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY` — URL-safe base64 encoding of exactly 32 random bytes.

The Google provider and production secrets are configured separately by an operator. No credentials, Google Cloud Console changes, or deployment are included in this PR. If the encryption key is missing or invalid, account-link storage fails closed.

## Cloudflare compatibility

Google routes and account-link operations are not enabled in the Cloudflare Worker. Its route gate remains default-deny for these paths until the remote BotService contract and encrypted durable store implement the same atomic storage and refresh-token guarantees. This PR does not widen the Worker route allowlist.

## Tests

- Encryption, AAD binding, nonce uniqueness, duplicate identity conflicts, refresh-token compare-and-swap, unlink, TTL expiry, purpose separation, and one-time state consumption.
- Google OIDC issuer, audience, authorized party, timestamps, subject, and nonce validation; email changes do not affect identity.
- Account page authentication, CSRF, Discord reauthorization, identity matching, Google callback, Google login session restoration, and unlink reauthorization.
- Existing application and Cloudflare spike test suites continue to run in CI.

## Remaining rollout gates

- Configure the Google OAuth client and exact redirect URI in the provider console.
- Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `DISCORD_REFRESH_TOKEN_ENCRYPTION_KEY` in the production secret store.
- Run a production-like OAuth smoke test before enabling the Google CTA in production.
- Implement a separate Cloudflare durable-store and signed BotService contract before exposing any Google routes on Workers.
