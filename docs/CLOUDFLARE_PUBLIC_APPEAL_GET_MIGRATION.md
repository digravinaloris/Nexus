# Public appeal GET route migration

Status: implemented on `cloudflare/public-appeal-get-snapshot-2026-11-29`; pending CI and review.

## Scope

The Flask `GET /appeal/<token>` route now reads through
`BotService.public_appeal_form_snapshot(token)`. The route receives only the
allowlisted public DTO fields:

- `guild_id`
- `case_id`
- `status`
- `ban_reason`

It uses `guild_name(guild_id)` for the display name and preserves the existing
404 behavior for unknown tokens and existing status pages for processed
appeals. Snapshot/transport/DTO failures return a generic 503 without exposing
internal error details.

## Deliberately unchanged

`POST /appeal/<token>` remains on the trusted bot service and continues to use
the full appeal record for the existing atomic submission and moderation
notification flow. This read-only migration does not move appeal writes,
notification delivery, or moderation side effects to Cloudflare.

## Verification

The public-route tests cover:
- pending form rendering from the public snapshot only;
- unknown and already-processed appeal states;
- generic 503 behavior when the snapshot service fails.

The change does not deploy or cut over any production traffic. The Worker
adapter remains a separately tested transport client; this route change alone
does not make the production Flask app a Cloudflare Worker.
