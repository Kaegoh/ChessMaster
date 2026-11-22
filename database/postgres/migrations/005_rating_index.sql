-- Rating order for game search: walk participants from the highest rating to serve
-- the top rated sort and rating range filters without scanning every game
BEGIN;
SET LOCAL search_path = public, pg_catalog;

CREATE INDEX game_player_rating_order ON game_player (rating, game_id);

COMMIT;
