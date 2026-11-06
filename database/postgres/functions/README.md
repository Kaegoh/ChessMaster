# Parse PGN into ordered SAN moves

`public.parse_pgn_moves(pgn text)` parses one game's PGN text and returns its mainline moves as an ordered PostgreSQL `text[]`.

The input is the `original_pgn` string from an existing MongoDB `game_moves` document. No moves are copied into PostgreSQL tables.

## Files

- `database/postgres/functions/parse_pgn_moves.sql`: parser function.
- `database/postgres/tests/test_parse_pgn_moves.sql`: automated parser tests.
- `database/postgres/tests/test_parse_pgn_moves_real_game.sql`: real-game comparison check.

Run Terminal commands from the repository root.

## Install

Apply the existing project database migrations before installing this function.

On macOS with Homebrew:

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/functions/parse_pgn_moves.sql
```

Expected output:

```text
CREATE FUNCTION
```

Other installations can use their `psql` executable with the same arguments.

## Example

Run inside PostgreSQL:

```sql
SELECT public.parse_pgn_moves(
    $pgn$
    [Event "Example"]
    [Result "1-0"]

    1. d4 { [%clk 0:03:00] } 1... d5
    2. Nc3 { [%clk 0:02:52] } 2... Bf5 1-0
    $pgn$
) AS moves;
```

Expected PostgreSQL array:

```text
{d4,d5,Nc3,Bf5}
```

To return a JSON array:

```sql
SELECT to_jsonb(
    public.parse_pgn_moves('1. d4 d5 2. Nc3 Bf5 1-0')
) AS moves;
```

Expected JSON:

```json
["d4", "d5", "Nc3", "Bf5"]
```

## Supported behaviour

The function accepts full PGN or movetext for one standard-chess game.

It:

- Preserves mainline move order and repeated moves.
- Excludes headers, move numbers and result markers.
- Excludes brace comments, including clock annotations.
- Excludes semicolon comments and percent escape lines.
- Skips alternative variations, including nested variations.
- Removes supported numeric and symbolic annotations.
- Retains standard SAN tokens, including captures, disambiguation, castling, promotions, check and checkmate.
- Rejects null or blank input, unsupported tokens and unbalanced delimiters.
- Limits input to 1 MiB and output to 10,000 individual moves.

This is a bounded parser for trusted, imported standard-chess PGN. It recognises SAN-shaped tokens but does not replay a board, verify move legality or regenerate canonical SAN. Existing importer validation remains responsible for legality.

It does not validate header values or verify that a result header matches the movetext result.

## Automated tests

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/tests/test_parse_pgn_moves.sql
```

Expected:

```text
NOTICE: All PGN parser tests passed
DO
```

The tests cover headers, clocks, comments, nested variations, annotations, compact numbering, special SAN, repeated moves and malformed input.

## Real-game check

Import the group sample before running this check.

Export the sample game's original PGN and reference SAN records:

```bash
mongosh "mongodb://localhost:27017/chessmaster" --quiet --eval 'const game = db.game_moves.findOne({_id: "HlSQlhFo"}, {_id: 1, content_hash: 1, original_pgn: 1, "moves.san": 1}); if (!game) throw new Error("Game not found"); print(JSON.stringify(game));' > /tmp/chessmaster-pgn-game.json
```

Run:

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -P pager=off -v ON_ERROR_STOP=1 -f database/postgres/tests/test_parse_pgn_moves_real_game.sql
```

Confirm exactly one row with:

```text
game_id:             HlSQlhFo
move_count:          37
first_six:           {d4,d5,Nc3,Bf5,e3,Nf6}
matches_stored_moves: t
```

The function parses `original_pgn`. Stored SAN records are used only as the reference for comparison.

This script displays comparison results for manual inspection. It does not automatically fail when the result is zero rows or `matches_stored_moves` is false.

The export is a temporary test fixture. No imported database records are changed.

## Preview the output

After performing the export above, open PostgreSQL from Terminal:

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -P pager=off
```

At `chessmaster=>`, load the exported document:

```text
\set game_document `cat /tmp/chessmaster-pgn-game.json`
```

Then display the parser output as JSON:

```sql
SELECT jsonb_pretty(
    jsonb_build_object(
        'game_id', :'game_document'::jsonb ->> '_id',
        'moves', public.parse_pgn_moves(
            :'game_document'::jsonb ->> 'original_pgn'
        )
    )
) AS game_output;
```

This displays the sample game's complete array of 37 moves.

The temporary file is only for testing and previewing output. Application requests should pass PGN text directly as a bound parameter.

## Application data flow

1. The frontend requests a selected game's details.
2. The backend checks that the PostgreSQL game exists and is `ready`.
3. The backend fetches the MongoDB document using the exact, case-sensitive game ID.
4. The backend supplies `document.original_pgn` to `public.parse_pgn_moves`.
5. The backend returns the resulting array as JSON.
6. The frontend displays the ordered moves.

The backend must handle missing documents, database failures and parser errors. Use the database driver's parameter binding rather than building SQL strings from PGN.

The function accepts PGN text, not a game ID. It does not fetch MongoDB data or enforce game readiness itself.

## Current verification and remaining work

The automated parser tests passed. The full output for sample game `HlSQlhFo` matched all 37 stored SAN moves.

This verifies the tested cases and that sample game, rather than every possible PGN format.

Backend/API and frontend integration remain to complete the user-facing game-view feature.