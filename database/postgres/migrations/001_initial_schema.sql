BEGIN;
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE users (
    user_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL CHECK (btrim(username) <> ''),
    password_hash text NOT NULL CHECK (btrim(password_hash) <> ''),
    role text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'superuser')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX users_username_unique ON users (lower(username));

CREATE TABLE players (
    player_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL CHECK (btrim(source) <> ''),
    lichess_id text COLLATE "C" UNIQUE,
    username text NOT NULL CHECK (btrim(username) <> ''),
    country_code text CHECK (country_code IS NULL OR btrim(country_code) <> ''),
    CHECK (lichess_id IS NULL OR (lichess_id <> '' AND lichess_id = lower(lichess_id))),
    CHECK (source <> 'lichess' OR lichess_id IS NOT NULL)
);
CREATE INDEX players_username_search ON players (lower(username));

CREATE TABLE opening (
    opening_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    eco text CHECK (eco ~ '^[A-E][0-9]{2}$'),
    name text NOT NULL CHECK (btrim(name) <> ''),
    UNIQUE NULLS NOT DISTINCT (eco, name)
);
CREATE INDEX opening_eco_lookup ON opening (eco);

CREATE TABLE tournament (
    tournament_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL CHECK (btrim(source) <> ''),
    event_kind text NOT NULL CHECK (btrim(event_kind) <> ''),
    source_tournament_id text COLLATE "C" NOT NULL CHECK (btrim(source_tournament_id) <> ''),
    name text CHECK (name IS NULL OR btrim(name) <> ''),
    UNIQUE (source, event_kind, source_tournament_id)
);

CREATE SEQUENCE upload_game_number MINVALUE 0 MAXVALUE 65535 START 0 NO CYCLE;
CREATE FUNCTION allocate_upload_game_id() RETURNS text
LANGUAGE sql VOLATILE SET search_path = public, pg_catalog AS $$
    SELECT 'UPL:' || upper(lpad(to_hex(nextval('public.upload_game_number')), 4, '0'));
$$;

CREATE TABLE games (
    game_id text COLLATE "C" PRIMARY KEY CHECK (btrim(game_id) <> ''),
    source text NOT NULL CHECK (btrim(source) <> ''),
    source_url text,
    result text NOT NULL CHECK (result IN ('1-0', '0-1', '1/2-1/2', '*')),
    termination text,
    played_at timestamptz,
    source_date text,
    source_time text,
    time_control text,
    base_seconds integer CHECK (base_seconds >= 0),
    increment_seconds integer CHECK (increment_seconds >= 0),
    rated boolean,
    event text,
    opening_id bigint REFERENCES opening ON DELETE RESTRICT,
    tournament_id bigint REFERENCES tournament ON DELETE RESTRICT,
    uploaded_by bigint REFERENCES users ON DELETE RESTRICT,
    import_state text NOT NULL DEFAULT 'pending' CHECK (import_state IN ('pending', 'ready', 'failed')),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    analysis_available boolean NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((base_seconds IS NULL) = (increment_seconds IS NULL)),
    CHECK (base_seconds IS NULL OR time_control IS NOT NULL),
    CHECK (source <> 'upload' OR uploaded_by IS NOT NULL)
);
CREATE INDEX games_opening_date ON games (opening_id, played_at);
CREATE INDEX games_date_page ON games (played_at, game_id) WHERE import_state = 'ready';
CREATE INDEX games_tournament_lookup ON games (tournament_id);
CREATE INDEX games_uploader_lookup ON games (uploaded_by);
CREATE UNIQUE INDEX games_upload_fingerprint ON games (uploaded_by, content_hash)
    WHERE source = 'upload' AND uploaded_by IS NOT NULL;

CREATE TABLE game_player (
    game_id text COLLATE "C" NOT NULL REFERENCES games ON DELETE CASCADE,
    color text NOT NULL CHECK (color IN ('white', 'black')),
    player_id bigint NOT NULL REFERENCES players ON DELETE RESTRICT,
    rating integer CHECK (rating >= 0),
    rating_diff integer,
    title_at_game text CHECK (title_at_game IS NULL OR btrim(title_at_game) <> ''),
    PRIMARY KEY (game_id, color),
    UNIQUE (game_id, player_id)
);
CREATE INDEX game_player_history ON game_player (player_id, game_id);

CREATE TABLE playlist (
    playlist_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    name text NOT NULL CHECK (btrim(name) <> ''),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX playlist_owner_lookup ON playlist (user_id);

CREATE TABLE playlist_game (
    playlist_id bigint NOT NULL REFERENCES playlist ON DELETE CASCADE,
    game_id text COLLATE "C" NOT NULL REFERENCES games ON DELETE CASCADE,
    added_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    note text,
    PRIMARY KEY (playlist_id, game_id)
);
CREATE INDEX playlist_game_reverse_lookup ON playlist_game (game_id);

-- Serialize participant changes with readiness changes
CREATE FUNCTION lock_participant_game() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE
    previous_id text;
    next_id text;
BEGIN
    IF TG_OP <> 'INSERT' THEN previous_id := OLD.game_id; END IF;
    IF TG_OP <> 'DELETE' THEN next_id := NEW.game_id; END IF;
    PERFORM game_id FROM games
        WHERE game_id IN (previous_id, next_id) ORDER BY game_id FOR UPDATE;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER game_player_lock BEFORE INSERT OR UPDATE OR DELETE ON game_player
FOR EACH ROW EXECUTE FUNCTION lock_participant_game();

-- Check the final transaction state rather than each insert
CREATE FUNCTION require_ready_participants() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE
    previous_id text;
    next_id text;
    checked_id text;
BEGIN
    IF TG_OP <> 'INSERT' THEN previous_id := OLD.game_id; END IF;
    IF TG_OP <> 'DELETE' THEN next_id := NEW.game_id; END IF;
    FOR checked_id IN SELECT DISTINCT id FROM unnest(ARRAY[previous_id, next_id]) AS ids(id)
        WHERE id IS NOT NULL ORDER BY id
    LOOP
        IF EXISTS (SELECT 1 FROM games WHERE game_id = checked_id AND import_state = 'ready')
           AND (SELECT count(*) FROM game_player WHERE game_id = checked_id) <> 2 THEN
            RAISE EXCEPTION 'Ready game % requires white and black participants', checked_id
                USING ERRCODE = '23514';
        END IF;
    END LOOP;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER games_ready_participants AFTER INSERT OR UPDATE ON games
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION require_ready_participants();
CREATE CONSTRAINT TRIGGER game_player_ready_participants AFTER INSERT OR UPDATE OR DELETE ON game_player
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION require_ready_participants();

COMMIT;
