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
- Dashboard login uses Discord OAuth2 with a signed, single-use `state` parameter to prevent CSRF on the login flow
- Session cookies are configured `Secure`, `HttpOnly`, and `SameSite=Lax`.
- **Known limitation:** the current Flask default session is a signed client-side cookie, not an encrypted or server-side session. The Discord `access_token` is currently stored in that cookie and is therefore readable by anyone who obtains the cookie, even though its contents are integrity-protected. Cookie flags do not provide confidentiality. Do not describe the access token as server-side or hidden from the client.
- A server-side session/token store with opaque cookie identifiers, encrypted token records, login-time session rotation, and immediate logout revocation is required before the Cloudflare Worker migration. The design and migration requirements are tracked in `docs/CLOUDFLARE_BOT_SERVICE_CONTRACT.md` and `docs/cloudflare-full-site-migration.md`; implementation and backend compatibility validation are still pending.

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
