BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Player leaderboard (added 19 Nov 2026): one row per Lichess player, scope and period, for players with at
-- least 5 games in that scope and period. It serves GET /api/leaderboard: any sort, a time class filter, a
-- minimum number of games and a recent period, none of which v_player_totals (011) can answer.
--   scope   'all', or one time class. Ultrabullet (estimated time under 30 s) is split out of bullet because
--           Lichess rates it separately, as on the player page; otherwise the speed rule is the Lichess one.
--   period  'all', or the last 14 or 7 days counted back from the newest dataset game (the data is historical,
--           so "recent" is relative to the data, not to today).
-- Record rules follow v_player_totals: games counts every ready game, won/drew/lost count finished ones.
-- The three rating columns refer to rating_class: the scope's own class, or for scope 'all' the player's most
-- played class, because a rating only means something inside one time class.
-- Uploaded players are excluded (each upload has its own unmerged player rows).
-- Refresh after imports and after deleting a dataset game, with v_player_totals:
--   REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_board;
CREATE MATERIALIZED VIEW v_player_board AS
WITH bounds AS (
    SELECT min(played_at) AS oldest, max(played_at) AS newest
    FROM games WHERE import_state = 'ready' AND source = 'lichess'
),
periods (period, since) AS (
    SELECT 'all', oldest FROM bounds
    UNION ALL SELECT '14', newest - interval '14 days' FROM bounds
    UNION ALL SELECT '7', newest - interval '7 days' FROM bounds
),
played AS (
    -- One row per game of a Lichess player
    SELECT gp.player_id, g.game_id, g.played_at, gp.rating, gp.title_at_game,
           CASE WHEN tc.base_seconds IS NULL THEN NULL
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 30 THEN 'ultrabullet'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 180 THEN 'bullet'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 480 THEN 'blitz'
                WHEN tc.base_seconds + 40 * tc.increment_seconds < 1500 THEN 'rapid'
                ELSE 'classical' END AS time_class,
           CASE WHEN g.result = '1/2-1/2' THEN 'drew'
                WHEN (gp.color = 'white' AND g.result = '1-0') OR (gp.color = 'black' AND g.result = '0-1') THEN 'won'
                WHEN g.result IN ('1-0', '0-1') THEN 'lost' END AS outcome,
           btrim(split_part(o.name, ':', 1)) AS family
    FROM players p
    JOIN game_player gp ON gp.player_id = p.player_id
    JOIN games g ON g.game_id = gp.game_id
    LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
    LEFT JOIN opening o ON o.opening_id = g.opening_id
    WHERE p.source = 'lichess' AND g.import_state = 'ready'
),
scoped AS (
    -- Games without a date belong to the whole dataset only
    SELECT pr.period, pl.*
    FROM played pl
    JOIN periods pr ON pr.period = 'all' OR pl.played_at >= pr.since
),
by_class AS (
    SELECT period, player_id, time_class,
           count(*) AS games,
           count(*) FILTER (WHERE outcome = 'won') AS won,
           count(*) FILTER (WHERE outcome = 'drew') AS drew,
           count(*) FILTER (WHERE outcome = 'lost') AS lost,
           sum(rating) AS rating_sum, count(rating) AS rating_n,
           -- Ratings in playing order: the first and last give the change over the period
           array_agg(rating ORDER BY played_at, game_id) FILTER (WHERE rating IS NOT NULL) AS ratings,
           max(rating) AS peak,
           max(played_at) AS last_played,
           -- The title at the latest game that reported one
           (array_agg(title_at_game ORDER BY played_at DESC, game_id DESC) FILTER (WHERE title_at_game IS NOT NULL))[1] AS title
    FROM scoped
    GROUP BY period, player_id, time_class
),
overall AS (
    SELECT period, player_id,
           sum(games) AS games, sum(won) AS won, sum(drew) AS drew, sum(lost) AS lost,
           sum(rating_sum) AS rating_sum, sum(rating_n) AS rating_n,
           max(last_played) AS last_played,
           (array_agg(title ORDER BY last_played DESC, time_class) FILTER (WHERE title IS NOT NULL))[1] AS title,
           jsonb_agg(jsonb_build_object('timeClass', time_class, 'games', games) ORDER BY games DESC, time_class)
               FILTER (WHERE time_class IS NOT NULL) AS mix
    FROM by_class
    GROUP BY period, player_id
    HAVING sum(games) >= 5
),
main_class AS (
    -- Most played time class; ties go to the alphabetically first so the choice is stable
    SELECT DISTINCT ON (period, player_id) period, player_id, time_class, ratings, peak
    FROM by_class
    WHERE time_class IS NOT NULL
    ORDER BY period, player_id, games DESC, time_class
),
family_counts AS (
    -- Openings per class and, through the second grouping set, over every class (in_class = 0)
    SELECT period, player_id, time_class, family, count(*) AS games, grouping(time_class) = 0 AS in_class
    FROM scoped
    WHERE family IS NOT NULL AND family <> ''
    GROUP BY GROUPING SETS ((period, player_id, time_class, family), (period, player_id, family))
),
favourite AS (
    SELECT DISTINCT ON (period, player_id, in_class, time_class) period, player_id, in_class, time_class, family
    FROM family_counts
    ORDER BY period, player_id, in_class, time_class, games DESC, family
),
board AS (
    SELECT o.period, o.player_id, 'all'::text AS scope,
           o.games, o.won, o.drew, o.lost, o.rating_sum, o.rating_n, o.last_played, o.title, o.mix,
           m.time_class AS rating_class, m.ratings, m.peak, f.family AS favourite_opening
    FROM overall o
    LEFT JOIN main_class m ON m.period = o.period AND m.player_id = o.player_id
    LEFT JOIN favourite f ON f.period = o.period AND f.player_id = o.player_id AND NOT f.in_class
    UNION ALL
    SELECT c.period, c.player_id, c.time_class,
           c.games, c.won, c.drew, c.lost, c.rating_sum, c.rating_n, c.last_played, c.title,
           jsonb_build_array(jsonb_build_object('timeClass', c.time_class, 'games', c.games)),
           c.time_class, c.ratings, c.peak, f.family
    FROM by_class c
    LEFT JOIN favourite f ON f.period = c.period AND f.player_id = c.player_id AND f.in_class
                         AND f.time_class = c.time_class
    WHERE c.time_class IS NOT NULL AND c.games >= 5
)
SELECT b.player_id,
       p.username,
       p.lichess_id COLLATE "C" AS username_key,
       b.title,
       b.scope,
       b.period,
       b.games::integer AS games,
       b.won::integer AS won,
       b.drew::integer AS drew,
       b.lost::integer AS lost,
       -- Percent with one decimal: a win is 1, a draw one half
       round(100.0 * (b.won + b.drew / 2.0) / nullif(b.won + b.drew + b.lost, 0), 1) AS score,
       round(b.rating_sum::numeric / nullif(b.rating_n, 0))::integer AS avg_rating,
       b.rating_class,
       b.ratings[array_upper(b.ratings, 1)] AS rating,
       b.peak,
       b.ratings[array_upper(b.ratings, 1)] - b.ratings[1] AS rating_change,
       b.mix,
       b.favourite_opening,
       b.last_played,
       pr.since AS period_from,
       bounds.newest AS period_to
FROM board b
JOIN players p ON p.player_id = b.player_id
JOIN periods pr ON pr.period = b.period
CROSS JOIN bounds;

-- Unique key required by REFRESH CONCURRENTLY
CREATE UNIQUE INDEX v_player_board_key ON v_player_board (player_id, scope, period);
-- One index per sort tab, each led by the scope and period every request fixes
CREATE INDEX v_player_board_games ON v_player_board (scope, period, games DESC, username_key, player_id);
CREATE INDEX v_player_board_rating ON v_player_board (scope, period, rating DESC NULLS LAST, username_key, player_id);
CREATE INDEX v_player_board_score ON v_player_board (scope, period, score DESC NULLS LAST, username_key, player_id);
CREATE INDEX v_player_board_change ON v_player_board (scope, period, rating_change DESC NULLS LAST, username_key, player_id);
-- Name search inside a scope and period
CREATE INDEX v_player_board_name ON v_player_board (scope, period, username_key);

COMMIT;
