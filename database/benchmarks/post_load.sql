-- Restore the exact 001 and 002 keys and indexes, validating all rows
\timing on
SET maintenance_work_mem = '1GB';
ALTER TABLE games ADD CONSTRAINT games_pkey PRIMARY KEY (game_id);
ALTER TABLE game_player ADD CONSTRAINT game_player_pkey PRIMARY KEY (game_id, color);
ALTER TABLE game_player ADD CONSTRAINT game_player_game_id_player_id_key UNIQUE (game_id, player_id);
ALTER TABLE games ADD CONSTRAINT games_opening_id_fkey FOREIGN KEY (opening_id) REFERENCES opening ON DELETE RESTRICT;
ALTER TABLE games ADD CONSTRAINT games_tournament_id_fkey FOREIGN KEY (tournament_id) REFERENCES tournament ON DELETE RESTRICT;
ALTER TABLE games ADD CONSTRAINT games_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES users ON DELETE RESTRICT;
ALTER TABLE games ADD CONSTRAINT games_time_control_id_fkey FOREIGN KEY (time_control_id) REFERENCES time_control(time_control_id) ON DELETE RESTRICT;
ALTER TABLE game_player ADD CONSTRAINT game_player_game_id_fkey FOREIGN KEY (game_id) REFERENCES games ON DELETE CASCADE;
ALTER TABLE game_player ADD CONSTRAINT game_player_player_id_fkey FOREIGN KEY (player_id) REFERENCES players ON DELETE RESTRICT;
ALTER TABLE playlist_game ADD CONSTRAINT playlist_game_game_id_fkey FOREIGN KEY (game_id) REFERENCES games ON DELETE CASCADE;
CREATE INDEX games_opening_date ON games (opening_id, played_at);
CREATE INDEX games_date_page ON games (played_at, game_id) WHERE import_state = 'ready';
CREATE INDEX games_tournament_lookup ON games (tournament_id);
CREATE INDEX games_uploader_lookup ON games (uploaded_by);
CREATE UNIQUE INDEX games_upload_fingerprint ON games (uploaded_by, content_hash) WHERE source = 'upload' AND uploaded_by IS NOT NULL;
CREATE INDEX games_time_control_lookup ON games (time_control_id);
CREATE INDEX game_player_history ON game_player (player_id, game_id);
-- Set based replacement for the skipped participant triggers
SELECT count(*) AS ready_games_without_two_participants FROM games g
WHERE import_state = 'ready' AND (SELECT count(*) FROM game_player gp WHERE gp.game_id = g.game_id) <> 2;
VACUUM ANALYZE;
