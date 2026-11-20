BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Derived from MongoDB game_moves, one row per ready game: whether the position after the last move is
-- checkmate (for a game without moves, the starting position). Stores the fact, not the endedBy label,
-- which the API derives from games.result, games.termination and this flag (backend/app/search.py).
CREATE TABLE game_endings (
    game_id text COLLATE "C" PRIMARY KEY REFERENCES games (game_id) ON DELETE CASCADE,
    ends_in_mate boolean NOT NULL
);

COMMIT;
