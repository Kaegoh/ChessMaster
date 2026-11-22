BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Move search tokens derived from MongoDB game_moves, one row per game.
-- Token = ply << 21 | SAN code (database/importer/move_tokens.py); canonical SAN without check marks.
-- Tokens hold at most 1023 plies (int4 range). NULL tokens: non-standard start, excluded from move filters.
CREATE FUNCTION move_tokens_in_ply_order(tokens int4[]) RETURNS boolean
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    RETURN (SELECT coalesce(bool_and(t IS NOT NULL AND t > 0 AND (t >> 21) = i), true)
            FROM unnest(tokens) WITH ORDINALITY AS u(t, i));

CREATE TABLE game_move_tokens (
    game_id text COLLATE "C" PRIMARY KEY REFERENCES games (game_id) ON DELETE CASCADE,
    ply_count smallint NOT NULL CHECK (ply_count >= 0),
    tokens int4[] CHECK (
        tokens IS NULL
        OR (cardinality(tokens) = least(ply_count, 1023)
            AND (cardinality(tokens) = 0 OR array_ndims(tokens) = 1)
            AND move_tokens_in_ply_order(tokens))
    )
);
CREATE INDEX game_move_tokens_search ON game_move_tokens USING gin (tokens);

COMMIT;
