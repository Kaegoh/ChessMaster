-- Read only: reports which PostgreSQL migrations are applied and what data is loaded
-- Run: psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -f handoff/check_postgres.sql
\pset footer off
\echo
\echo 'Migrations (each row checks one object that the migration creates)'
SELECT m.migration, m.marker,
       -- The marker is a table, view or index; for 015, which adds only columns and triggers, a trigger
       CASE WHEN to_regclass('public.' || m.marker) IS NOT NULL
                 OR EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgname = m.marker AND NOT t.tgisinternal)
            THEN 'applied' ELSE 'MISSING' END AS state
FROM (VALUES
    ('001_initial_schema', 'users'),
    ('002_bcnf_refinement', 'time_control'),
    ('003_time_control_index', 'games_time_control_ready'),
    ('004_sessions', 'app_session'),
    ('005_rating_index', 'game_player_rating_order'),
    ('006_move_tokens', 'game_move_tokens'),
    ('007_game_positions', 'game_positions'),
    ('008_game_length_index', 'game_move_tokens_length'),
    ('009_game_endings', 'game_endings'),
    ('010_playlist_rules', 'playlist_owner_name'),
    ('011_player_totals', 'v_player_totals'),
    ('012_game_rating_sums', 'game_rating_sums'),
    ('013_player_board', 'v_player_board'),
    ('014_explorer_pending', 'explorer_pending'),
    ('015_playlist_details', 'playlist_game_touch')
) AS m(migration, marker)
ORDER BY m.migration;

SELECT to_regclass('public.games') IS NOT NULL AS has_games,
       to_regclass('public.time_control') IS NOT NULL AS has_002,
       to_regclass('public.game_move_tokens') IS NOT NULL AS has_006,
       to_regclass('public.game_positions') IS NOT NULL AS has_007,
       to_regclass('public.game_endings') IS NOT NULL AS has_009,
       to_regclass('public.game_rating_sums') IS NOT NULL AS has_012 \gset

\if :has_games
\echo 'Games by state and source (expect one row: ready, lichess and the size of the dataset loaded)'
SELECT import_state,
       CASE WHEN game_id LIKE 'UPL:%' THEN 'upload' ELSE 'lichess' END AS source,
       count(*) AS games
FROM games GROUP BY 1, 2 ORDER BY 1, 2;

\echo 'Fingerprint of the ready Lichess game IDs (compare with USER_MANUAL.md)'
SELECT count(*) AS ready_lichess_games,
       encode(sha256(convert_to(coalesce(string_agg(game_id, E'\n' ORDER BY game_id COLLATE "C"), ''), 'UTF8')), 'hex') AS id_fingerprint
FROM games WHERE import_state = 'ready' AND game_id NOT LIKE 'UPL:%';
\else
\echo 'No games table: the schema has not been applied to this database.'
\endif

\if :has_006
\echo 'Ready games without a game_move_tokens row (must be 0)'
SELECT count(*) AS missing FROM games g WHERE g.import_state = 'ready'
  AND NOT EXISTS (SELECT 1 FROM game_move_tokens t WHERE t.game_id = g.game_id);
\endif
\if :has_007
\echo 'Ready games without a game_positions row (must be 0)'
SELECT count(*) AS missing FROM games g WHERE g.import_state = 'ready'
  AND NOT EXISTS (SELECT 1 FROM game_positions t WHERE t.game_id = g.game_id);
\endif
\if :has_009
\echo 'Ready games without a game_endings row (must be 0)'
SELECT count(*) AS missing FROM games g WHERE g.import_state = 'ready'
  AND NOT EXISTS (SELECT 1 FROM game_endings t WHERE t.game_id = g.game_id);
\endif
\if :has_012
\echo 'Ready games without a game_rating_sums row (must be 0)'
SELECT count(*) AS missing FROM games g WHERE g.import_state = 'ready'
  AND NOT EXISTS (SELECT 1 FROM game_rating_sums t WHERE t.game_id = g.game_id);
\endif
