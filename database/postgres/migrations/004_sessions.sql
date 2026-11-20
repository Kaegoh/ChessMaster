BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Login sessions. Only a SHA-256 of the random cookie token is stored.
CREATE TABLE app_session (
    token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    user_id bigint NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > created_at)
);
CREATE INDEX app_session_user_lookup ON app_session (user_id);
CREATE INDEX app_session_expiry ON app_session (expires_at);

-- Username rule shared with the frontend: 3 to 20 letters, digits, _ or -.
ALTER TABLE users
    ADD CONSTRAINT users_username_format CHECK (username ~ '^[A-Za-z0-9_-]{3,20}$');

COMMIT;
