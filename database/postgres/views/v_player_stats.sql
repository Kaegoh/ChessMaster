DROP VIEW IF EXISTS v_player_stats;

CREATE MATERIALIZED VIEW v_player_stats AS
SELECT 
    p.player_id,
    p.username,
    p.country_code,
    
    -- Group by a derived time control category
    CASE 
        WHEN tc.base_seconds IS NULL THEN 'Unknown'
        WHEN tc.base_seconds < 180 THEN 'Bullet'
        WHEN tc.base_seconds < 600 THEN 'Blitz'
        WHEN tc.base_seconds < 1800 THEN 'Rapid'
        ELSE 'Classical'
    END AS time_control_category,

    COUNT(g.game_id) AS total_games,
    COUNT(CASE WHEN g.result = '1-0' AND gp.color = 'white' THEN 1
               WHEN g.result = '0-1' AND gp.color = 'black' THEN 1 END) AS wins,
    COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END) AS draws,
    COUNT(CASE WHEN g.result = '0-1' AND gp.color = 'white' THEN 1
               WHEN g.result = '1-0' AND gp.color = 'black' THEN 1 END) AS losses,
               
    MAX(gp.rating) AS peak_rating,
    AVG(gp.rating)::integer AS average_rating,
    MAX(g.played_at) AS last_played_at
    
FROM players p
JOIN game_player gp ON p.player_id = gp.player_id
JOIN games g ON gp.game_id = g.game_id
LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id
WHERE g.import_state = 'ready'
GROUP BY 
    p.player_id, 
    p.username, 
    p.country_code,
    CASE 
        WHEN tc.base_seconds IS NULL THEN 'Unknown'
        WHEN tc.base_seconds < 180 THEN 'Bullet'
        WHEN tc.base_seconds < 600 THEN 'Blitz'
        WHEN tc.base_seconds < 1800 THEN 'Rapid'
        ELSE 'Classical'
    END;

-- CREATE THE INDEXES ON THE MATERIALIZED VIEW
CREATE UNIQUE INDEX idx_v_player_stats_pk ON v_player_stats (player_id, time_control_category);
CREATE INDEX idx_v_player_stats_username ON v_player_stats (lower(username));