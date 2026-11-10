-- Group 38: additional PostgreSQL query baselines (queries 7-9).
-- These are SELECT queries only. Run each query separately when measuring it.

-- 7. Opening performance for white players rated 1500-1999 in 180+0 games.
-- Completed, ready games only. The two-game minimum is for the small sample;
-- increase it when using a larger dataset.
SELECT o.eco, o.name, count(*) AS games,
       count(*) FILTER (WHERE g.result = '1-0') AS white_wins,
       count(*) FILTER (WHERE g.result = '1/2-1/2') AS draws,
       count(*) FILTER (WHERE g.result = '0-1') AS black_wins,
       round(100.0 * (count(*) FILTER (WHERE g.result = '1-0')
             + 0.5 * count(*) FILTER (WHERE g.result = '1/2-1/2'))
             / count(*), 1) AS white_score_pct
FROM games g
JOIN time_control tc USING (time_control_id)
JOIN opening o USING (opening_id)
JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
WHERE g.import_state = 'ready' AND g.result <> '*'
  AND tc.notation = '180+0' AND w.rating BETWEEN 1500 AND 1999
GROUP BY o.opening_id, o.eco, o.name
HAVING count(*) >= 2
ORDER BY white_score_pct DESC, games DESC, o.eco, o.name;

-- 8. Rating history for one player. Replace player_id 1 with a player who has
-- several dated games; use the same ID for all later measurements.
WITH history AS (
    SELECT g.game_id, g.played_at, gp.rating, gp.rating_diff,
           lag(gp.rating) OVER (ORDER BY g.played_at, g.game_id) AS previous_rating,
           round(avg(gp.rating) OVER (
               ORDER BY g.played_at, g.game_id
               ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
           ), 1) AS rolling_five_rating
    FROM game_player gp
    JOIN games g USING (game_id)
    WHERE gp.player_id = 1 AND g.import_state = 'ready'
      AND g.played_at IS NOT NULL AND gp.rating IS NOT NULL
)
SELECT game_id, played_at, rating, rating_diff,
       rating - previous_rating AS change_since_previous_game,
       rolling_five_rating
FROM history
ORDER BY played_at DESC, game_id DESC
LIMIT 20;

-- 9. A player's most-played openings, split by White and Black.
-- Example player_id 1 is german11 in the local test data.
SELECT gp.color, o.eco, o.name, count(*) AS games,
       count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '1-0')
                            OR (gp.color = 'black' AND g.result = '0-1')) AS wins,
       count(*) FILTER (WHERE g.result = '1/2-1/2') AS draws,
       count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '0-1')
                            OR (gp.color = 'black' AND g.result = '1-0')) AS losses
FROM game_player gp
JOIN games g USING (game_id)
JOIN opening o USING (opening_id)
WHERE gp.player_id = 1 AND g.import_state = 'ready' AND g.result <> '*'
GROUP BY gp.color, o.opening_id, o.eco, o.name
ORDER BY games DESC, gp.color, o.eco, o.name
LIMIT 20;

-- 7. Candidate rewrite for comparison with the original query 7.
-- Filter eligible white players and games before looking up opening names.
-- Keep the same filters, groups, columns, and ordering as the original.
WITH rated_white AS MATERIALIZED (
    SELECT game_id
    FROM game_player
    WHERE color = 'white' AND rating BETWEEN 1500 AND 1999
), eligible_games AS MATERIALIZED (
    SELECT g.opening_id, g.result
    FROM rated_white w
    JOIN games g USING (game_id)
    JOIN time_control tc USING (time_control_id)
    WHERE g.import_state = 'ready' AND g.result <> '*'
      AND tc.notation = '180+0'
)
SELECT o.eco, o.name, count(*) AS games,
       count(*) FILTER (WHERE eg.result = '1-0') AS white_wins,
       count(*) FILTER (WHERE eg.result = '1/2-1/2') AS draws,
       count(*) FILTER (WHERE eg.result = '0-1') AS black_wins,
       round(100.0 * (count(*) FILTER (WHERE eg.result = '1-0')
             + 0.5 * count(*) FILTER (WHERE eg.result = '1/2-1/2'))
             / count(*), 1) AS white_score_pct
FROM eligible_games eg
JOIN opening o USING (opening_id)
GROUP BY o.opening_id, o.eco, o.name
HAVING count(*) >= 2
ORDER BY white_score_pct DESC, games DESC, o.eco, o.name;

-- 8. Candidate rewrite for the latest 20 rating-history rows.
-- The rolling five-game rating needs four older rows for context, hence 24.
-- For a different result limit, fetch that limit plus four eligible games.
WITH recent AS MATERIALIZED (
    SELECT g.game_id, g.played_at, gp.rating, gp.rating_diff
    FROM game_player gp
    JOIN games g USING (game_id)
    WHERE gp.player_id = 1 AND g.import_state = 'ready'
      AND g.played_at IS NOT NULL AND gp.rating IS NOT NULL
    ORDER BY g.played_at DESC, g.game_id DESC
    LIMIT 24
), history AS (
    SELECT game_id, played_at, rating, rating_diff,
           lag(rating) OVER (ORDER BY played_at, game_id) AS previous_rating,
           round(avg(rating) OVER (
               ORDER BY played_at, game_id
               ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
           ), 1) AS rolling_five_rating
    FROM recent
)
SELECT game_id, played_at, rating, rating_diff,
       rating - previous_rating AS change_since_previous_game,
       rolling_five_rating
FROM history
ORDER BY played_at DESC, game_id DESC
LIMIT 20;
