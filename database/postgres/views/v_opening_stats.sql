DROP MATERIALIZED VIEW IF EXISTS v_opening_stats;

CREATE MATERIALIZED VIEW v_opening_stats AS
SELECT 
    o.opening_id,
    o.eco,
    o.name,
    COUNT(g.game_id) AS total_games,
    
    COUNT(CASE WHEN g.result = '1-0' THEN 1 END) AS white_wins,
    COUNT(CASE WHEN g.result = '0-1' THEN 1 END) AS black_wins,
    COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END) AS draws,
    
    ROUND((COUNT(CASE WHEN g.result = '1-0' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2) AS white_win_percentage,
    ROUND((COUNT(CASE WHEN g.result = '0-1' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2) AS black_win_percentage,
    ROUND((COUNT(CASE WHEN g.result = '1/2-1/2' THEN 1 END)::numeric / NULLIF(COUNT(g.game_id), 0)) * 100, 2) AS draw_percentage

FROM opening o
JOIN games g ON o.opening_id = g.opening_id
WHERE g.import_state = 'ready' 
  AND g.result IN ('1-0', '0-1', '1/2-1/2') -- Exclude unfinished/aborted games
GROUP BY o.opening_id, o.eco, o.name;

CREATE UNIQUE INDEX idx_v_opening_stats_pk ON v_opening_stats (opening_id);
CREATE INDEX idx_v_opening_stats_eco ON v_opening_stats (eco);
CREATE INDEX idx_v_opening_stats_name ON v_opening_stats (lower(name));