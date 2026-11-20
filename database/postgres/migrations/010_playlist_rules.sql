BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Playlist names: unique within one owner's playlists, ignoring letter case (user decision, 18 Nov 2026);
-- stored trimmed and at most 100 characters. Notes at most 2,000 characters; an empty note is stored as NULL.
CREATE UNIQUE INDEX playlist_owner_name ON playlist (user_id, lower(name));
ALTER TABLE playlist ADD CONSTRAINT playlist_name_form CHECK (name = btrim(name) AND char_length(name) <= 100);
ALTER TABLE playlist_game ADD CONSTRAINT playlist_game_note_form CHECK (note IS NULL OR (note <> '' AND char_length(note) <= 2000));

COMMIT;
