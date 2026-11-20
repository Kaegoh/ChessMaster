# ChessMaster: what changed, task status and commit split

Written 19 November 2026 by Mark. `USER_MANUAL.md` is the setup guide for a new machine; `HANDOFF.md` is the
guide for a teammate updating an existing local database. This file covers what is new and who commits what.

There are two baselines:

- **GitHub `main`** (commit `6d7eaac`, "Merge pull request #1 from Kaegoh/frontend"): the last thing committed.
- **The handoff zip of 19 November** (`codex/backend-skeleton`, never committed): the backend, the React app,
  PostgreSQL migrations 004 to 012, MongoDB migrations 002 to 004 and the importer changes.

This folder is the handoff zip plus the changes in section 1. Nothing here is committed or pushed.

State of this folder: 729 backend tests and 161 frontend tests pass and the frontend build is clean, against
the 1M dataset with PostgreSQL migrations 001 to 015 and MongoDB 001 to 006 applied. A clean install of the
10,000-game set following `USER_MANUAL.md` was also run end to end and matched the manual's expected values.

## 1. Changed since the handoff zip

**If you already set up from the handoff zip**, follow `HANDOFF.md` path B. In short: apply PostgreSQL 013,
014 and 015 and MongoDB 005 and 006, run `build_move_quality.py`, run `backfill_endgames.py` (about 4 minutes
on 1M), and restart the backend. If you applied 013 before today, drop `v_player_board` and apply 013 again:
its title rule changed (the title at the player's latest game, not the alphabetically greatest).

### New features

| Area | What | Database |
|---|---|---|
| Engine evaluation views | Evaluation bar beside the board and a graph of the whole game, for the games Lichess analysed | MongoDB read |
| **Game analysis** | Per game: each player's accuracy, average centipawn loss, inaccuracies, mistakes and blunders, the three critical moments, and time spent per move. Per player: an Analysis tab with accuracy over their analysed games, move quality, by colour, by phase | MongoDB aggregation, computed on request (`backend/app/analysis.py`) |
| **Move cost in the explorer** | A "Cost" column: the win chance each candidate move loses on average in engine-analysed games | MongoDB aggregation ending in `$merge` into the new `move_quality` collection (migration 005) |
| **Endgame types** | Each game is labelled with the endgame it finished in ("Rook endgame", `KRPP v KRP`); a browse page at `/games/endgames` lists families, types and their games | New `endgame` field on `game_moves`, `schema_version` 2, new indexes (migration 006), backfill of existing documents |
| PGN export | PGN panel in the game viewer with Copy and Download. `GET /api/games/{id}/pgn` | MongoDB read |
| Players | Leaderboard (sorts, time class, period and minimum-games filters, pages of 25) and a redesigned player page with chart, summary and tabs. Rating gains are green and losses red on these pages only | PostgreSQL view `v_player_board` (013) |
| Games tab | `/games`: filters always visible, quick find, table or board view, Previous / Next pages, save to playlist from each row. Home keeps 8 cards and links here | PostgreSQL |
| Playlists | Redesigned list and playlist pages, descriptions, create dialog, notes edited in the row, one shared save popover | PostgreSQL (015) |
| Other | Explorer board no longer jumps while stepping; header is in the same place on every page; "All time" wording | |

### New endpoints

- `GET /api/games/{id}/analysis`, `GET /api/games/{id}/pgn`
- `GET /api/players/{username}/analysis`, `/games`, `/breakdown?by=opening|opponent|timeControl|day`
- `GET /api/leaderboard`
- `GET /api/endgames`, `GET /api/endgames/games`
- `GET /api/playlists/containing?gameIds=`; `PATCH /api/playlists/{id}` also accepts `description`
- `GET /api/explorer` moves gain `quality`; game summaries and detail gain `endgame`; detail gains `evaluations`

`frontend/docs/design.md` section 6 was checked against the backend and is now an exact description of it.
Every difference from the contract on `main` is listed in `frontend/docs/api-contract-changes.md` (57 rows) for
the group to sign off.

### New migrations

| File | What |
|---|---|
| PostgreSQL `013_player_board.sql` | Materialized view `v_player_board` for the leaderboard (about 292,000 rows, 149 MB, 25 s to build) |
| PostgreSQL `014_explorer_pending.sql` | Table `explorer_pending`: explorer count changes waiting to be applied to MongoDB |
| PostgreSQL `015_playlist_details.sql` | `playlist.description`, `playlist.updated_at` and the triggers that keep it current |
| MongoDB `005_move_quality.js` | Collection `move_quality` with a strict validator. Filled by `database/importer/build_move_quality.py` (about 35 s on 1M, 2,875 rows) |
| MongoDB `006_endgame_types.js` | Changes the `game_moves` validator to accept version 1 documents as before and version 2 documents with an `endgame` field, and adds two partial indexes. Instant; rewrites nothing. Existing documents are upgraded by `database/importer/backfill_endgames.py`; the importers and uploads write version 2 directly |

### New documents, data and tools

| Path | What |
|---|---|
| `USER_MANUAL.md` | Setup and tour for someone who has never seen the project |
| `data/lichess-2025-01-demo-10k.pgn.zst`, `…-100k.pgn.zst` | Small datasets that import in 20 seconds and 3 minutes. Built by `scripts/make_demo_set.py`, which picks whole players so the leaderboard and player pages are full. Neither is in Git: all datasets are on the group Google Drive, and the submission zip includes the two small ones |
| `database/constraints.md` | Every constraint in both databases and why it exists (task 10) |
| `database/diagrams/` | ER diagram brought up to PostgreSQL 015 and MongoDB 006 (task 9) |
| `database/benchmarks/explorer_bench.py`, `results/explorer.json`, `results/explorer-summary.md` | Explorer speed on 1M: 147 cases (task 14) |
| `queries/mongo_game_analysis.js`, `mongo_move_quality.js`, `mongo_endgames.js` | The MongoDB pipelines as standalone mongosh scripts, for the presentation |
| `database/README.md` | Now covers PostgreSQL 002 and 003, the stats views and MongoDB 005 and 006 (tasks 8 and 12) |

### Backend fixes (from a code review and the contract audit)

| Fix | Files |
|---|---|
| Request bodies over 4 MB are refused with 413 | `backend/app/main.py` |
| Explorer counts survive a crash between PostgreSQL and MongoDB: the change is recorded in `explorer_pending` in the same transaction, then applied to MongoDB once and removed | `backend/app/explorer.py`, `uploads.py`, `routers/games.py`, `database/importer/build_explorer.py` |
| One 5-second budget for a whole search request, not per query | `backend/app/search.py` |
| `dateTo=9999-12-31` and a Black turn above 511 no longer cause a 500 | `backend/app/search.py` |
| Login with a malformed username, and deleting a malformed game id from a playlist, return the normal errors | `routers/auth.py`, `routers/playlists.py` |
| A player's title is the one at their latest game | `routers/players.py`, `013_player_board.sql` |

### Existing frontend files that were rewritten, not just extended

`PlaylistPage.tsx`, `PlaylistsPage.tsx`, `PlayerPage.tsx`, `PlayersPage.tsx` (redesigned), `GameViewer.tsx`
(save menu replaced by the shared popover; engine views, analysis and PGN added) and `GamesGrid.tsx` ("Show
more" replaced by a link to the Games tab). No file from the handoff zip was deleted.

### Known and not fixed

- The explorer's slowest case is 1.6 s (1. e4 e5 2. Qf3 with the analysed filter): the query that picks the 8
  top-rated games has no time limit. See `database/benchmarks/results/explorer-summary.md`.
- The explorer never returns an opening name (`opening` is always null).
- A PostgreSQL connection is held while MongoDB is called in some requests.
- No rate limiting on login; the paging cursor is not signed; the upload id budget is 65,536.
- `move_quality` is rebuilt by rerunning its builder; uploads and deletes do not update it.
- A date cannot be cleared when editing an upload from the site (the API allows it).
- Clicking an opening on a player page searches opening names that contain the text, so counts can differ
  slightly from the row.
- Table rows and cards cannot be reached with the keyboard.
- A link to page 7 of the Games tab opens on page 1 (cursor paging).
- The importer has not been run on Windows.

## 2. Task list status

Checked against this folder on 19 November.

| # | Task | Status | Where, or what is missing |
|---|---|---|---|
| 1 | Review the API contract | Done, needs sign-off | `frontend/docs/design.md` section 6 matches the backend. `frontend/docs/api-contract-changes.md` lists 57 differences; 10 need a group decision |
| 2 | React app | Done | `frontend/` |
| 3 | PostgreSQL search queries | Done | `backend/app/search.py`; YW's standalone queries in `queries/sql_queries/` |
| 4 | Player queries | Done | `backend/app/routers/players.py`, migrations 011 and 013; `queries/levl_player_queries.sql` |
| 5 | MongoDB game details | Done | Moves, analysis, move count, last move, final position (`backend/app/games.py`) and PGN export (`GET /api/games/{id}/pgn`) |
| 6 | Position explorer | Done | `backend/app/explorer.py`, MongoDB migrations 003 to 005 |
| 7 | Move filters | Done, design changed | They run in PostgreSQL on tables derived from the MongoDB moves (migrations 006 to 009), not in MongoDB. See `HANDOFF.md` section 9 |
| 8 | Stats views | Done | Both views leave out unfinished games and are in the setup instructions (`database/README.md`, "Stats views"). The site itself does not read them |
| 9 | ER diagram | Done | `database/diagrams/`, up to PostgreSQL 015 and MongoDB 006 |
| 10 | Constraints write-up | Done | `database/constraints.md` |
| 11 | Scalability evidence | Done | `database/benchmarks/levl_1m/README.md`, `index-benchmark-log.md`, `database/benchmarks/results/` |
| 12 | `database/README.md` for 002, 003 and views | Done | |
| 13 | Everyone loads the data | Mark done | 1M loaded and verified by fingerprint on Mark's machine. Others to confirm |
| 14 | Explorer speed on 1M | Done | `database/benchmarks/explorer_bench.py` and `results/explorer-summary.md` |
| 15 | Search and move filter speed on 1M | Done | `database/benchmarks/levl_1m/`, `results/move-filters-summary.md`, `position-filter-summary.md`, `rating-search-summary.md` |
| 16 | Backend skeleton and accounts | Done | `backend/app/routers/auth.py`, `security.py`, migration 004 |
| 17 | Queries as API endpoints | Done | `backend/app/routers/` |
| 18 | Playlists | Done | `routers/playlists.py`, migrations 010 and 015 |
| 19 | PGN upload | Done | `backend/app/uploads.py`, `routers/uploads.py` |
| 20 | Game deletion across both databases | Done | `uploads.delete_game`, migration 014 |
| 21 | Frontend on the real API | Done | `frontend/src/api/client.ts` |

Still open for the group: sign off the contract changes (1), everyone loading the data (13), the design change
in 7, pushing to GitHub, and the report, slides and video.

## 3. Commit split

The split below is **by task area**, one owner per file, so that nobody commits the same file twice. It is not
a record of who wrote each line: the backend came from the handoff zip in one piece, and the files marked ★
were added or changed after it (section 1). Each owner should read their files before committing them.
The split was rebalanced on 20 November so each member commits and presents a comparable share: the move and
position search tables moved to YW (they run in the same query as search), and the ER diagram, the explorer
speed benchmark and the index variant benchmarks moved to Levl (documentation and evidence).

Commit in this order on one branch. The app only runs once all five commits are in.

### 1. Zhi Nuo: backend foundation, accounts, playlists, uploads, importer, setup (tasks 10, 12, 13, 16, 18, 19, 20)

```
USER_MANUAL.md ★   README.md ★   HANDOFF.md ★   CHANGES.md ★   project-goal.md   .gitignore ★
scripts/split_month.py   scripts/make_demo_set.py ★   scripts/sample_month.py
handoff/check_postgres.sql ★   handoff/check_mongo.js ★
backend/README.md ★   backend/requirements.txt   backend/.env.example ★
backend/scripts/create_superuser.py
backend/app/__init__.py  config.py  db.py  deps.py  errors.py ★  main.py ★  security.py  timing.py  chess_rules.py
backend/app/uploads.py ★
backend/app/routers/__init__.py  health.py  auth.py ★  playlists.py ★  uploads.py ★
backend/tests/conftest.py  test_auth_db.py ★  test_offline.py ★  test_uploads_db.py
database/README.md ★   database/constraints.md ★
database/setup/build_setup.py ★  postgres_setup.sql ★  mongo_setup.js ★
database/postgres/migrations/004_sessions.sql  010_playlist_rules.sql  015_playlist_details.sql ★
database/importer/README.md ★  requirements.txt  bulk_import.py ★  import_lichess.py ★  test_import_lichess.py ★
database/importer/backfill_search_tables.py
database/benchmarks/bulk_load_metadata.py  deferred_index_load_bench.py  params.json  pre_load.sql  post_load.sql
database/benchmarks/results/load-10m.json  deferred-index-load-deferred.json  deferred-index-load-maintained.json
database/benchmarks/results/deferred-index-load-summary.md
```

### 2. YW: game search, move and position filters, stats views (tasks 3, 7, 8)

```
backend/app/search.py ★  moves.py
backend/app/routers/games.py ★
backend/tests/test_games_db.py ★  test_games_offline.py  test_moves.py
database/postgres/migrations/005_rating_index.sql  012_game_rating_sums.sql
database/postgres/migrations/006_move_tokens.sql  007_game_positions.sql  008_game_length_index.sql  009_game_endings.sql
database/postgres/views/v_player_stats.sql        (time class rule changed to the Lichess rule)
database/importer/move_tokens.py
database/benchmarks/move_filter_bench.py  move_filter_checks.py  move_tokens_bench.py  move_tokens_depth_bench.py
database/benchmarks/position_filter_bench.py  position_filter_c_bench.py  uci_candidate_check.py
database/benchmarks/length_filter_bench.py  ended_by_bench.py
database/benchmarks/results/move-filters.json  move-filters-summary.md  move-filter-checks.json
database/benchmarks/results/move-tokens.json  move-tokens-depth.json  uci-candidate-check.json
database/benchmarks/results/position-filter.json  position-filter-api.json  position-filter-c.json  position-filter-summary.md
database/benchmarks/results/length-filter.json  length-sorts.json  ended-by.json
```

### 3. Wei Yang: game details, explorer, MongoDB analytics (tasks 5, 6, MongoDB advanced functions)

```
backend/app/games.py ★  explorer.py ★  analysis.py ★  endgames.py ★
backend/app/routers/explorer.py ★  endgames.py ★
backend/tests/test_explorer_db.py ★  test_analysis_db.py ★  test_move_quality_db.py ★  test_endgames.py ★  test_endgames_db.py ★
database/postgres/migrations/014_explorer_pending.sql ★
database/mongodb/migrations/002_position_ply_index.js  003_explorer_buckets.js  004_explorer_keyed_cells.js
database/mongodb/migrations/005_move_quality.js ★  006_endgame_types.js ★
database/importer/build_explorer.py ★  explorer_cells.py
database/importer/build_move_quality.py ★  endgames.py ★  backfill_endgames.py ★
queries/mongo_game_analysis.js ★  mongo_move_quality.js ★  mongo_endgames.js ★
```

### 4. Levl: players and leaderboard, speed evidence, ER diagram (tasks 4, 9, 11, 14, 15)

```
backend/app/routers/players.py ★
database/postgres/migrations/011_player_totals.sql  013_player_board.sql ★
queries/levl_player_queries.sql                   (time class rule changed to the Lichess rule)
database/diagrams/ChessMaster-updated-ERD.drawio ★  ChessMaster-ERD-preview.png ★
database/diagrams/build_diagrams.py ★  ChessMaster-final-diagrams.drawio ★
database/diagrams/ChessMaster-final-ERD.svg ★  .png ★  ChessMaster-final-ERD-compact.svg ★  .png ★
database/diagrams/ChessMaster-architecture.svg ★  .png ★
database/benchmarks/rating_search_bench.py  rating_index_write_cost.py  text_filter_bench.py
database/benchmarks/run_benchmark.py  write_cost.sql  variants/
database/benchmarks/explorer_bench.py ★  explorer_compare_bench.py ★
database/benchmarks/results/rating-search-read.json  rating-search-summary.md  rating-index-write-cost.json  text-filter.json
database/benchmarks/results/explorer.json ★  explorer-summary.md ★  explorer-compare.json ★  explorer-compare-summary.md ★
database/benchmarks/results/explorer-local.json ★  explorer-local-summary.md ★
```

### 5. Mark: frontend and API contract (tasks 1, 2, 21)

```
frontend/                                  (everything, including docs/design.md and docs/api-contract-changes.md;
                                            node_modules, dist and *.tsbuildinfo are ignored)
```

### Do not commit

`backend/.env`, `backend/.venv/`, `frontend/node_modules/`, `frontend/dist/`, `frontend/tsconfig.tsbuildinfo`,
`__pycache__/`, and everything in `data/`: all datasets are on the group Google Drive (the submission zip includes
the 10k and 100k sets).
The `.gitignore` in this folder excludes all of them.
