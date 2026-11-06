-- Parse original_pgn and compare every returned move with stored SAN.
-- Run with psql after exporting the sample document.
-- Does not modify database records.

\set ON_ERROR_STOP on
\set game_document `cat /tmp/chessmaster-pgn-game.json`

WITH input AS (
    SELECT :'game_document'::jsonb AS document
),
checked_game AS (
    SELECT g.game_id, i.document
    FROM input AS i
    JOIN games AS g
      ON g.game_id = i.document ->> '_id'
     AND g.content_hash = i.document ->> 'content_hash'
    WHERE g.import_state = 'ready'
),
compared AS (
    SELECT
        game_id,

        -- Actual function input is PGN text.
        public.parse_pgn_moves(
            document ->> 'original_pgn'
        ) AS parsed_moves,

        -- Stored SAN is only the reference for this test.
        ARRAY(
            SELECT item ->> 'san'
            FROM jsonb_array_elements(document -> 'moves')
                 WITH ORDINALITY AS entries(item, pos)
            ORDER BY pos
        ) AS expected_moves
    FROM checked_game
)
SELECT
    game_id,
    cardinality(parsed_moves) AS move_count,
    parsed_moves[1:6] AS first_six,
    parsed_moves = expected_moves AS matches_stored_moves,
    parsed_moves AS all_moves
FROM compared;