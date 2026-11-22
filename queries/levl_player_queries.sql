-- Levl, task 4: player list, suggestions, and player page on the 1M dataset.
-- Read-only prepared queries. Run once in one PostgreSQL session, then EXECUTE
-- the needed statement with bound values. Empty prefix means all players.
-- The ranking rule agreed for this work is most ready games played.

-- $1 literal username prefix, $2 page size, $3 offset.
PREPARE levl_ranked_players(text, integer, integer) AS
WITH matched AS MATERIALIZED (
    SELECT player_id, username
    FROM players
    WHERE starts_with(lower(username), lower($1))
)
SELECT m.player_id, m.username, count(g.game_id) AS games_played
FROM matched m
LEFT JOIN game_player gp ON gp.player_id = m.player_id
LEFT JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready'
GROUP BY m.player_id, m.username
ORDER BY games_played DESC, lower(m.username), m.player_id
LIMIT $2 OFFSET $3;
-- Example: EXECUTE levl_ranked_players('mai', 10, 0);

-- Total players matching the same prefix, for pagination.
PREPARE levl_ranked_players_count(text) AS
SELECT count(*) AS matching_players
FROM players
WHERE starts_with(lower(username), lower($1));
-- Example: EXECUTE levl_ranked_players_count('mai');

-- Literal prefix semantics: '%' and '_' typed by a user are not wildcards.
-- The current lower(username) index did not accelerate the earlier LIKE-only
-- 'mai' test; benchmark evidence and a possible index change are in the handoff.
PREPARE levl_player_suggestions(text, integer) AS
SELECT player_id, username
FROM players
WHERE starts_with(lower(username), lower($1))
ORDER BY lower(username), player_id
LIMIT $2;
-- Example: EXECUTE levl_player_suggestions('mai', 10);

-- Player record. Total includes unfinished ready games; percentages use
-- finished ready games only. Latest title is the most recently reported title.
PREPARE levl_player_record(bigint) AS
WITH record AS (
    SELECT p.player_id, p.username, p.country_code,
           count(g.game_id) AS total_games,
           count(g.game_id) FILTER (WHERE g.result IN ('1-0', '0-1', '1/2-1/2')) AS finished_games,
           count(g.game_id) FILTER (WHERE (gp.color = 'white' AND g.result = '1-0')
                                          OR (gp.color = 'black' AND g.result = '0-1')) AS wins,
           count(g.game_id) FILTER (WHERE g.result = '1/2-1/2') AS draws,
           count(g.game_id) FILTER (WHERE (gp.color = 'white' AND g.result = '0-1')
                                          OR (gp.color = 'black' AND g.result = '1-0')) AS losses
    FROM players p
    LEFT JOIN game_player gp ON gp.player_id = p.player_id
    LEFT JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready'
    WHERE p.player_id = $1
    GROUP BY p.player_id, p.username, p.country_code
)
SELECT r.*,
       round(100.0 * (r.wins + 0.5 * r.draws) / NULLIF(r.finished_games, 0), 1) AS score_pct,
       (
           SELECT gp.title_at_game
           FROM game_player gp JOIN games g USING (game_id)
           WHERE gp.player_id = r.player_id AND g.import_state = 'ready'
             AND gp.title_at_game IS NOT NULL
           ORDER BY g.played_at DESC NULLS LAST, g.game_id DESC
           LIMIT 1
       ) AS latest_reported_title
FROM record r;
-- Example: EXECUTE levl_player_record(2907);

-- Rating history uses the PGN's reported rating_diff, not a difference between
-- adjacent sampled games. Category boundaries match v_player_stats.sql (Lichess rule,
-- base + 40 x increment, as in backend/app/chess_rules.py).
-- $1 player_id, $2 category (Bullet/Blitz/Rapid/Classical/Unknown), $3 limit.
PREPARE levl_rating_history(bigint, text, integer) AS
WITH rated_games AS (
    SELECT g.game_id, g.played_at, gp.rating,
           gp.rating_diff AS reported_change,
           CASE WHEN tc.base_seconds IS NULL THEN 'Unknown'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 180 THEN 'Bullet'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 480 THEN 'Blitz'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 1500 THEN 'Rapid'
                ELSE 'Classical' END AS time_control_category
    FROM game_player gp
    JOIN games g USING (game_id)
    LEFT JOIN time_control tc USING (time_control_id)
    WHERE gp.player_id = $1 AND g.import_state = 'ready'
      AND g.rated IS TRUE AND g.result <> '*'
      AND g.played_at IS NOT NULL AND gp.rating IS NOT NULL
), history AS (
    SELECT game_id, played_at, rating, reported_change,
           round(avg(rating) OVER (
               ORDER BY played_at, game_id
               ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
           ), 1) AS rolling_five_sample_rating
    FROM rated_games
    WHERE time_control_category = $2
)
SELECT game_id, played_at, rating, reported_change, rolling_five_sample_rating
FROM history
ORDER BY played_at DESC, game_id DESC
LIMIT $3;
-- Example: EXECUTE levl_rating_history(2907, 'Blitz', 20);

-- Most-played openings: top N separately for White and Black.
-- Unfinished games are excluded from win/draw/loss counts.
PREPARE levl_player_openings(bigint, integer) AS
WITH opening_counts AS (
    SELECT gp.color, o.opening_id, o.eco, o.name, count(*) AS games,
           count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '1-0')
                                  OR (gp.color = 'black' AND g.result = '0-1')) AS wins,
           count(*) FILTER (WHERE g.result = '1/2-1/2') AS draws,
           count(*) FILTER (WHERE (gp.color = 'white' AND g.result = '0-1')
                                  OR (gp.color = 'black' AND g.result = '1-0')) AS losses
    FROM game_player gp
    JOIN games g USING (game_id)
    JOIN opening o USING (opening_id)
    WHERE gp.player_id = $1 AND g.import_state = 'ready' AND g.result <> '*'
    GROUP BY gp.color, o.opening_id, o.eco, o.name
), ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY color
        ORDER BY games DESC, eco NULLS LAST, name, opening_id
    ) AS rank_in_color
    FROM opening_counts
)
SELECT color, eco, name, games, wins, draws, losses
FROM ranked
WHERE rank_in_color <= $2
ORDER BY color, rank_in_color;
-- Example: EXECUTE levl_player_openings(2907, 10);

-- Recent games include finished, unfinished, and no-move ready games.
-- $1 player_id, $2 page size, $3 offset.
PREPARE levl_player_recent(bigint, integer, integer) AS
SELECT g.game_id, g.played_at, opponent.username AS opponent,
       gp.color,
       CASE WHEN g.result = '*' THEN 'unfinished'
            WHEN g.result = '1/2-1/2' THEN 'draw'
            WHEN (gp.color = 'white' AND g.result = '1-0')
              OR (gp.color = 'black' AND g.result = '0-1') THEN 'win'
            ELSE 'loss' END AS outcome,
       gp.rating, tc.notation AS time_control, o.name AS opening
FROM game_player gp
JOIN games g USING (game_id)
JOIN game_player other_gp ON other_gp.game_id = g.game_id AND other_gp.color <> gp.color
JOIN players opponent ON opponent.player_id = other_gp.player_id
LEFT JOIN time_control tc USING (time_control_id)
LEFT JOIN opening o USING (opening_id)
WHERE gp.player_id = $1 AND g.import_state = 'ready'
ORDER BY g.played_at DESC NULLS LAST, g.game_id DESC
LIMIT $2 OFFSET $3;
-- Example: EXECUTE levl_player_recent(2907, 20, 0);
