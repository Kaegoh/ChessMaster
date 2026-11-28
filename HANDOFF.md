# ChessMaster handoff: setup and review

> To install and run ChessMaster on a new machine, follow `USER_MANUAL.md`, which builds the schema from the
> setup files in `database/setup/`. This file is the group's internal handoff from 19 November 2026, kept for
> members updating an existing local database through the migrations. Its contents are now merged on `main`.

This zip is a snapshot of the working tree on branch `codex/backend-skeleton` as of 19 November 2026.
None of it is committed or pushed yet. Review happens before anything goes to GitHub.

It contains the backend (`backend/`), the React frontend (`frontend/`), the database migrations and
importers (`database/`), Levl's queries (`queries/`) and the benchmark scripts and results
(`database/benchmarks/`). Credentials, virtual environments, `node_modules` and datasets are not included.

The detailed references are `README.md` (installing PostgreSQL and MongoDB), `database/README.md`
(every migration), `database/constraints.md` (every constraint and why it exists), `database/importer/README.md`, `backend/README.md` (every endpoint) and
`frontend/README.md`. This file is the short path through them.

## 1. What you need

| Item | Version or size |
|---|---|
| PostgreSQL | 18.6, on localhost:5432, with the `chessmaster_app` role (see `README.md` if it is not set up) |
| MongoDB | 8.0.32, on localhost:27017, no authentication |
| Python | 3.12 (backend and importers share one environment) |
| Node | 18 or later |
| zstd | on PATH, to stream the `.pgn.zst` dataset (`brew install zstd` on Mac) |
| Free disk | about 20 GB (the measured 1M load used about 1 GB in PostgreSQL and 10.7 GB in MongoDB; the search tables and views added since total about 1.8 GB by the sizes in `database/README.md`) |
| Dataset | `lichess-2025-01-1m.pgn.zst`, on the group Google Drive (see below) |

### The dataset: use exactly this file

For a quick look or a marker's machine there are also two small sets (10,000 and 100,000 games, about 20 seconds
and 3 minutes to import). They are on the group Google Drive, not in Git; put them in `data/`. `USER_MANUAL.md`
covers them, and the submission zip includes them. The group works on the 1M set.

All features and benchmarks use one dataset: the **1M demo set**, 1,000,000 games evenly spaced across
January 2025 from the Lichess standard rated archive. Do not import the 1,000 game sample, the 10M file or
the full month instead; the numbers in the report and the expected values below assume this file.

- File: `lichess-2025-01-1m.pgn.zst` (452,223,732 bytes). Download it from the group Google Drive; it is too
  large for the zip.
- SHA-256: `daf3ddb649a10e2c2532fac800bb4d32f9ca6e147637f28c34f8bdbcf3049098`

Check your copy before importing:

```bash
shasum -a 256 lichess-2025-01-1m.pgn.zst                 # Mac
Get-FileHash lichess-2025-01-1m.pgn.zst -Algorithm SHA256  # Windows PowerShell
```

Keep it outside the project folder (for example `~/chessdata/`). Do not unzip it; the importer streams it.

If the Drive copy is unavailable, the file can be rebuilt (slow: a 33 GB download) from
`https://database.lichess.org/standard/lichess_db_standard_rated_2025-01.pgn.zst`:

```bash
python3 scripts/split_month.py lichess_db_standard_rated_2025-01.pgn.zst lichess-2025-01-10m.pgn.zst --target 10000000 --total 100412379
python3 scripts/split_month.py lichess-2025-01-10m.pgn.zst lichess-2025-01-1m.pgn.zst --target 1000000 --total 10000000
```

A rebuilt file will not match the SHA-256 above (the compressed bytes depend on the zstd version), but it holds
the same games. Check it after the import with the `id_fingerprint` in section 3 instead.

## 2. Install the code

Unzip, then from the project root:

```bash
# Mac
"$(brew --prefix python@3.12)/bin/python3.12" -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
(cd frontend && npm ci)
```

```powershell
# Windows PowerShell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
cd frontend; npm ci; cd ..
```

Edit `backend/.env` and replace `CHANGE_ME` in `CHESSMASTER_PG_DSN` with your `chessmaster_app` password.
The file stays on your machine. Leave `CHESSMASTER_TEST_PG_DSN` alone unless you run the database tests (section 8).

