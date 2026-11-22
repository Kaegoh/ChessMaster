BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Derived search table, like 006, 007 and 009: the sum of both players' ratings per game (NULL when either is
-- missing), indexed so the position explorer can walk games from the highest average rating and stop after
-- eight matches (0.4 to 1.4 s to 3 to 5 ms for the start position on 1M). game_player stays the store of
-- record; the importers and uploads write the row in the transaction that marks a game ready.
CREATE TABLE game_rating_sums (
    game_id text COLLATE "C" PRIMARY KEY REFERENCES games (game_id) ON DELETE CASCADE,
    rating_sum integer CHECK (rating_sum >= 0)
);

INSERT INTO game_rating_sums (game_id, rating_sum)
SELECT w.game_id, w.rating + b.rating
FROM game_player w
JOIN game_player b ON b.game_id = w.game_id AND b.color = 'black'
WHERE w.color = 'white';

CREATE INDEX game_rating_sums_top ON game_rating_sums (rating_sum DESC NULLS LAST, game_id);
ANALYZE game_rating_sums;

COMMIT;
