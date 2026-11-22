BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Per Lichess player totals for the ranked player list and search suggestions (agreed 19 Nov 2026).
-- Ranking and record rules follow queries/levl_player_queries.sql: games counts every ready game,
-- unfinished ones included; won, drew and lost count finished games. No time class, so it does not
-- depend on a speed rule. Uploaded players are excluded: each upload has its own unmerged player rows.
-- Refresh after imports and after deleting a dataset game:
--   REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_totals;
CREATE MATERIALIZED VIEW v_player_totals AS
SELECT p.player_id,
       p.username,
       p.lichess_id COLLATE "C" AS username_key,
       count(*) AS games,
       count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '1-0')
                           OR (gp.color = 'black' AND g.result = '0-1')) AS won,
       count(*) FILTER (WHERE g.result = '1/2-1/2') AS drew,
       count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '0-1')
                           OR (gp.color = 'black' AND g.result = '1-0')) AS lost,
       round(avg(gp.rating))::integer AS avg_rating
FROM players p
JOIN game_player gp ON gp.player_id = p.player_id
JOIN games g ON g.game_id = gp.game_id
WHERE p.source = 'lichess' AND g.import_state = 'ready'
GROUP BY p.player_id;

-- Unique key required by REFRESH CONCURRENTLY
CREATE UNIQUE INDEX v_player_totals_player ON v_player_totals (player_id);
-- Most games first, ties by name as in the ranked list; also serves prefix lists
CREATE INDEX v_player_totals_rank ON v_player_totals (games DESC, username_key, player_id);
CREATE INDEX v_player_totals_name ON v_player_totals (username_key);

COMMIT;