On Windows, `backend\.venv\Scripts\` replaces `backend/.venv/bin/` in every command (`python`, `pip`,
`uvicorn`), and `.venv\Scripts\` replaces `.venv/bin/` inside `backend`.

## 3. Find out what state your databases are in

Your local databases may have none, some or all of the migrations, and may hold different data.
Two read-only scripts in `handoff/` report this. They change nothing.

```bash
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -f handoff/check_postgres.sql
mongosh "mongodb://localhost:27017/chessmaster" --quiet --file handoff/check_mongo.js
```

If `psql` is not on PATH, use the full path from `README.md` (Homebrew:
`"$(brew --prefix postgresql@18)/bin/psql"`, Windows: `& "C:\Program Files\PostgreSQL\18\bin\psql.exe"`).

The PostgreSQL script lists migrations 001 to 015 as `applied` or `MISSING`, then shows the games by state,
a fingerprint of the game IDs and whether the search tables are complete. The MongoDB script lists
migrations 001 to 006, the document counts, and how many `game_moves` documents are on schema version 1
and 2 (the endgame backfill, path B step 5).

A fully set up database reports:

| Check | Expected |
|---|---|
| PostgreSQL migrations | 001 to 015 all `applied` |
| Games | one row: `ready`, `lichess`, `1000000` (plus `upload` rows if you uploaded games) |
| `id_fingerprint` | `6ccbf2d83aafcb6c39a9ff370efcc17ee9d2f452eaa0df4a6e7eb75da8919777` |
| Missing search rows | 0 for all four tables |
| MongoDB migrations | 001 to 006 all `applied` |
| `game_moves` / `game_analysis` | 1,000,000 / 95,002 (more if you uploaded games) |
| `game_moves schema` | 0 on version 1, 1,000,000 on version 2 (383,785 with an endgame) |
| `endgame backfill` | `complete` |
| `explorer_buckets` | about 840 precomputed positions, with a build date |
| `move_quality` | 2,875 (position, move) documents, with a build date |

Now pick one path:

| What the scripts show | Path |
|---|---|
| `psql` says database `chessmaster` does not exist, or there are no games in either database (`games` empty or missing, `game_moves` 0 or missing), whatever the migrations show | **A. Fresh setup** |
| The games are the 1M set in both databases (1,000,000 ready Lichess games, the fingerprint above, `game_moves` 1,000,000 and `game_analysis` 95,002), none `pending` or `failed`, but something is `MISSING`, a search row count is above 0, or documents are still on version 1 | **B. Top up** |
| Any other data: a different game count or fingerprint (for example the 1,000 game sample), games in `pending` or `failed`, or a migration fails with "must be owner" | **C. Start clean** |

If only the explorer line says "not built", follow step 4 of path B only.

### Path A. Fresh setup

If the database itself is missing, create it as the PostgreSQL administrator (`README.md`, step 3 of your OS):
`CREATE DATABASE chessmaster OWNER chessmaster_app;`

On a new, empty database the two setup files in `database/setup/` give the same final schema in one step
(`USER_MANUAL.md` section 4). Otherwise apply every migration marked `MISSING` in number order, as `chessmaster_app`
(011 must be owned by this role). The loops below apply all of them; if some were already applied, run the
missing files one at a time with the same commands instead:

```bash
for f in database/postgres/migrations/0*.sql; do
  psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -v ON_ERROR_STOP=1 -f "$f" || break
done
for f in database/mongodb/migrations/0*.js; do
  mongosh "mongodb://localhost:27017/chessmaster" --quiet --file "$f" || break
