-- Benchmark only: remove keys and indexes on large tables before bulk load
ALTER TABLE playlist_game DROP CONSTRAINT playlist_game_game_id_fkey;
ALTER TABLE game_player DROP CONSTRAINT game_player_game_id_fkey, DROP CONSTRAINT game_player_player_id_fkey,
  DROP CONSTRAINT game_player_pkey, DROP CONSTRAINT game_player_game_id_player_id_key;
ALTER TABLE games DROP CONSTRAINT games_time_control_id_fkey, DROP CONSTRAINT games_opening_id_fkey,
  DROP CONSTRAINT games_tournament_id_fkey, DROP CONSTRAINT games_uploaded_by_fkey, DROP CONSTRAINT games_pkey;
DROP INDEX games_opening_date, games_date_page, games_tournament_lookup, games_uploader_lookup,
  games_upload_fingerprint, games_time_control_lookup, game_player_history;
