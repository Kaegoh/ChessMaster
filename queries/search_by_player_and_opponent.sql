-- 8. Search games by player and optional opponent.
-- Parameters:
-- $1 = player_username (e.g., 'MagnusCarlsen')
-- $2 = opponent_username (optional, pass NULL if not used)
-- $3 = limit
-- $4 = offset
-- $5 = sort_by ('newest' or 'highest_rated')

-- ==============================================================================
-- QUERY A: Fetch the paginated results
-- ==============================================================================
WITH target_player AS (
    -- Find the player_id quickly using the lower(username) index
    SELECT player_id 
    FROM players 
    WHERE lower(username) = lower($1)
),
target_games AS MATERIALIZED (
    -- Isolate all game_ids for this player using the game_player_history index
    SELECT gp.game_id, gp.color AS player_color
    FROM game_player gp
    WHERE gp.player_id = (SELECT player_id FROM target_player)
)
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

FROM target_games tg
JOIN games g ON tg.game_id = g.game_id
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
LEFT JOIN opening o ON g.opening_id = o.opening_id
LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id

WHERE g.import_state = 'ready' 
  AND g.result != '*' -- Only show finished games
  AND (
      $2::text IS NULL OR 
      -- If opponent is specified, check if the opponent matches the other side
      (tg.player_color = 'white' AND lower(bp.username) = lower($2)) OR
      (tg.player_color = 'black' AND lower(wp.username) = lower($2))
  )
ORDER BY 
    CASE WHEN $5 = 'newest' THEN g.played_at END DESC,
    CASE WHEN $5 = 'highest_rated' THEN GREATEST(COALESCE(gpw.rating, 0), COALESCE(gpb.rating, 0)) END DESC,
    g.game_id DESC
LIMIT $3 OFFSET $4;


-- ==============================================================================
-- QUERY B: Live Match Count
-- ==============================================================================
-- Run this concurrently to tell the frontend how many total pages exist.
WITH target_player AS (
    SELECT player_id FROM players WHERE lower(username) = lower($1)
),
target_games AS MATERIALIZED (
    SELECT gp.game_id, gp.color AS player_color
    FROM game_player gp
    WHERE gp.player_id = (SELECT player_id FROM target_player)
)
SELECT COUNT(*) AS total_matches
FROM target_games tg
JOIN games g ON tg.game_id = g.game_id
JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
JOIN players wp ON gpw.player_id = wp.player_id
JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
JOIN players bp ON gpb.player_id = bp.player_id
WHERE g.import_state = 'ready' 
  AND g.result != '*'
  AND (
      $2::text IS NULL OR 
      (tg.player_color = 'white' AND lower(bp.username) = lower($2)) OR
      (tg.player_color = 'black' AND lower(wp.username) = lower($2))
  );