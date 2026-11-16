WITH continuations AS (
    SELECT *
    FROM jsonb_to_recordset(
        convert_from(decode(:'rows_b64', 'base64'), 'UTF8')::jsonb
    ) AS m("gameId" text, uci text, san text)
),
eligible AS (
    SELECT g.game_id, m.san, m.uci, g.result, g.analysis_available,
           (w.rating::numeric + b.rating) / 2 AS average_rating
    FROM continuations AS m
    JOIN public.games AS g ON g.game_id = m."gameId"
    JOIN public.game_player AS w ON w.game_id = g.game_id AND w.color = 'white'
    JOIN public.game_player AS b ON b.game_id = g.game_id AND b.color = 'black'
    WHERE g.import_state = 'ready'
      AND g.result IN ('1-0', '1/2-1/2', '0-1')
      AND (NOT (:'analysis_only')::boolean OR g.analysis_available)
),
matched AS (
    SELECT *
    FROM eligible
    WHERE average_rating BETWEEN (:'rating_min')::numeric AND (:'rating_max')::numeric
),
tallies AS (
    SELECT uci, min(san) AS san,
           count(DISTINCT game_id) AS games,
           count(DISTINCT game_id) FILTER (WHERE result = '1-0') AS white,
           count(DISTINCT game_id) FILTER (WHERE result = '1/2-1/2') AS draws,
           count(DISTINCT game_id) FILTER (WHERE result = '0-1') AS black
    FROM matched
    GROUP BY GROUPING SETS ((), (uci))
),
percentages AS (
    SELECT *,
           coalesce(round(100.0 * white / nullif(games, 0), 2), 0) AS "whitePct",
           coalesce(round(100.0 * draws / nullif(games, 0), 2), 0) AS "drawPct",
           coalesce(round(100.0 * black / nullif(games, 0), 2), 0) AS "blackPct"
    FROM tallies
),
top_games AS (
    SELECT DISTINCT game_id, average_rating, result, analysis_available
    FROM matched
    ORDER BY average_rating DESC, game_id
    LIMIT 8
)
SELECT jsonb_pretty(jsonb_build_object(
    'position', (
        SELECT to_jsonb(p) - 'uci' - 'san'
        FROM percentages AS p WHERE uci IS NULL
    ),
    'moves', coalesce((
        SELECT jsonb_agg(p ORDER BY games DESC, uci)
        FROM percentages AS p WHERE uci IS NOT NULL
    ), '[]'::jsonb),
    'topGames', coalesce((
        SELECT jsonb_agg(t ORDER BY average_rating DESC, game_id)
        FROM top_games AS t
    ), '[]'::jsonb)
)) AS explorer;