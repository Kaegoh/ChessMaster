-- TEST FILE: Has Analysis Search
DEALLOCATE ALL;

-- 1. Prepare the query
PREPARE search_analysis (boolean, integer, integer, text) AS
SELECT 
    g.game_id, g.result, g.termination, g.played_at, g.analysis_available,
    o.eco, o.name AS opening_name, tc.notation AS time_control,
    wp.username AS white_username, gpw.rating AS white_rating,
    bp.username AS black_username, gpb.rating AS black_rating
FROM games g
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
LEFT JOIN opening o ON g.opening_id = o.opening_id
LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id
WHERE g.import_state = 'ready' AND g.result != '*' 
  AND g.analysis_available = $1
ORDER BY 
    CASE WHEN $4 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $4 = 'highest_rated' THEN GREATEST(COALESCE(gpw.rating, 0), COALESCE(gpb.rating, 0)) END DESC,
    g.game_id DESC
LIMIT $2 OFFSET $3;

-- 2. Execute and check results
-- Example: Games WITH analysis, sorted by newest
EXECUTE search_analysis(true, 10, 0, 'newest');
-- Example: Games WITHOUT analysis, sorted by highest rated
EXECUTE search_analysis(false, 10, 0, 'highest_rated');

-- 3. Check performance
EXPLAIN (ANALYZE, BUFFERS) 
EXECUTE search_analysis(true, 10, 0, 'newest');