done
```

The loop asks for the password once per file; set `PGPASSWORD` in that terminal or use `~/.pgpass` to avoid
retyping. On Windows run the fifteen `.sql` files and six `.js` files one at a time in the same order.

Then import (section 4) and build the explorer (section 5).

### Path B. Top up

1. Apply only the migrations marked `MISSING`, in number order, with the same commands as path A but one
   file at a time. Each PostgreSQL migration runs in one transaction and refuses to run over objects that
   already exist, so running one that was already applied fails and changes nothing.
2. If any "missing" count for `game_move_tokens`, `game_positions` or `game_endings` is above 0 (rerun
   `check_postgres.sql` after step 1), fill those tables for the games already loaded (measured at about
   18 minutes for `game_move_tokens` and 6 minutes for `game_positions` on 1M):

   ```bash
   backend/.venv/bin/python database/importer/backfill_search_tables.py --password-prompt
   ```

   It ends with a completeness check and fails while any ready game has no row. It does not cover
   `game_rating_sums`: migrations 011 and 012 fill themselves when applied.
3. If MongoDB 002 was missing, it builds the new position index (about 70 s) and drops the old one.
4. Build the explorer (section 5). Skip section 4; your games are already in. If only MongoDB 005 was
   missing, the second command of section 5 (`build_move_quality.py`, about 40 s) is enough.
5. **Endgame types (MongoDB 006).** If you had the 1M set before 19 November, your `game_moves` documents are
   on schema version 1 and have no `endgame` field. Applying `006_endgame_types.js` changes the validator so
   both versions are valid and builds two indexes (17 s on 1M; it rewrites no document and the site keeps
   working). Then upgrade the documents:

   ```bash
   backend/.venv/bin/python database/importer/backfill_endgames.py
   ```

   It needs no password (MongoDB only), prints a JSON progress line every few seconds and took 4 minutes on
   1M with the site running (8 workers, 10 core Mac). It can be stopped and rerun: it only selects documents
   still on version 1. Until it finishes, games not yet reached simply show no endgame label and the
   Endgames page says how many are left. The last line must say `"version_1": 0, "complete": true`.
   `--check-only` prints the counts; `--audit` recomputes every stored label and compares (23 s, read only).
   The collection's file grows while every document is rewritten (5.2 GB to 9.4 GB on 1M, of which 4.1 GB is
   free space MongoDB reuses); the data itself grows by 45 MB.

Then rerun both check scripts and compare with the table above.

### Path C. Start clean

Your existing local data cannot be topped up reliably. Two options:

- **Replace your local copy** (only if nothing in it matters to you; this deletes it permanently):
  as the PostgreSQL administrator run `DROP DATABASE chessmaster;` then
  `CREATE DATABASE chessmaster OWNER chessmaster_app;`, and in mongosh run
  `use chessmaster` then `db.dropDatabase()`. Then follow path A.
- **Keep it and use a new pair**, for example `chessmaster_1m`: create that database the same way, then add
  `--pg-dsn "host=localhost port=5432 dbname=chessmaster_1m user=chessmaster_app" --mongo-db chessmaster_1m`
  to every importer command, use `chessmaster_1m` in the migration and check commands, and set
  `dbname=chessmaster_1m` and `CHESSMASTER_MONGO_DB=chessmaster_1m` in `backend/.env`. Both database names
  must match. Then follow path A.

If games are only stuck in `pending` or `failed`, all fifteen PostgreSQL and six MongoDB migrations are
`applied`, and the set is otherwise the 1M set, rerunning the import in section 4 with the same file completes
them instead; it verifies stored games and writes only what is missing. With any migration missing this does
not work (the importer needs the full schema, and 002 refuses to run while games are not ready), so take path C.

## 4. Import the 1M dataset (paths A and C)

Test the parser on 1,000 games first (no writes), then run the full import:

```bash
backend/.venv/bin/python database/importer/bulk_import.py ~/chessdata/lichess-2025-01-1m.pgn.zst --limit 1000 --dry-run
backend/.venv/bin/python database/importer/bulk_import.py ~/chessdata/lichess-2025-01-1m.pgn.zst --limit 1000000 --password-prompt
```

- It prints one JSON progress line about every 10,000 games. The first measured 1M load took about
  61 minutes on a 10 core Mac with 16 GB of memory; that was before the search tables were added, and the
  importer now also writes them, so allow longer. It slows down as the MongoDB index grows; that is expected.
- It is safe to stop and rerun with the same command. Stored games are verified, not rewritten.
- It writes the search tables (006, 007, 009, 012) as it goes and refreshes the player totals view (011) at
  the end, so no backfill is needed after a fresh import. It also writes every `game_moves` document as
  schema version 2 with its `endgame` field, so the endgame backfill (path B step 5) is not needed either.
- On Windows the importer has not been tested. If `zstd` is not available there, decompress the file first
  (2.33 GB) and pass the `.pgn` path instead.

## 5. Build the explorer counts (all paths)

After the import, with no uploads running:

```bash
backend/.venv/bin/python database/importer/build_explorer.py --password-prompt
backend/.venv/bin/python database/importer/build_move_quality.py
```

The first takes about 2.5 minutes on 1M, using up to 2.1 GB of memory. It checks every count against
PostgreSQL and fails rather than storing wrong numbers. Without it the site still works but the explorer
counts every position live.

The second fills the MongoDB collection `move_quality` (migration 005), the explorer's "Cost" column: what
each opening move loses on average in the engine-analysed games. It is one aggregation pipeline inside
MongoDB (about 40 seconds on 1M, 2,875 documents, under 1 MB) and reads MongoDB only, so it asks for no
password. Without it the site works and the column stays empty. It is not kept current by uploads, edits or
deletes: rerun it after an import, like the first command.

Rerun both check scripts. They should now match the expected table in section 3.

Optional: the two reporting views in `database/postgres/views/` (opening and player statistics) are not needed
to run the site. To create them, see "Stats views" in `database/README.md` (about 5 seconds on 1M).

## 6. Run the site

Two terminals, from the project root:

```bash
# Terminal 1: backend on http://127.0.0.1:8000
cd backend
.venv/bin/uvicorn app.main:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
```

```bash
# Terminal 2: frontend on http://localhost:5173
cd frontend
npm run dev
```

Check `http://127.0.0.1:8000/api/health` (both databases `ok`), then open `http://localhost:5173`.
The explorer on the home page should report 1,000,000 games.

Accounts are never seeded. To test superuser features (editing and deleting any game), create one once:

```bash
cd backend
.venv/bin/python scripts/create_superuser.py
```

