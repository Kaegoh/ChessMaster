-- 9. Search games by rating range (White, Black, or Average).
-- Parameters:
-- $1 = rating_target ('white', 'black', or 'average')
-- $2 = min_rating (integer)
-- $3 = max_rating (integer)
-- $4 = limit
-- $5 = offset
-- $6 = sort_by ('newest' or 'highest_rated')

-- ==============================================================================
-- QUERY A: Fetch the paginated results
-- ==============================================================================
SELECT 
    g.game_id,
    g.result,
    g.termination,
    g.played_at,
    g.analysis_available,
    
    -- Opening Data
    o.eco,
    o.name AS opening_name,
    
    -- Time Control Data
    tc.notation AS time_control,
    
    -- White Player Data
    wp.username AS white_username,
    gpw.rating AS white_rating,
    
    -- Black Player Data
    bp.username AS black_username,
    gpb.rating AS black_rating

FROM games g
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
LEFT JOIN opening o ON g.opening_id = o.opening_id
LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id

WHERE g.import_state = 'ready' 
  AND g.result != '*' 
  AND gpw.rating IS NOT NULL 
  AND gpb.rating IS NOT NULL
  AND (
      -- Dynamic filter based on the target parameter
      ($1 = 'white' AND gpw.rating BETWEEN $2 AND $3) OR
      ($1 = 'black' AND gpb.rating BETWEEN $2 AND $3) OR
      ($1 = 'average' AND ((gpw.rating + gpb.rating) / 2) BETWEEN $2 AND $3)
  )
ORDER BY 
    CASE WHEN $6 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $6 = 'highest_rated' THEN GREATEST(gpw.rating, gpb.rating) END DESC,
    g.game_id DESC
LIMIT $4 OFFSET $5;


-- ==============================================================================
-- QUERY B: Live Match Count
-- ==============================================================================
SELECT COUNT(*) AS total_matches
FROM games g
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
WHERE g.import_state = 'ready' 
  AND g.result != '*' 
  AND gpw.rating IS NOT NULL 
  AND gpb.rating IS NOT NULL
  AND (
      ($1 = 'white' AND gpw.rating BETWEEN $2 AND $3) OR
      ($1 = 'black' AND gpb.rating BETWEEN $2 AND $3) OR
      ($1 = 'average' AND ((gpw.rating + gpb.rating) / 2) BETWEEN $2 AND $3)
  );