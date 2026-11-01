CREATE OR REPLACE VIEW v_opening_stats AS
SELECT 
    o.opening_id,
    o.eco,
    o.name,
    COUNT(g.game_id) AS total_games,
    
    -- Raw counts
    COUNT(CASE WHEN g.result = '1-0' THEN 1 END) AS white_wins,
    COUNT(CASE WHEN g.result = '0-1' THEN 1 END) AS black_wins,
    COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END) AS draws,
    
    -- Percentages (using NULLIF to prevent division by zero errors)
    ROUND(
        (COUNT(CASE WHEN g.result = '1-0' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2
    ) AS white_win_percentage,
    
    ROUND(
        (COUNT(CASE WHEN g.result = '0-1' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2
    ) AS black_win_percentage,
    
    ROUND(
        (COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2
    ) AS draw_percentage

FROM opening o
JOIN games g ON o.opening_id = g.opening_id
WHERE g.import_state = 'ready'
GROUP BY o.opening_id, o.eco, o.name;