BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Playlists redesign (19 Nov 2026): an optional description, and the time a playlist last changed.
-- description  stored trimmed, 1 to 500 characters, NULL when there is none.
-- updated_at   moves whenever the playlist itself is edited or a game is added, removed or its note changed.
--              Kept by triggers so every write path, the API or SQL by hand, updates it the same way.
ALTER TABLE playlist ADD COLUMN description text
    CONSTRAINT playlist_description_form CHECK (description IS NULL
        OR (description = btrim(description) AND description <> '' AND char_length(description) <= 500));
ALTER TABLE playlist ADD COLUMN updated_at timestamptz;
-- Existing playlists: their newest entry, or their creation when empty
UPDATE playlist p
SET updated_at = greatest(p.created_at, coalesce(
    (SELECT max(pg.added_at) FROM playlist_game pg WHERE pg.playlist_id = p.playlist_id), p.created_at));
ALTER TABLE playlist ALTER COLUMN updated_at SET DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE playlist ALTER COLUMN updated_at SET NOT NULL;

CREATE FUNCTION touch_playlist() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    -- A change to the playlist row itself
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;
CREATE TRIGGER playlist_touch BEFORE UPDATE OF name, description ON playlist
    FOR EACH ROW EXECUTE FUNCTION touch_playlist();

CREATE FUNCTION touch_playlist_of_entry() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    -- A game added, removed, or its note changed. When the playlist itself is being deleted its row is
    -- already gone and this updates nothing.
    UPDATE playlist SET updated_at = clock_timestamp()
    WHERE playlist_id = coalesce(NEW.playlist_id, OLD.playlist_id);
    RETURN NULL;
END;
$$;
CREATE TRIGGER playlist_game_touch AFTER INSERT OR DELETE OR UPDATE OF note ON playlist_game
    FOR EACH ROW EXECUTE FUNCTION touch_playlist_of_entry();

COMMIT;
