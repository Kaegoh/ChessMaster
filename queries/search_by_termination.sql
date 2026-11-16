-- 12. Search games by Termination.
-- Parameters:
-- $1 = termination_filter (e.g., 'Time forfeit', 'Normal', 'Abandoned')
-- $2 = limit
-- $3 = offset
-- $4 = sort_by ('newest' or 'highest_rated')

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
  -- Using ILIKE to prevent case-sensitivity issues from the frontend
  AND g.termination ILIKE $1
ORDER BY 
    CASE WHEN $4 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $4 = 'highest_rated' THEN GREATEST(COALESCE(gpw.rating, 0), COALESCE(gpb.rating, 0)) END DESC,
    g.game_id DESC
LIMIT $2 OFFSET $3;


-- ==============================================================================
-- QUERY B: Live Match Count
-- ==============================================================================
SELECT COUNT(*) AS total_matches
FROM games g
WHERE g.import_state = 'ready' 
  AND g.result != '*' 
  AND g.termination ILIKE $1;