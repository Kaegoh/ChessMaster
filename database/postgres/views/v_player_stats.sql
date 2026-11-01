CREATE OR REPLACE VIEW v_player_stats AS
SELECT 
    p.player_id,
    p.username,
    p.country_code,
    COUNT(gp.game_id) AS total_games,
    
    -- Win/Loss/Draw Calculations
    COUNT(CASE WHEN g.result = '1-0' AND gp.color = 'white' THEN 1
               WHEN g.result = '0-1' AND gp.color = 'black' THEN 1 END) AS wins,
    COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END) AS draws,
    COUNT(CASE WHEN g.result = '0-1' AND gp.color = 'white' THEN 1
               WHEN g.result = '1-0' AND gp.color = 'black' THEN 1 END) AS losses,
               
    -- Ratings
    MAX(gp.rating) AS peak_rating,
    AVG(gp.rating)::integer AS average_rating,
    MAX(g.played_at) AS last_played_at
    
FROM players p
JOIN game_player gp ON p.player_id = gp.player_id
JOIN games g ON gp.game_id = g.game_id
WHERE g.import_state = 'ready'
GROUP BY p.player_id, p.username, p.country_code;