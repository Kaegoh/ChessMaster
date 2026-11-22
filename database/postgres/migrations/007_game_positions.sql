BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Position search hashes derived from MongoDB game_moves, one row per game: the positions after plies
-- 0 to 20 and the final position, as 64-bit hashes of the four-field position key
-- (database/importer/move_tokens.py position_hash), distinct and sorted. Positions reached only after
-- ply 20 are found through the MongoDB index position_ply_lookup (mongodb/migrations/002).
CREATE TABLE game_positions (
    game_id text COLLATE "C" PRIMARY KEY REFERENCES games (game_id) ON DELETE CASCADE,
    hashes int8[] NOT NULL CHECK (
        cardinality(hashes) BETWEEN 1 AND 22
        AND array_ndims(hashes) = 1
        AND array_position(hashes, NULL) IS NULL
    )
);
CREATE INDEX game_positions_search ON game_positions USING gin (hashes);

COMMIT;
