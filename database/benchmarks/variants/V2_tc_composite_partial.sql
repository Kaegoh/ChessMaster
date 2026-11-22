DROP INDEX IF EXISTS games_time_control_lookup, games_tc_v1, games_tc_v2, games_tc_v3;
CREATE INDEX games_tc_v2 ON games (time_control_id, played_at, game_id) WHERE import_state = 'ready';
