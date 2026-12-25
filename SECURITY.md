# Security Policy

Nexus is a hobby project maintained by a single developer. This document explains what's covered, how to report a vulnerability, and what security measures are already in place.

## Supported Versions

The latest stable GitHub release and the current `main` branch are supported. Security fixes are developed against `main` and included in a subsequent stable release. If you use an older release, update to the latest stable version before reporting an issue.

## Reporting a Vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.** Publicly disclosing a bug before a fix is live puts every server running the bot at risk.

Instead:

1. Use GitHub's private vulnerability reporting: go to the repository's **Security** tab → **Report a vulnerability**, or
2. Contact the maintainer directly via Discord DM.

When reporting, please include:
- A description of the vulnerability and its potential impact
- Steps to reproduce it (proof-of-concept code or requests are welcome)
- Any suggested fix, if you have one

This is a solo-maintained hobby project, not a company with a security team, so there's no guaranteed response SLA — but reports are taken seriously and looked at as soon as possible. Please give a reasonable amount of time for a fix before any public disclosure.

## Scope

**In scope:**
- The bot's Discord commands and event handlers (`main.py`)
- Historical companion Android REST API contracts and their security implications; no mobile REST route module is registered in the current `main` baseline (see `docs/CLOUDFLARE_ROUTE_SERVICE_INVENTORY_2026-12-16.md`)
- The web dashboard (OAuth2 login, server configuration, permissions, tickets, audit log)
- Data stored in MongoDB (config, warnings, sanctions, notes, audit log)

**Out of scope:**
- Discord's own platform and infrastructure (report those to Discord directly)
- MongoDB Atlas and Render's infrastructure (report those to the respective providers)
- Vulnerabilities that require a compromised bot token, database credentials, or server-owner-level access to begin with — if you already have those, you have full access by design

## Security Measures Already in Place

This isn't a claim of being bulletproof — it's a list of what's actually implemented, so reports can focus on what might still be missing.

**Authentication & sessions**
- Dashboard Discord OAuth uses PKCE and validates callback parameters, authorization codes, session state, and CSRF tokens before creating or changing an authenticated session. Refresh tokens are not used or persisted.
- OAuth and dashboard responses are marked `no-store` to prevent sensitive pages and one-time callback data from being cached.
- Dashboard login uses Discord OAuth2 with a signed, single-use `state` parameter to prevent CSRF on the login flow.
- Session cookies are configured `Secure`, `HttpOnly`, and `SameSite=Lax`.
- **Known limitation:** the normal runtime still uses Flask's default signed client-side session unless `NEXUS_SESSION_BACKEND=mongodb` is explicitly configured. That default cookie is not encrypted. The Discord `access_token` is stored in it and is therefore readable by anyone who obtains the cookie, even though its contents are integrity-protected. Cookie flags do not provide confidentiality. Do not describe the access token as server-side or hidden from the client.
- **Implemented but opt-in:** the MongoDB-backed session interface provides opaque high-entropy browser identifiers, hashed lookup keys, AES-GCM-encrypted server-side session payloads, OAuth-state consumption, session rotation/revocation, expiry, and fail-closed storage errors. It is not enabled by default, and its existence does not mean the production deployment is using it.
- **Rollout gate:** validate the opt-in backend in a real staging environment—including Discord login/callback, Google account linking, logout/revocation, concurrent callbacks, MongoDB outage/reconnect, restart behavior, key rotation, and rollback—before enabling it in production or relying on it for the Cloudflare Worker migration. Configuration and staging requirements are documented in `docs/MONGODB_SESSION_BACKEND.md`. Do not put session encryption keys in the repository or chat.

**Authorization**
- Every sensitive dashboard action re-checks the user's admin/owner status directly against Discord's API — never trusting a role or permission claimed by the client
- Server-owner-only actions (ticket setup, command-permission templates, API key regeneration, bot lockdown) are gated separately from admin-level actions, matching the same restriction enforced by the Discord commands themselves
- A server only appears on a user's dashboard if the bot is actually present there and the user is genuinely an Administrator of that server

**Input validation**
- The historical mobile REST routes validated guild and user snowflake IDs before database lookups or Discord operations; moderation reasons, broadcast messages/channel IDs, mute durations, FAQ payloads, feature toggles, and pagination limits were validated server-side. Those routes are not registered in current `main`.
- Dashboard sanction appeals are atomically claimed before acceptance or denial, preventing concurrent reviewers from applying duplicate resolutions. The historical mobile API used the same protection; its routes are absent from current `main`.
- The GitHub release webhook caps streamed request-body reads at 256 KiB plus one byte before parsing or signature processing, including lengthless requests.
- Audit CSV exports escape formula-like cell values before returning them to spreadsheet software.
- Guild, channel, and role IDs submitted through any form are re-validated against the real objects of the *target* server before anything is written — a forged or cross-server ID is rejected rather than trusted
- Command-permission changes are checked against a fixed list of real bot commands
- Mongo writes use parameterized field updates (`$set`, `$addToSet`, `$pull`); user input is never interpolated directly into a query

**Secrets**
- Bot token, OAuth2 client secret, database URI, and Flask session secret are all read from environment variables — never hardcoded or committed
- Two previously exposed tokens were purged from the entire git history (not just reverted) and rotated

**Member verification**
- Cloudflare Turnstile verification fails closed: role grants require server-side Siteverify success. Verification links are member- and guild-bound, short-lived, single-use, and attempt-limited.

**Availability / abuse resistance**
- Login retries back off with increasing delays after a Discord/Cloudflare rate limit instead of crash-looping and making the situation worse
- The historical mobile app used per-server API keys to limit the scope of a leaked key. Its REST routes are not registered in current `main`.

**Accountability**
- Every dashboard change is written to an audit log (who, what, when), viewable by the server owner
- Dashboard changes can optionally also be posted to the server's own Discord logs channel

## Known Limitations

- Hosted on Render's free tier, which uses a shared outbound IP pool — not something this project controls
- No formal penetration testing has been done; this is a hobby project reviewed on a best-effort basis
- Discord slash-command parameters that accept free text (e.g. custom template names) are validated against known values where it matters, but this project doesn't claim to have caught every edge case
