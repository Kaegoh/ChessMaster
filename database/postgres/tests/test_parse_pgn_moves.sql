-- Tests parse_pgn_moves using PGN text, not pre-parsed JSON.
-- Does not modify imported data.

DO $tests$
DECLARE
    sample record;
    actual text[];
    bad_pgn text;
    rejected boolean;
BEGIN
    FOR sample IN
        SELECT *
        FROM (
            VALUES
            (
                'headers, clocks and move numbers',
                '[Event "Example"]
                 [Result "1-0"]
                 1. d4 { [%clk 0:03:00] } 1... d5
                 2. Nc3 { [%clk 0:02:52] } 2... Bf5 1-0',
                ARRAY['d4', 'd5', 'Nc3', 'Bf5']::text[]
            ),
            (
                'nested variations',
                '1. e4 (1. d4 d5 (1... Nf6)) e5
                 2. Nf3 Nc6 *',
                ARRAY['e4', 'e5', 'Nf3', 'Nc6']::text[]
            ),
            (
                'brace and line comments',
                '1. e4 { comment containing ( ) and ; } e5
                 ; Ignore everything on this comment line
                 2. Nf3 Nc6 *',
                ARRAY['e4', 'e5', 'Nf3', 'Nc6']::text[]
            ),
            (
                'annotations and compact numbering',
                '1.e4!$1 e5?! $2 2.Nf3 $3 Nc6 *',
                ARRAY['e4', 'e5', 'Nf3', 'Nc6']::text[]
            ),
            (
                'special SAN notation',
                -- Independent notation examples, not a legal game.
                '1. O-O O-O-O 2. exd5 Nbd2
                 3. e8=Q+ Qh7# 1-0',
                ARRAY[
                    'O-O', 'O-O-O', 'exd5',
                    'Nbd2', 'e8=Q+', 'Qh7#'
                ]::text[]
            ),
            (
                'repeated moves',
                '1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 *',
                ARRAY['Nf3', 'Nf6', 'Ng1', 'Ng8', 'Nf3']::text[]
            ),
            (
                'unfinished game with no moves',
                '*',
                ARRAY[]::text[]
            ),
            (
                'percent escape line',
                E'% Ignore this line\n1. e4 e5 *',
                ARRAY['e4', 'e5']::text[]
            )
        ) AS cases(label, pgn, expected)
    LOOP
        actual := public.parse_pgn_moves(sample.pgn);

        IF actual IS DISTINCT FROM sample.expected THEN
            RAISE EXCEPTION
                'FAILED: %. Expected %, received %',
                sample.label, sample.expected, actual;
        END IF;
    END LOOP;

    FOREACH bad_pgn IN ARRAY ARRAY[
        NULL::text,
        '',
        '   ',
        '1. e4 { unfinished comment',
        '1. e4 (1. d4',
        '1. e4 )',
        '[Event "Unclosed header"',
        '1. e4 nonsense',
        '1. e4 e5 1-0 2. Nf3',
        '1. e4 }',
        '1. e4 ]'
    ]
    LOOP
        rejected := false;

        BEGIN
            PERFORM public.parse_pgn_moves(bad_pgn);
        EXCEPTION
            WHEN invalid_parameter_value THEN
                rejected := true;
        END;

        IF NOT rejected THEN
            RAISE EXCEPTION
                'FAILED: malformed PGN was accepted: %', bad_pgn;
        END IF;
    END LOOP;

    RAISE NOTICE 'All PGN parser tests passed';
END;
$tests$;