Ordinary accounts are created on the site through Sign in, then Create account.

## 7. What to try

- Home: type a line such as `e4 e5 Nf3` or an opening name in the search box; play moves in the explorer.
- Search filters (Advanced): players with the exact name option, ratings, time class, result, dates, length,
  how the game ended, has analysis, position and move filters; the sort menu.
- Open a game: replay, PGN, add to playlist. Players page and a player's page.
- Open a game that has analysis (Games page, filter "has analysis"): `?!`, `?` and `??` on the moves, the
  time-per-move chart and the White against Black table come from a MongoDB aggregation
  (`GET /api/games/{id}/analysis`). A player's page has an Analysis tab from the same data; the pipelines
  run on their own with `mongosh ... --file queries/mongo_game_analysis.js`.
- Explorer "Cost" column: play `e4 e5 Nf3` and look at `Bc5` (−14%, a mistake by the engine in all 348
  analysed games that played it). The numbers are precomputed by a MongoDB aggregation ending in `$merge`
  (collection `move_quality`); `mongosh ... --file queries/mongo_move_quality.js` runs it read-only on a
  sample and prints the costliest common moves.
- Signed in: playlists with notes; Upload with the sample PGN, then edit and delete your upload from the
  game viewer.
- The API log button shows each call's browser time and the PostgreSQL and MongoDB time from the server.

## 8. Tests (optional)

```bash
(cd backend && .venv/bin/python -m pytest -q)     # offline tests run without a database
(cd frontend && npm test && npm run build)
```

The backend database tests need a separate empty database (`chessmaster_backend_test`) with PostgreSQL
migrations 001 to 015 and MongoDB 001 to 006 applied, and `CHESSMASTER_TEST_PG_DSN` set in `backend/.env`;
without it they are skipped. They only delete accounts they create. The importer tests take any of the
datasets, compressed or not: `backend/.venv/bin/python database/importer/test_import_lichess.py data/lichess-2025-01-demo-10k.pgn.zst`.

At the original handoff, 506 backend tests (database tests included) and 17 frontend tests passed. With the
changes in `CHANGES.md` the counts are 729 backend and 161 frontend, with a clean frontend build and type check.

## 9. Please review in particular

These change the agreed design and need a group decision before submission:

1. **Move and position filters moved into PostgreSQL.** Search by line, turn and position now uses derived
   tables (`game_move_tokens`, `game_positions`, `game_endings`, `game_rating_sums`, migrations 006 to 012)
   built from MongoDB moves, which stay the store of record. Measurements are in
   `database/benchmarks/results/move-filters-summary.md` and `position-filter-summary.md`.
2. **MongoDB index replaced.** MongoDB migration 002 replaces `position_before_lookup` with
   `position_ply_lookup` (smaller, and it serves the same queries plus the ply bound).
3. **Explorer is a hybrid.** Common positions (at least 1,000 games) are precomputed in MongoDB
   `explorer_buckets` and kept current on upload, edit and delete; rarer positions are counted live.
4. **Speed rule.** Time class follows the Lichess rule (base + 40 x increment; bullet under 180 s, blitz under
   480 s, rapid under 1500 s). Levl's `database/postgres/views/v_player_stats.sql` and
   `queries/levl_player_queries.sql` were switched to the same rule so all counts agree.
5. **Upload dates.** An upload's date comes from `UTCDate`/`UTCTime`, or from `Date`/`Time` when those are
   missing.

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| `relation "..." already exists` when applying a migration | It was already applied; nothing changed. Continue with the next missing one. |
| `Recover pending/failed imports before applying this migration` (002) | Take path C (the importer cannot finish them without 002). |
| `must be owner of materialized view v_player_totals` | 011 was applied as another role. As the PostgreSQL administrator: `ALTER MATERIALIZED VIEW v_player_totals OWNER TO chessmaster_app;` |
| `must be owner of table ...` when applying 002, 004 or 010 | Earlier migrations were applied as another role (for example `postgres`). Take path C and apply everything as `chessmaster_app`. |
| Health shows a database `unavailable` | Start the service (`brew services start postgresql@18` / `mongodb-community@8.0`, or Windows Services) and check `backend/.env`. |
| `zstd: command not found` | Install zstd or decompress the file and pass the `.pgn`. |
| Frontend shows network errors | The backend is not running on 127.0.0.1:8000. |
| Explorer is slow on the start position | `build_explorer.py` has not been run, or MongoDB 004 was applied after it (rerun the builder). |
| The explorer's "Cost" column is empty everywhere | MongoDB 005 is missing or `build_move_quality.py` has not been run. |
| No game shows an endgame label, or `/games/endgames` says the endgame types are not set up | MongoDB 006 is missing (the page answers 503 without it), or `backfill_endgames.py` has not been run (path B step 5). |
