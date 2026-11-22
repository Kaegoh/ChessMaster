DROP INDEX IF EXISTS game_player_colour_v4;
CREATE INDEX game_player_colour_v4 ON game_player (player_id, color, game_id);
