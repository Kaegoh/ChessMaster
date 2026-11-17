-- 7. Search games by opening name.
-- Parameters to be passed from the application:
-- $1 = search_term (e.g., 'Sicilian') -> will be wrapped in %...% for partial matching
-- $2 = page_size (e.g., 50)
-- $3 = offset (e.g., 0 for page 1, 50 for page 2)
-- $4 = sort_by ('newest' or 'highest_rated')

SELECT 
    g.game_id,
    g.result,
    g.termination,
    g.played_at,
    g.analysis_available,
    
    o.eco,
    o.name AS opening_name,
    
    tc.notation AS time_control,
    
    wp.player_id AS white_player_id,
    wp.username AS white_username,
    gpw.rating AS white_rating,
    
    bp.player_id AS black_player_id,
    bp.username AS black_username,
    gpb.rating AS black_rating

FROM opening o
JOIN games g ON o.opening_id = g.opening_id
JOIN time_control tc ON g.time_control_id = tc.time_control_id
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
WHERE o.name ILIKE '%' || $1 || '%'   
  AND g.import_state = 'ready'
  AND g.result != '*'                 
ORDER BY 
    CASE WHEN $4 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $4 = 'highest_rated' THEN GREATEST(gpw.rating, gpb.rating) END DESC,
    g.game_id DESC                    
LIMIT $2 OFFSET $3;

-- SPLIT --

SELECT 
    COUNT(*) AS total_matches
FROM opening o
JOIN games g ON o.opening_id = g.opening_id
WHERE o.name ILIKE '%' || $1 || '%'
  AND g.import_state = 'ready'
  AND g.result != '*';
