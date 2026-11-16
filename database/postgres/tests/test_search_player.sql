-- Performance Regression Test: Player & Opponent Search
-- Run this after large imports or index changes to ensure the query plan remains optimal.
-- Expected execution time on a large dataset (50M+ games): < 100ms.

-- Prevent "prepared statement already exists" errors if run multiple times in pgAdmin
DEALLOCATE ALL;

-- 1. Print table sizes for context.
-- If 'games' is small (e.g., < 100k), the planner will use Seq Scans. 
-- The index checks only become truly meaningful at scale.
SELECT 
    relname AS table_name, 
    n_live_tup AS row_count 
FROM pg_stat_user_tables 
WHERE relname IN ('players', 'game_player', 'games');

-- 2. Prepare the query (must match the exact data types in your application)
PREPARE search_player (text, text, integer, integer, text) AS
WITH target_player AS (
    SELECT player_id FROM players WHERE lower(username) = lower($1)
),
target_games AS MATERIALIZED (
    SELECT gp.game_id, gp.color AS player_color
    FROM game_player gp
    WHERE gp.player_id = (SELECT player_id FROM target_player)
)
SELECT 
    g.game_id, g.result, g.termination, g.played_at, g.analysis_available,
    o.eco, o.name AS opening_name, tc.notation AS time_control,
    wp.username AS white_username, gpw.rating AS white_rating,
    bp.username AS black_username, gpb.rating AS black_rating
FROM target_games tg
JOIN games g ON tg.game_id = g.game_id
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
LEFT JOIN opening o ON g.opening_id = o.opening_id
LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id
WHERE g.import_state = 'ready' AND g.result != '*'
  AND (
      $2::text IS NULL OR 
      (tg.player_color = 'white' AND lower(bp.username) = lower($2)) OR
      (tg.player_color = 'black' AND lower(wp.username) = lower($2))
  )
ORDER BY 
    CASE WHEN $5 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $5 = 'highest_rated' THEN GREATEST(COALESCE(gpw.rating, 0), COALESCE(gpb.rating, 0)) END DESC,
    g.game_id DESC
LIMIT $3 OFFSET $4;


-- ==============================================================================
-- TEST CASE 1: Search by Player Only (Sort by Newest)
-- Expected Plan: 
--   - Index Scan on players (for the username lookup)
--   - Index Scan on game_player_history (for the player's games)
--   - Index Scan or Bitmap Index Scan on games_date_page (for the sort)
-- ==============================================================================
EXPLAIN (ANALYZE, BUFFERS) 
EXECUTE search_player('Abbot', NULL, 10, 0, 'newest');


-- ==============================================================================
-- TEST CASE 2: Search by Player + Opponent (Sort by Highest Rated)
-- Expected Plan: 
--   - Nested Loop or Hash Join between the two players.
--   - WARNING: Look out for "Sort Method: external merge Disk". 
--     Because we are sorting by GREATEST(rating), PostgreSQL must calculate this 
--     for every game in the result set before it can sort them. If the target player 
--     has 100,000 games, this will sort 100,000 rows and might spill to disk.
-- ==============================================================================
EXPLAIN (ANALYZE, BUFFERS) 
EXECUTE search_player('Abbot', 'Costello', 10, 0, 'highest_rated');