-- D1 schema for the isolated Flask Worker session proof.
-- This migration is local/CI groundwork only; the database ID in wrangler.flask.jsonc
-- is intentionally a placeholder and must never be used for production deployment.

CREATE TABLE IF NOT EXISTS spike_flask_sessions (
    session_hash TEXT PRIMARY KEY NOT NULL
        CHECK (
            length(session_hash) = 64
            AND session_hash NOT GLOB '*[^0-9a-f]*'
        ),
    ciphertext_hex TEXT NOT NULL
        CHECK (
            length(ciphertext_hex) >= 36
            AND length(ciphertext_hex) % 2 = 0
            AND ciphertext_hex NOT GLOB '*[^0-9a-f]*'
        ),
    nonce_hex TEXT NOT NULL
        CHECK (
            length(nonce_hex) = 24
            AND nonce_hex NOT GLOB '*[^0-9a-f]*'
        ),
    key_version INTEGER NOT NULL
        CHECK (typeof(key_version) = 'integer' AND key_version > 0),
    created_at INTEGER NOT NULL
        CHECK (typeof(created_at) = 'integer' AND created_at >= 0),
    expires_at INTEGER NOT NULL
        CHECK (typeof(expires_at) = 'integer' AND expires_at > created_at),
    idle_expires_at INTEGER NOT NULL
        CHECK (
            typeof(idle_expires_at) = 'integer'
            AND idle_expires_at > created_at
            AND idle_expires_at <= expires_at
        ),
    revision INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(revision) = 'integer' AND revision >= 0),
    revoked_at INTEGER
        CHECK (revoked_at IS NULL OR (typeof(revoked_at) = 'integer' AND revoked_at >= 0)),
    rotated_to TEXT
        CHECK (
            rotated_to IS NULL
            OR (
                revoked_at IS NOT NULL
                AND length(rotated_to) = 64
                AND rotated_to NOT GLOB '*[^0-9a-f]*'
                AND rotated_to <> session_hash
            )
        )
);

CREATE INDEX IF NOT EXISTS idx_spike_flask_sessions_expiry
    ON spike_flask_sessions (expires_at, idle_expires_at);

CREATE INDEX IF NOT EXISTS idx_spike_flask_sessions_revoked
    ON spike_flask_sessions (revoked_at);
