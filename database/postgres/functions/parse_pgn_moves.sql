-- Parse mainline SAN moves from one imported standard-chess PGN.
-- Accepts full PGN or just movetext.
-- Does not read tables, modify data or validate chess legality.

CREATE OR REPLACE FUNCTION public.parse_pgn_moves(pgn text)
RETURNS text[]
LANGUAGE plpgsql
IMMUTABLE
AS $function$
DECLARE
    ch text;
    token text;
    cleaned text := '';
    moves text[] := ARRAY[]::text[];

    variation_depth integer := 0;
    in_comment boolean := false;
    in_line_comment boolean := false;
    in_header boolean := false;
    in_quote boolean := false;
    escaped boolean := false;

    line_start boolean := true;
    was_line_start boolean;
    finished boolean := false;
BEGIN
    IF pgn IS NULL OR pgn !~ '[^[:space:]]' THEN
        RAISE EXCEPTION 'PGN must be nonblank text'
            USING ERRCODE = '22023';
    END IF;

    IF octet_length(pgn) > 1048576 THEN
        RAISE EXCEPTION 'PGN exceeds 1 MiB limit'
            USING ERRCODE = '22023';
    END IF;

    -- Remove headers, comments and variations while preserving order.
    FOR ch IN
        SELECT letter
        FROM regexp_split_to_table(pgn, '')
             WITH ORDINALITY AS characters(letter, pos)
        ORDER BY pos
    LOOP
        was_line_start := line_start;
        line_start := ch IN (chr(10), chr(13));

        IF in_line_comment THEN
            IF line_start THEN
                in_line_comment := false;
            END IF;
            CONTINUE;

        ELSIF in_comment THEN
            IF ch = '}' THEN
                in_comment := false;
            END IF;
            CONTINUE;

        ELSIF in_header THEN
            IF escaped THEN
                escaped := false;
            ELSIF in_quote AND ch = chr(92) THEN
                escaped := true;
            ELSIF ch = '"' THEN
                in_quote := NOT in_quote;
            ELSIF ch = ']' AND NOT in_quote THEN
                in_header := false;
            END IF;
            CONTINUE;
        END IF;

        IF ch = ';' OR (ch = '%' AND was_line_start) THEN
            in_line_comment := true;
            cleaned := cleaned || ' ';

        ELSIF ch = '{' THEN
            in_comment := true;
            cleaned := cleaned || ' ';

        ELSIF ch = '[' THEN
            in_header := true;
            cleaned := cleaned || ' ';

        ELSIF ch = '(' THEN
            variation_depth := variation_depth + 1;
            cleaned := cleaned || ' ';

        ELSIF ch = ')' THEN
            IF variation_depth = 0 THEN
                RAISE EXCEPTION 'Unmatched closing variation'
                    USING ERRCODE = '22023';
            END IF;

            variation_depth := variation_depth - 1;
            cleaned := cleaned || ' ';

        ELSIF ch IN ('}', ']') THEN
            RAISE EXCEPTION 'Unmatched PGN delimiter: %', ch
                USING ERRCODE = '22023';

        ELSIF variation_depth = 0 THEN
            IF ch = '$' THEN
                cleaned := cleaned || ' $';
            ELSIF ch = '*' THEN
                cleaned := cleaned || ' * ';
            ELSE
                cleaned := cleaned || ch;
            END IF;
        END IF;
    END LOOP;

    IF in_comment OR in_header OR variation_depth <> 0 THEN
        RAISE EXCEPTION 'Unclosed comment, header or variation'
            USING ERRCODE = '22023';
    END IF;

    FOR token IN
        SELECT piece
        FROM regexp_split_to_table(cleaned, '[[:space:]]+')
             WITH ORDINALITY AS pieces(piece, pos)
        ORDER BY pos
    LOOP
        -- Handle "1. e4", "1.e4" and "1...e5".
        token := regexp_replace(token, '^[0-9]+[.]+', '');

        -- Ignore move-number remnants and numeric annotations.
        IF token = ''
           OR token = '...'
           OR token ~ '^\$[0-9]+$' THEN
            CONTINUE;
        END IF;

        -- Remove annotation suffixes, preserving check/mate symbols.
        token := regexp_replace(token, '[!?]+$', '');

        IF token = '' THEN
            CONTINUE;
        END IF;

        IF finished THEN
            RAISE EXCEPTION 'Expected one game; found tokens after result'
                USING ERRCODE = '22023';
        END IF;

        IF token IN ('1-0', '0-1', '1/2-1/2', '*') THEN
            finished := true;
            CONTINUE;
        END IF;

        -- Recognise standard SAN-shaped tokens.
        -- This does not prove that a move is legal on the board.
        IF token !~ '^(O-O(-O)?|[KQRBN]([a-h][1-8]|[a-h]|[1-8])?x?[a-h][1-8]|[a-h](x[a-h])?[1-8](=[QRBN])?)[+#]?$' THEN
            RAISE EXCEPTION 'Unsupported or invalid SAN token: %', token
                USING ERRCODE = '22023';
        END IF;

        IF cardinality(moves) >= 10000 THEN
            RAISE EXCEPTION 'PGN exceeds 10000 move limit'
                USING ERRCODE = '22023';
        END IF;

        moves := array_append(moves, token);
    END LOOP;

    RETURN moves;
END;
$function$;