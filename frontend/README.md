# ChessMaster frontend

Status: the React app is built and runs against the real backend (`../backend`). It follows `docs/design.md` and the mockup's look unchanged. It has no mock mode: every screen calls the API, so the backend and both databases must be running.

## Run it

Needs Node 18 or later (tested on Node v26.11.1) and the backend running on `http://127.0.0.1:8000` (see `../backend/README.md`).

```
cd frontend
npm ci
npm run dev        # http://localhost:5173
```

The dev server proxies `/api` to the backend, so the session cookie stays same-origin and the backend needs no CORS. To use another backend address, copy `.env.example` to `.env` and set `VITE_API_URL`.

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with hot reload on port 5173 |
| `npm run build` | Type check, then a production build in `dist/` |
| `npm run preview` | Serves `dist/` on port 4173, with the same `/api` proxy |
| `npm test` | Unit tests (line parsing, position keys, opening lookup, PGN splitting and batching, engine score formatting, move judgement text and the move-time chart's geometry, the Players pages' chart series, analysis trend and URL state, dither bands, the Games page's filters, URL state, page cursors and quick-find, the playlist summary figures and popover placement) |
| `npm run typecheck` | TypeScript only |

## Code layout

| Path | What it is |
|---|---|
| `src/api/` | Contract types, the fetch client (every error becomes an `ApiError` with the server's code and message) and the in-memory API log |
| `src/chess/` | Line parsing and position keys (chess.js), the bundled opening table, PGN splitting for uploads |
| `src/components/` | Board, game cards, game viewer, sign-in dialog, API log drawer, shared bits; the dithered chart helpers (`dither.ts`, `Charts.tsx`), icons, `PlayerName` and the debounce hooks shared by several pages |
| `src/features/` | One folder per page: home (search, explorer, games grid), games, players, playlists, upload |
| `src/features/games/` | The Games page (`GamesPage.tsx`) with its filter rail, quick-find box, table and board views, pager and "few results" card. Pure logic tested beside it: `filters.ts` (filters to and from the URL, chips, links into the page), `paging.ts` (the cursor trail behind Previous / Next), `classify.ts` (move line, ECO code or name) |
| `src/features/endgames/` | The Endgames browse page (`EndgamesPage.tsx`): family overview, family rail and the games of a family or exact type. Pure logic tested beside it: `endgames.ts` (URL state, links, short labels, shares and bar widths) |
| `src/features/playlists/` | Playlists list and detail, the new-playlist dialog, the empty and signed-out states, and the save popover with its bookmark button (used by the Games page and the game viewer). Pure logic: `summary.ts` (summary figures, search, filters, sorts, dates), `place.ts` (where the popover goes) |
| `src/features/players/` | Leaderboard and player profile: pages, podium, tables, performance chart, summary and tabs, with their pure logic (`series.ts`, `urlState.ts`, `sorting.ts`, `format.ts`) tested beside them |
| `src/context.tsx` | Signed-in user, sign-in dialog, open game, toasts (with an optional Undo action), and navigation to an explorer line or a search |
| `public/` | Piece images and the opening name table, both taken from the mockup's embedded data |

Behaviour notes:

- The explorer line lives in the URL (`/?line=e4+e5`), so links and the back button work.
- Games (added 19 November 2026): `/games` lists every game behind a filter rail, as a table or as board cards. Filters, sort, view and page are in the query string under the API's own filter names (`/games?player=Ediz_Gurel&opponent=chess-art-us&sort=rating&view=boards`), so every search in the app is a link to this page: `runSearch` in `context.tsx` and `gamesPath` in `features/games/filters.ts` build it, and old `/?s=...` links redirect to it. The explorer links with `pos=<line>`, which the page sends to the API as the position filter `fen`, so it lists the games the explorer counted (any move order).
- Games paging is Previous / Next: 25 rows a page in the table, 20 boards a page in the Boards view (the grid is 4, 2 or 1 columns wide, so the last row is always full). The API pages by cursor, so there is no jump to a page. The cursors of the pages visited are kept in the browser's history entry: reload, back and forward keep the page; a pasted link with `page=` starts at page 1. The page count comes from the exact `total` the API returns with page 1. Changing a filter, the sort or the view returns to page 1.
- The totals beside the time class, result and analysis filters come from `GET /api/explorer` (exact) and show only while no filter is set; there is no endpoint for totals that follow the other filters, nor for a rating histogram. The date range in the page head is the leaderboard's period (the Lichess games).
- Endgames (added 19 November 2026): `/games/endgames`, linked from the Games page and from the endgame label on every game card, table row (from 1360px) and the viewer. The overview lists the 15 endgame families with their share and most common exact types (`GET /api/endgames`); `?family=Rook+endgame&type=KRPP+v+KRP` lists the games of a family or exact type in the Games page's own table, boards and Previous / Next pager (`GET /api/endgames/games`, 25 rows or 20 boards). Selection, view and page are in the URL. The labels and lists come from MongoDB and cannot be combined with the Games filters. Code in `src/features/endgames/` (`EndgamesPage.tsx`; pure logic and tests in `endgames.ts`) and `src/components/EndgameChip.tsx`.
- Home keeps eight "Games to study" for the explorer's line; "See all N games" under the grid, "See all N games on this line" in the explorer, and every search from the home search box open the Games page.
- Playlists (redesigned 19 November 2026): the list shows each playlist as a row with its latest games, results, main openings, notes and last change; a playlist page has a summary computed in the browser and a table whose notes are edited in the row (saved about half a second after typing stops). Small boards open their game in the viewer. Removing a game offers Undo. A game is saved from the bookmark on a Games row or card, or from "Save to playlist" in the viewer; both open the same popover (`features/playlists/SavePopover.tsx`). For a signed-in user the Games page asks `GET /api/playlists/containing` once per page to fill the bookmarks of games already saved.
- Uploads are split into games in the browser, checked with `dryRun`, then added in batches of at most 100 games and about 1.9 MB, within the backend's per-request limits. The server is the only judge of legality and duplicates.
- Uploaded players have no player page, so their names in the game viewer run an exact-name search (`exact=true`) of uploaded games. The player page's game searches use `exact=true` too, so they count the same games as the page.
- The game viewer shows Edit and Delete to the uploader of a game, and to a superuser (edit any upload, delete any game). The backend enforces the same rule.
- The game viewer's PGN button (beside Close) opens a popover with the game's PGN, fetched on first open from `GET /api/games/{id}/pgn`, with Copy and Download (`<game id>.pgn`). It is the PGN as imported, or as submitted for an upload, so later edits to an upload do not show in it (`src/components/PgnButton.tsx`, `src/api/pgn.ts`).
- For analysed games the game viewer shows the stored engine scores: a bar beside the board, a score on each move and a graph of the whole game that jumps to a move when clicked (`src/components/EvalViews.tsx`, `src/chess/evals.ts`). Other games are unchanged.
- Move analysis in the game viewer (added 19 November 2026): `?!`, `?` and `??` on judged moves, dots for mistakes and blunders on the evaluation graph, a dithered "Time per move" chart that turns with the board, a White against Black table (accuracy, average centipawn loss, error counts, time per move, longest think, moves short of time) and a "Critical moments" list of the three biggest win-chance swings that jumps to each. All figures come from `GET /api/games/{id}/analysis`, computed in MongoDB; the browser only draws them (`src/components/AnalysisViews.tsx`, `src/chess/judgements.ts`). Asked for only when the game has analysis or a time control.
- Player page Analysis tab (added 19 November 2026, `?tab=analysis`): accuracy, average centipawn loss and blunders per game over the player's engine-analysed games, an accuracy trend chart, move quality, colour, game phase and time class bars, and a table of the analysed games, from `GET /api/players/{username}/analysis` (`src/features/players/AnalysisTab.tsx`, `analysis.ts`).
- Players (redesigned 19 November 2026): the leaderboard at `/players` sorts, filters and pages on the server (`GET /api/leaderboard`) and keeps its state in the URL; a player's page shows a performance chart (rating, score or net wins), a summary panel and tabs for games, openings, opponents, time controls and days. Charts use a dithered fill. "Last 14 days" and "Last 7 days" count back from the newest game in the data. These pages, Games and Playlists use a 1400px wrapper; the nav and the rest of the site stay at 1200px.
- The API log shows each call's browser time and the PostgreSQL and MongoDB time from the backend's `Server-Timing` header.


## Design documents

| Path | What it is |
|---|---|
| `docs/design.md` | The frontend design: every page, the fields each one needs, and the API contract (section 6) the backend needs to provide. |
| `docs/mockup/chessmaster-mockup.html` | A working single-file mockup. Open it in a browser. It runs on 1,359 real Lichess games embedded in the file, with no server. The "API log" button shows every backend call each action would make. |
| `docs/mockup/mockup-checks.js` | The behaviour checks that were run against the mockup. |
| `tools/sample-data/gen.py` | Builds the mockup's embedded sample data from a PGN file (needs `python-chess`, the Lichess `chess-openings` TSV files and piece SVGs). |

## For the backend, SQL and NoSQL owners

These were the design-time requests. The backend now implements section 6; `../backend/README.md` describes each endpoint as built, by contract section.

- Section 6 of `docs/design.md` lists every API call the frontend will make, with request and response shapes. Please review it and change what does not fit.
- Login is username and password, using the existing `users` table (`username`, `password_hash`, unique on `lower(username)`). No schema change is needed.
- The explorer matches games by position. Section 6.3 states the position key and the en passant rule the frontend will send; please confirm it matches the importer.

## Credits

- Game data: Lichess Open Database (CC0).
- Opening names: lichess-org/chess-openings (CC0).
- Piece images: Lichess "cburnett" set by Colin M.L. Burnett (GPLv2+).
- Chess rules in the mockup and the app: chess.js (BSD-2-Clause).
