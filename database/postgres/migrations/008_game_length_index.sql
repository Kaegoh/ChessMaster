BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Game length filter (movesMin, movesMax) and the shortest and longest sorts: ply_count range scans and
-- keyset order. About 30 MB at 1M games.
CREATE INDEX game_move_tokens_length ON game_move_tokens (ply_count, game_id);

COMMIT;
