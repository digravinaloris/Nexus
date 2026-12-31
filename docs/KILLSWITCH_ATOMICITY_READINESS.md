# Kill-switch atomicity and migration readiness

## Current safety boundary

The public emergency kill-switch remains hosted by the existing Render bot
runtime. Its public route is not enabled in the Cloudflare Worker migration.
Do not enable or migrate this operation until the state transition is made
recoverable and its runtime storage guarantees are verified.

The current successful POST path performs two separate MongoDB writes:

1. `public_mark_killswitch_token_used(token)` atomically marks the one-time
   token as used in `killswitch_tokens`.
2. `public_toggle_global_lock()` atomically flips the global lock in
   `bot_state`.

Each individual write is protected against concurrent duplicate mutation, but
the pair is not one atomic operation. If the second operation fails after the
token is consumed, the request returns 503 and the owner cannot retry with the
same token. If the outcome of the second write is ambiguous (for example, a
network timeout after the database committed it), a retry cannot safely infer
whether the lock changed.

This is a cross-document / cross-collection consistency problem. Do not claim
that per-document atomic updates solve the whole workflow.

## Deployment and migration gate

Keep the kill-switch route disabled in the Worker until all of the following
are true:

- The operation has a durable, unique operation ID and an idempotent retry
  contract. A repeated submission must return the original result, not toggle
  the lock a second time.
- The one-time token redemption and intended lock transition are coordinated
  by a design whose atomicity guarantees match the actual deployed MongoDB
  topology. A MongoDB transaction is acceptable only after replica-set or
  sharded-cluster support is verified in the target environment; CI-only
  transaction tests are not proof of Render topology.
- Any recoverable intermediate state has a bounded, deterministic recovery
  procedure. Recovery must not unlock the bot or repeat a completed transition.
- Concurrent submissions with the same token have exactly one winning
  operation, and concurrent distinct operations cannot lose or duplicate
  state transitions.
- Audit and owner notification failures cannot make a committed state change
  appear retryable. Their delivery/retry behavior is explicitly bounded and
  observable.
- Tests cover failures before token redemption, after redemption, during the
  lock write, after a committed lock write with a simulated lost response, and
  during audit/notification. Include concurrency and replay tests.
- The exact target environment's persistence capabilities and failure
  semantics have been verified without upgrading plans or changing production
  resources without approval.

## Design direction

Prefer a durable operation record and an idempotent state-transition protocol.
A retry must look up the operation ID and either resume a safe pending step or
return the already committed result. Do not implement this as a blind second
toggle. If the chosen design relies on a MongoDB transaction, document the
required topology and fail closed when it is unavailable. If it uses a
single-document state machine instead, bound and prune token/operation data
without losing replay protection.

The final implementation must preserve the existing public response contract
where practical, keep the token attempt limit, and avoid exposing token values
or secrets in logs and audit records.

## Scope of this checkpoint

This document records a readiness blocker only. It does not change application
behavior, enable any Worker route, create Cloudflare resources, apply a D1
migration, alter DNS/OAuth settings, or deploy anything. Reassess the design
before implementation; do not treat this note as authorization to enable the
kill-switch route.


## Atlas Free staging verification checkpoint

The owner confirmed that the production database is MongoDB Atlas Free (M0).
Atlas Free uses a three-node replica-set topology, so multi-document
transactions are a viable design candidate. This account-level confirmation
does not by itself prove that the Render staging service is connected to that
cluster or that the exact application connection can complete transactions.

Before implementing transaction-backed kill-switch redemption, run
`python scripts/check_mongodb_transactions.py` on the Render staging service
with `NEXUS_STAGING_MONGO_URI` set to the staging connection string. The probe
uses a uniquely named temporary database, verifies majority-acknowledged
writes across two collections and transaction rollback, and removes the
temporary database. It does not print the URI or host details. Do not set this
variable to a production URI for this preflight.

A passing result verifies the staging connection's transaction capability;
it does not itself fix the kill-switch workflow or authorize route migration,
production changes, or deployment.
