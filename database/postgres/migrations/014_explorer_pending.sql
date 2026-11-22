BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Outbox for the explorer counts kept in MongoDB explorer_buckets (added 19 Nov 2026).
-- An upload, a result edit or a delete changes a game in PostgreSQL and must then move its counts in
-- MongoDB. The two databases cannot commit together, so the count change is written here in the same
-- transaction as the game change, applied to MongoDB afterwards, and removed once it is fully applied.
-- A row that outlives its request (the process stopped, MongoDB was unreachable) is applied by the next
-- write or at the next start. Applying is idempotent: each bucket document remembers the operations it
-- has taken in its "ops" array, so a retry skips the buckets already updated.
--   updates  the bucket updates of this operation: [{"p": position, "b": band, "inc": {...}, "set": {...}}]
-- Rows are applied in op_id order. database/importer/build_explorer.py removes the rows its rebuild covers.
CREATE TABLE explorer_pending (
    op_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    game_id text COLLATE "C" NOT NULL CHECK (btrim(game_id) <> ''),
    reason text NOT NULL CHECK (reason IN ('upload', 'edit', 'delete')),
    updates jsonb NOT NULL CHECK (jsonb_typeof(updates) = 'array'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

COMMIT;
