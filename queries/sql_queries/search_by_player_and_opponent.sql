-- 8. Search games by player and optional opponent.
-- Parameters:
-- $1 = player_username (e.g., 'MagnusCarlsen')
-- $2 = opponent_username (optional, pass NULL if not used)
-- $3 = limit
-- $4 = offset
-- $5 = sort_by ('newest' or 'highest_rated')

WITH target_player AS (
    SELECT player_id 
    FROM players 
    WHERE lower(username) = lower($1)
),
target_games AS MATERIALIZED (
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
    
    o.eco,
    o.name AS opening_name,
    
    tc.notation AS time_control,
    
    wp.username AS white_username,
    gpw.rating AS white_rating,
    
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
  AND g.result != '*' 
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

-- SPLIT --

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