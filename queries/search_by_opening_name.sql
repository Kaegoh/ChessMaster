-- 7. Search games by opening name.
-- Parameters to be passed from the application:
-- $1 = search_term (e.g., 'Sicilian') -> will be wrapped in %...% for partial matching
-- $2 = page_size (e.g., 50)
-- $3 = offset (e.g., 0 for page 1, 50 for page 2)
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
    wp.player_id AS white_player_id,
    wp.username AS white_username,
    gpw.rating AS white_rating,
    
    -- Black Player Data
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
WHERE o.name ILIKE '%' || $1 || '%'   -- Partial match on opening name
  AND g.import_state = 'ready'
  AND g.result != '*'                 -- Only show finished games
ORDER BY 
    CASE WHEN $4 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $4 = 'highest_rated' THEN GREATEST(gpw.rating, gpb.rating) END DESC,
    g.game_id DESC                    -- Tie-breaker for stable pagination
LIMIT $2 OFFSET $3;


-- ==============================================================================
-- QUERY B: Live Match Count (Run this concurrently with Query A)
-- ==============================================================================
-- The frontend needs to know the total number of pages. 
-- We only need to join 'games' and 'opening' to count matches.
SELECT 
    COUNT(*) AS total_matches
FROM opening o
JOIN games g ON o.opening_id = g.opening_id
WHERE o.name ILIKE '%' || $1 || '%'
  AND g.import_state = 'ready'
  AND g.result != '*';


-- ==============================================================================
-- REQUIRED DATABASE INDEXES FOR PERFORMANCE
-- ==============================================================================
-- To make Query A and B fast on a large dataset, run these in pgAdmin:

-- 1. Enable trigram text search for the opening name (Crucial for ILIKE '%...%')
-- CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- CREATE INDEX idx_opening_name_trgm ON opening USING GIN (name gin_trgm_ops);

-- 2. Composite index for the joins and sorting
-- CREATE INDEX idx_games_opening_ready ON games (opening_id, played_at DESC) WHERE import_state = 'ready' AND result != '*';