-- Insert 100k copies of existing rows with a suffixed id, timed, then roll back
BEGIN;
SET LOCAL session_replication_role = replica;
\timing on
INSERT INTO games SELECT game_id || '~', source, source_url, result, termination, played_at, rated, opening_id,
  tournament_id, uploaded_by, import_state, content_hash, analysis_available, imported_at, time_control_id
FROM games TABLESAMPLE system_rows(100000);
\timing off
ROLLBACK;
