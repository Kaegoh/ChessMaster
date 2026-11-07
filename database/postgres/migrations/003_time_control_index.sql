BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Filter by time control, sort by date. Ready only so counts skip the table.
CREATE INDEX games_time_control_ready
    ON games (time_control_id, played_at, game_id)
    INCLUDE (result)
    WHERE import_state = 'ready';

DROP INDEX games_time_control_lookup;

COMMIT;
