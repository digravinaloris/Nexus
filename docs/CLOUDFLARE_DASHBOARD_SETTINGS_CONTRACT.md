# Dashboard settings snapshot contract

## Purpose

Define the next read-only BotService transport slice for the dashboard settings pages. This contract is preparation only: it does not switch the production dashboard to a remote adapter, change the current Flask startup path, or authorize deployment.

The existing `InProcessBotService.dashboard_settings_snapshot(guild_id)` returns a compact guild DTO used by dashboard settings pages. It is a better next transport slice than configuration documents: it contains Discord-derived selection data and does not require exposing MongoDB configuration.

## Request

- Operation: `dashboard_settings_snapshot`
- Arguments: exactly one string `guild_id`.
- `guild_id` must be a positive Discord snowflake represented as 1–20 decimal digits and bounded by unsigned 64-bit range.
- No keyword arguments.

## Response DTO

Return `null` when the bot is offline or the guild is not present. Otherwise return exactly:

```json
{
  "id": "123456789012345678",
  "name": "Nexus",
  "owner_id": "234567890123456789",
  "text_channels": [{"id": "345678901234567890", "name": "general"}],
  "voice_channels": [{"id": "456789012345678901", "name": "General"}],
  "roles": [{"id": "567890123456789012", "name": "Moderator", "safe_for_assignment": true}]
}
```

### Validation

- The top-level object must contain exactly `id`, `name`, `owner_id`, `text_channels`, `voice_channels`, and `roles`.
- Guild and owner IDs, plus every channel and role ID, must be valid positive unsigned 64-bit decimal snowflakes.
- Guild name is a non-empty string of at most 256 characters.
- Channel and role names are non-empty strings of at most 100 characters. `safe_for_assignment` must be a strict boolean and is false for managed, default, privileged, or bot-unmanageable roles.
- Each of the three arrays is a list of at most 500 entries.
- Each channel entry must contain exactly `id` and `name`; each role entry must additionally contain the boolean `safe_for_assignment` flag, computed from the bot role hierarchy and blocked permissions.
- Reject booleans, numbers, malformed IDs, extra fields, oversized arrays, and malformed nested values. Do not silently coerce values.

## Data minimization and security

- Never serialize Discord guild, channel, role, member, or permission objects directly.
- Do not include raw MongoDB configuration, API keys, webhook URLs, OAuth tokens, cookies, CSRF material, or internal secrets.
- The operation is read-only and must remain on the explicit internal operation allowlist.
- The bot service remains authoritative for Discord cache lookup. A missing guild returns `null`; it must not fall back to a global channel or role listing.
- Preserve signed request authentication, timestamp checks, one-time nonce consumption, response-size limits, and fail-closed behavior.
- Keep this operation separate from `dashboard_overview_snapshot`: the latter includes permission flags and ticket-category channels for the overview page and has a distinct DTO.

## Implementation and test plan

1. Add the operation to the internal signed endpoint allowlist with exactly one validated guild ID.
2. Add the HTTP adapter wrapper and validate the response DTO independently on the client.
3. Add positive tests for empty and populated snapshots, plus malformed top-level keys, invalid IDs, invalid names, wrong field types, and arrays over 500 entries.
4. Verify offline/missing-guild `null` behavior and reject unexpected arguments/kwargs.
5. Keep all dashboard routes on the in-process adapter until production OAuth session hardening, remote authorization parity, and route/Worker compatibility gates are complete.

## Explicit non-goals

- No remote configuration read or write.
- No dashboard POST/action transport.
- No production adapter switch.
- No Cloudflare resource creation, secrets, DNS, deployment, or traffic cutover.


## Bounded numeric settings mutation (2026-12-24)

- Operation: `dashboard_update_numeric_settings`
- Arguments: exactly `guild_id` and a non-empty settings object; no keyword arguments.
- The operation is guild-admin-only. The Worker supplies the signed Discord principal; the bot host checks the principal against the live guild's administrator permission.
- Accepted keys are limited to the numeric AutoMod, protection, and quarantine controls rendered by `web/dashboard.py`, plus the exact boolean `warn_escalation_enabled` field.
- Integer settings use the same form bounds enforced by the Flask route. `automod_caps_ratio` accepts only a finite numeric value from 0.1 through 1.0. Boolean values are never accepted as integers.
- Unknown keys, empty objects, booleans in numeric fields, out-of-range values, missing guilds, and malformed arguments are rejected before persistence.
- The bot host remains authoritative for guild availability and repeats validation before writing. The Worker client and signed dispatch independently validate the argument contract.
- The dashboard splits numeric fields into this dedicated operation. Non-numeric channel/role selections use `dashboard_update_resource_settings`; moderation lists use `dashboard_set_moderation_lists`. No generic configuration forwarding is added to the Worker allowlist.


## Guild-local resource settings mutation (2026-12-24)

- Operation: `dashboard_update_resource_settings`
- Arguments: exactly `guild_id` and a non-empty settings object; no keyword arguments.
- Allowed keys are limited to the dashboard's text-channel selections (`welcome_channel_id`, `appeal_channel_id`, `boost_channel_id`, `trap_channel_id`, `quarantine_channel_id`), voice-channel selections (`member_count_channel_id`, `jtc_channel_id`), and role selections (`quarantine_role_id`, `verified_role_id`, `unverified_role_id`).
- Values must be null (clear) or positive unsigned 64-bit integer IDs. Booleans and numeric strings are rejected.
- The operation is guild-admin-only. The bot host checks that each selected channel belongs to the expected live channel collection and that each selected role belongs to the guild and is safe for bot assignment.
- Verification role IDs must remain distinct, including when one side of the pair is omitted from the update.
- The Worker client and signed dispatch validate the fixed key/value contract independently; the bot host remains authoritative for Discord membership and hierarchy.
- The generic `api_update_config` method has been removed rather than exposed as a fallback.
