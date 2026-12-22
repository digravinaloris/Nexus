# GitHub release webhook troubleshooting

Use this checklist when the optional GitHub release webhook does not post an announcement.

## 1. Confirm the endpoint and secret

- The webhook URL must point to your deployed Nexus host and end with `/webhooks/github/releases`.
- GitHub's webhook content type must be `application/json`.
- The webhook secret must exactly match the host's `GITHUB_RELEASE_WEBHOOK_SECRET` environment variable.
- Keep the secret private. If it was exposed, rotate it in both GitHub and the host environment.

## 2. Check GitHub's delivery

In the repository, open **Settings → Webhooks → your webhook → Recent deliveries** and inspect the failed delivery's response code and body. Redeliver only after correcting the issue.

| Response | Meaning / next step |
|---|---|
| `401 Invalid signature` | Secret mismatch, missing `X-Hub-Signature-256`, or payload signature validation failed. Recheck the secret and avoid changing the payload. |
| `503 Webhook is not configured` | Set `GITHUB_RELEASE_WEBHOOK_SECRET` in the deployed environment and restart/redeploy the service. |
| `503 Bot unavailable` | Nexus's Discord connection or database is not ready. Check host logs and retry the delivery when the bot is healthy. |
| `503 Release handler unavailable` | The release-announcement handler is not loaded. Check startup logs and deployment health. |
| `503 Release delivery failed` | Delivery raised an error while forwarding the release. Check Discord channel access and host logs before redelivery. |
| `413 Payload too large` | The request exceeds the receiver's 256 KiB limit. |
| `400` | The delivery ID is missing/invalid or the payload is malformed. Check GitHub's delivery details. |
| `202` or `200 ignored` | The event was validly received but ignored (wrong event/action/repository, draft or prerelease, unconfigured channel, or already announced release). |

## 3. Confirm the event selection

Configure the webhook for **Releases** only. Nexus handles published stable releases; drafts, prereleases, other repositories, and non-published release actions are ignored.

## 4. Confirm Discord configuration

Run `/updates status` in the server that was configured. If no channel is set, use `/updates channel #channel` as the bot owner who also owns that server. Ensure Nexus can view and send messages in the selected text channel.

## 5. Fallback and safe retries

The 10-minute GitHub release poll remains enabled as a fallback. Webhook deliveries are deduplicated by GitHub delivery ID, and release IDs are tracked to avoid repeat announcements.

- Use `/updates check` to publish the latest stable release only if it has not already been announced.
- Use `/resend confirm:True` to deliberately post the latest stable release again, even if it was already announced. This owner-only subcommand asks for confirmation first; use it only when a previous announcement is missing.
- If `/updates status` reports that the configured channel is missing or inaccessible, restore the channel or configure a replacement with `/updates channel #channel` before retrying. Make sure Nexus has View Channel and Send Messages permissions.


## 6. Recover a stuck webhook claim safely

Nexus records a GitHub delivery as `processing` before sending to Discord. A process crash can leave that claim behind. Nexus deliberately does **not** expire or steal claims automatically: the original process could still be sending, and reclaiming it based only on age could publish the same release twice.

Only use this manual recovery when a delivery remains stuck:

1. Stop **all** Nexus bot/web processes that can handle the webhook. Do not recover while any old instance may still be running.
2. In the configured Discord channel, search the recent message history for the release tag. If the announcement exists, do not delete the claim; it may represent a successful Discord send whose final database update failed.
3. If no announcement exists and all handlers are confirmed stopped, inspect the MongoDB collection `github_webhook_deliveries` for the exact GitHub delivery ID. Confirm its status is `processing`.
4. Delete only that exact record, guarded by both `_id` and `status: "processing"`. Do not clear the collection or delete records marked `sent`.
5. Restart Nexus, then use GitHub's **Redeliver** action for that exact delivery. Confirm the announcement appears once.

If you cannot establish whether Discord already received the message, do not clear the claim. Investigate logs and channel history first; duplicate prevention takes priority over an automatic retry.

## 7. Recover a stuck release-level claim

A Discord send can succeed even when its response is lost. In that case, `bot_state` may retain a `pending_release_id`, which blocks `/updates check` and `/resend` for that release. This is separate from the GitHub delivery claim above.

Only recover this state after **all** Nexus bot/web processes are stopped and you have checked the configured Discord channel for the exact release tag. In the Nexus bot database, match the exact state record using `_id: "github_release_announcements"`, its `guild_id`, and the `pending_release_id`. Apply exactly one of these updates and confirm it matched one document:

- If the announcement **is present**, set `last_release_id` to that release ID, set `last_release_tag` to its tag, set `last_announcement_confirmed: true`, and unset `pending_release_id`, `pending_claim_token`, and `pending_recovery_token`. Restart Nexus; do not retry that release.
- If the announcement **is absent**, unset `pending_release_id`, `pending_claim_token`, and `pending_recovery_token`. Restart Nexus and run `/updates check` once, then confirm the release appears once.

Do not clear the claim if Discord history or logs cannot establish whether the message was sent.


Useful links:
- [GitHub webhook delivery documentation](https://docs.github.com/en/webhooks/testing-and-troubleshooting-webhooks)
- [Nexus release webhook implementation](https://github.com/digravinaloris/Nexus/blob/main/web/github_webhook.py)
- [Nexus release announcement cog](https://github.com/digravinaloris/Nexus/blob/main/cogs/github_updates.py)
