# ChessMaster frontend

Status: design and mockup only. The React app described in `docs/design.md` is not built yet.

## What is here

| Path | What it is |
|---|---|
| `docs/design.md` | The frontend design: every page, the fields each one needs, and the API contract (section 6) the backend needs to provide. |
| `docs/mockup/chessmaster-mockup.html` | A working single-file mockup. Open it in a browser. It runs on 1,359 real Lichess games embedded in the file, with no server. The "API log" button shows every backend call each action would make. |
| `docs/mockup/mockup-checks.js` | The behaviour checks that were run against the mockup. |
| `tools/sample-data/gen.py` | Builds the mockup's embedded sample data from a PGN file (needs `python-chess`, the Lichess `chess-openings` TSV files and piece SVGs). |

## For the backend, SQL and NoSQL owners

- Section 6 of `docs/design.md` lists every API call the frontend will make, with request and response shapes. Please review it and change what does not fit.
- Login is username and password, using the existing `users` table (`username`, `password_hash`, unique on `lower(username)`). No schema change is needed.
- The explorer matches games by position. Section 6.3 states the position key and the en passant rule the frontend will send; please confirm it matches the importer.

## Credits

- Game data: Lichess Open Database (CC0).
- Opening names: lichess-org/chess-openings (CC0).
- Piece images: Lichess "cburnett" set by Colin M.L. Burnett (GPLv2+).
- Chess rules in the mockup: chess.js (BSD-2-Clause).
