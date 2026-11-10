-- Group 38 / Levl: inspect filter selectivity on the large LOCAL benchmark data.
-- Connect pgAdmin Query Tool to chessmaster_bench. Run one numbered query at a time.
-- These are read-only. Query 7 and its candidate remain in levl_postgres_baselines.sql.

-- 1. Check the loaded dataset before interpreting any timings.
SELECT count(*) AS ready_games,
       min(played_at)::date AS first_day,
       max(played_at)::date AS last_day
FROM games
WHERE import_state = 'ready';

-- 2. How selective is the white-player rating range used by Query 7?
SELECT count(*) AS white_game_players,
       count(*) FILTER (WHERE rating BETWEEN 1500 AND 1999) AS white_in_range,
       round(100.0 * count(*) FILTER (WHERE rating BETWEEN 1500 AND 1999)
             / nullif(count(*), 0), 2) AS in_range_pct
FROM game_player
WHERE color = 'white';

-- 3. Which time controls are common? The exact 180+0 count appears here.
SELECT tc.notation AS time_control, count(*) AS ready_games
FROM games g
JOIN time_control tc USING (time_control_id)
WHERE g.import_state = 'ready'
GROUP BY tc.notation
ORDER BY ready_games DESC
LIMIT 20;

-- 4. Query 7 filter funnel: see how many games survive each step.
-- Fewer surviving rows means a more selective combination of conditions.
WITH counts AS (
    SELECT
      (SELECT count(*) FROM games WHERE import_state = 'ready') AS ready,
      (SELECT count(*) FROM games
       WHERE import_state = 'ready' AND result <> '*') AS finished,
      (SELECT count(*) FROM games g
       JOIN time_control tc USING (time_control_id)
       WHERE g.import_state = 'ready' AND g.result <> '*'
         AND tc.notation = '180+0') AS time_control,
      (SELECT count(*) FROM games g
       JOIN time_control tc USING (time_control_id)
       JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
       WHERE g.import_state = 'ready' AND g.result <> '*'
         AND tc.notation = '180+0' AND w.rating BETWEEN 1500 AND 1999) AS rated_white,
      (SELECT count(*) FROM games g
       JOIN time_control tc USING (time_control_id)
       JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
       JOIN opening o USING (opening_id)
       WHERE g.import_state = 'ready' AND g.result <> '*'
         AND tc.notation = '180+0' AND w.rating BETWEEN 1500 AND 1999) AS with_opening
)
SELECT step, games
FROM counts CROSS JOIN LATERAL (VALUES
    (1, 'ready games', ready),
    (2, 'finished ready games', finished),
    (3, '180+0 finished games', time_control),
    (4, 'plus white rating 1500-1999', rated_white),
    (5, 'plus known opening', with_opening)
) AS stages(sort_order, step, games)
ORDER BY sort_order;

-- After recording these counts, run Query 7 original and candidate from
-- levl_postgres_baselines.sql with EXPLAIN (ANALYZE, BUFFERS). Run each once
-- to warm the cache, then several more times and compare median execution time.
-- Keep the same filter values and verify both queries return the same rows.

-- 5. Exact Query 7 result check on the current data. Expected: 0 differences.
-- This compares every output value by opening_id; output row order is irrelevant.
WITH original AS (
    SELECT o.opening_id, o.eco, o.name, count(*) AS games,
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
), rated_white AS MATERIALIZED (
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
), candidate AS (
    SELECT o.opening_id, o.eco, o.name, count(*) AS games,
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
)
SELECT count(*) AS differing_openings
FROM original o
FULL JOIN candidate c USING (opening_id)
WHERE o.opening_id IS NULL OR c.opening_id IS NULL
   OR ROW(o.eco, o.name, o.games, o.white_wins, o.draws,
          o.black_wins, o.white_score_pct)
      IS DISTINCT FROM
      ROW(c.eco, c.name, c.games, c.white_wins, c.draws,
          c.black_wins, c.white_score_pct);
