# Anti-Raid risk assessment

Nexus now records unique member joins per guild and evaluates a raid burst using
several explainable signals:

- **Join rate:** the configured number of unique members inside the configured
  time window.
- **New accounts:** the share of joining accounts at or below the configured
  account-age threshold (default 7 days).
- **Shared inviter:** whether a large share of the burst was attributed to the
  same invite creator.
- **Username pattern:** the existing coordinated-name detector, when enabled.

The alert includes the unique join count, window, new-account share, shared
inviter share, risk level, and the signals that contributed to the assessment.
Repeated gateway join events for the same member are counted once. Expired
events are pruned and per-guild tracker memory is bounded.

## Configuration

Use `/config automod` (administrator only):

| Option | Default | Description |
| --- | ---: | --- |
| `raid_count` | 5 | Unique joins required |
| `raid_window` | 10 seconds | Join burst window |
| `raid_require_signal` | off | Require at least one risk signal before automatic locking |
| `raid_young_account_days` | 7 days | Account age considered new |
| `raid_signal_ratio` | 0.6 | Minimum share for new-account or shared-inviter signals |

The default keeps the existing behavior: reaching the join threshold triggers
the automatic server lock, while the alert adds risk context. Enabling
`raid_require_signal` is a stricter mode: the threshold must be reached and at
least one signal (new accounts, shared inviter, or username pattern) must be
present before automatic locking. This setting can reduce false positives but
may miss raids that do not exhibit those patterns.

No Discord moderation action is taken against individual members by this
assessment. The existing server lock and owner notification remain the
response. All tracker state is process-local and bounded; it is not presented
as cross-process or persistent detection.
