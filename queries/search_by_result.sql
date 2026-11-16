-- 11. Search games by Result (and optionally Termination).
-- Parameters:
-- $1 = result_filter ('1-0', '0-1', or '1/2-1/2')
-- $2 = termination_filter (optional, e.g., 'Time forfeit', pass NULL to ignore)
-- $3 = limit
-- $4 = offset
-- $5 = sort_by ('newest' or 'highest_rated')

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
  AND g.result = $1
  -- If termination is provided, filter by it. Otherwise, ignore it.
  AND ($2::text IS NULL OR g.termination = $2)
ORDER BY 
    CASE WHEN $5 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $5 = 'highest_rated' THEN GREATEST(COALESCE(gpw.rating, 0), COALESCE(gpb.rating, 0)) END DESC,
    g.game_id DESC
LIMIT $3 OFFSET $4;


-- ==============================================================================
-- QUERY B: Live Match Count
-- ==============================================================================
SELECT COUNT(*) AS total_matches
FROM games g
WHERE g.import_state = 'ready' 
  AND g.result = $1
  AND ($2::text IS NULL OR g.termination = $2);