BEGIN;
SET LOCAL search_path = public, pg_catalog;

LOCK TABLE games IN ACCESS EXCLUSIVE MODE;

-- Finish or recover existing imports before changing their schema.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM games
        WHERE import_state <> 'ready'
    ) THEN
        RAISE EXCEPTION
            'Recover pending/failed imports before applying this migration';
    END IF;
END;
$$;

CREATE TABLE time_control (
    time_control_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    notation text NOT NULL UNIQUE
        CHECK (btrim(notation) <> ''),

    base_seconds integer CHECK (base_seconds >= 0),
    increment_seconds integer CHECK (increment_seconds >= 0),

    -- Parse simple base+increment notation consistently.
    -- Other PGN time-control formats retain their notation,
    -- with numeric fields left unknown.
    CHECK (
        CASE
            WHEN notation ~ '^[0-9]+\+[0-9]+$' THEN
                base_seconds IS NOT NULL
                AND increment_seconds IS NOT NULL
                AND base_seconds::numeric =
                    split_part(notation, '+', 1)::numeric
                AND increment_seconds::numeric =
                    split_part(notation, '+', 2)::numeric
            ELSE
                base_seconds IS NULL
                AND increment_seconds IS NULL
        END
    )
);

-- Preserve existing time-control values.
-- Conflicting or inconsistent values cause the transaction to fail.
INSERT INTO time_control (
    notation,
    base_seconds,
    increment_seconds
)
SELECT DISTINCT
    time_control,
    base_seconds,
    increment_seconds
FROM games
WHERE time_control IS NOT NULL;

ALTER TABLE games
    ADD COLUMN time_control_id bigint
        REFERENCES time_control(time_control_id)
        ON DELETE RESTRICT;

UPDATE games AS g
SET time_control_id = tc.time_control_id
FROM time_control AS tc
WHERE g.time_control = tc.notation;

-- Finish deferred participant checks before further schema changes.
SET CONSTRAINTS ALL IMMEDIATE;

CREATE INDEX games_time_control_lookup
    ON games(time_control_id);

ALTER TABLE games
    DROP COLUMN source_date,
    DROP COLUMN source_time,
    DROP COLUMN event,
    DROP COLUMN time_control,
    DROP COLUMN base_seconds,
    DROP COLUMN increment_seconds;

COMMIT;
