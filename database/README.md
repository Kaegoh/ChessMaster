# Database schema

The initial schema contains eight PostgreSQL tables and two MongoDB collections.
It stores metadata and application records in PostgreSQL, and mainline moves, original
PGNs and optional source evaluations in MongoDB. The same case sensitive game ID links
them. These files create schema only and do not seed accounts or games.

Migrations 002 to 015 below add to that initial schema.

**Setup files.** `setup/postgres_setup.sql` and `setup/mongo_setup.js` create the final schema in one step and are
what the user manual uses for a new install. They are generated, not edited: change the schema with a new
migration, then run `python setup/build_setup.py` (from the repository root: `python database/setup/build_setup.py`).
It applies every migration to scratch databases, dumps the result, applies the dump to a second pair of scratch
databases and checks that tables, columns, constraints, indexes, triggers, functions, materialised view state,
sequences and MongoDB collections match. It needs a PostgreSQL role that can create databases (`--admin-dsn`),
refuses to run if a scratch database already exists, and drops only the scratch databases it created. Every constraint, and the reason for it, is in
[constraints.md](constraints.md). The ER diagram is in `diagrams/`.

## Files

- `postgres/migrations/001_initial_schema.sql`: tables, constraints, upload ID sequence,
  participant triggers and initial indexes.
- `postgres/migrations/002_bcnf_refinement.sql`: moves the time control out of `games` into its own table
  `time_control` (`notation` unique, with `base_seconds` and `increment_seconds` derived from it and checked
  against it), and `games` keeps a `time_control_id` foreign key. Before this, base and increment depended on
  the notation and not on the game, so they repeated on every game with the same time control (a BCNF
  violation). It locks `games` and refuses to run while any game is `pending` or `failed`; finish or recover
  imports first.
- `postgres/migrations/003_time_control_index.sql`: replaces `games_time_control_lookup` with the partial
  covering index `games_time_control_ready` on (`time_control_id`, `played_at`, `game_id`) INCLUDE (`result`)
  WHERE `import_state = 'ready'`. It serves "filter by time control, newest first" and result counts from the
  index alone. The variants that were measured, and why this one was chosen, are in
  `benchmarks/index-benchmark-log.md`.
- `mongodb/migrations/001_initial_collections.js`: collection validators and move indexes.
- `mongodb/migrations/002_position_ply_index.js`: replaces `position_before_lookup` with
  `position_ply_lookup` on (`moves.position_before`, `moves.ply`), built before the old index is dropped.
  It serves every query the old index served and lets the position filter bound the ply. 2.5 GB and about
  70 s at 1M games (the old index was 4.5 GB after incremental building during import).
- `postgres/migrations/004_sessions.sql`: `app_session` login session table (SHA-256 of the
  cookie token, cascades with its user) and a `users.username` format check (3 to 20
  letters, digits, `_` or `-`). Apply after 001 to 003 in the same way as 001. Used by `backend/`.
- `postgres/migrations/005_rating_index.sql`: `game_player (rating, game_id)` index so game search can
  walk games from the highest rating (top rated sort, rating filters). About 60 MB and 1.2 s to build at 1M games.
  For large bulk loads, dropping it first and recreating it afterwards is cheaper than maintaining it
  (measurements in `benchmarks/results/rating-search-summary.md`).
- `postgres/migrations/006_move_tokens.sql`: `game_move_tokens`, one row per game with `ply_count` and one
  integer token per ply (ply shifted left 21 bits, OR a code computed from the SAN; see
  `importer/move_tokens.py`), GIN indexed for line and turn filters. Derived from MongoDB `game_moves`, which
  stays the store of record. CHECKs keep the token count equal to `ply_count` (at most 1023) and every token
  in ply order; NULL tokens mark a non-standard start. Both importers write the row in the transaction that
  marks a game ready. For games imported before 006, run `importer/backfill_search_tables.py` once (18 minutes
  for 1M games, then `REINDEX INDEX game_move_tokens_search` shrinks the index from 346 to 284 MB); it ends with the completeness check (ready games without a row must be 0).
  About 640 MB at 1M games; measurements in `benchmarks/results/move-filters-summary.md`.
- `postgres/migrations/007_game_positions.sql`: `game_positions`, one row per game with distinct 64-bit hashes
  of the positions after plies 0 to 20 and of the final position (`importer/move_tokens.py` `position_hash`),
  GIN indexed for the position filter; positions reached only later come from MongoDB migration 002.
  Written by both importers in the ready transaction and filled for existing games by the same backfill
  script (344 s for 1M games). About 780 to 850 MB at 1M games (heap 234 MB; GIN 510 MB as left by the
  backfill, 583 MB after a REINDEX, so no rebuild is needed)
- `postgres/migrations/008_game_length_index.sql`: btree index on `game_move_tokens (ply_count, game_id)` for
  the game length filter and the shortest and longest sorts. 30 MB and under 1 s at 1M games; timings in
  `benchmarks/results/length-filter.json`.
- `postgres/migrations/009_game_endings.sql`: `game_endings (game_id, ends_in_mate)`, one row per ready game:
  whether the position after the last move (the start, for games without moves) is checkmate. Derived from
  MongoDB moves like 006 and 007, written by both importers in the ready transaction and filled by the same
  backfill script; the API derives the `endedBy` label from it with `games.result` and `games.termination`.
  Stores the fact, not the label, so the table is in BCNF (only dependency game_id -> ends_in_mate).
- `postgres/migrations/010_playlist_rules.sql`: playlist names unique per owner ignoring case
  (`playlist_owner_name` on `(user_id, lower(name))`), stored trimmed and at most 100 characters; playlist
  notes at most 2,000 characters, empty notes stored as NULL.
- `postgres/migrations/011_player_totals.sql`: materialized view `v_player_totals`, one row per Lichess player
  with ready games (games including unfinished, won, drew, lost, average rating), for the ranked player list
  and search suggestions. 3.4 s and 138 MB at 1M games; `REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_totals`
  takes about 6.5 s and does not block readers. Both importers refresh it at the end of every run, best effort after a
  stopped run. No time class column, so it does not depend on a speed rule. Apply it as
  `chessmaster_app`: only the view's owner can refresh it.
- `postgres/migrations/012_game_rating_sums.sql`: derived table `game_rating_sums` (sum of both ratings per
  game, NULL when one is missing) with index `game_rating_sums_top` (rating sum descending, game id), so the
  position explorer finds the 8 highest rated games by walking the index (0.4 to 1.4 s down to 3 to 5 ms for
  the start position on 1M). 110 MB at 1M games. The importers and uploads write it with the other search rows.
- `postgres/migrations/013_player_board.sql`: materialized view `v_player_board` for the player leaderboard: one
  row per Lichess player, scope (`all` or a time class, ultrabullet split out) and period (`all`, or the last 14
  or 7 days of the data), for players with at least 5 games there. Columns: record, score, average rating, and
  for one rating class the latest and peak rating and the change over the period, the time class mix, the
  favourite opening family and the last game. One index per sort (games, rating, score, change) led by scope and
  period, plus a name index. About 292,000 rows and 149 MB on 1M; built or refreshed in about 30 s
  (`REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_board`, run by the importers and after a superuser delete).
- `postgres/migrations/014_explorer_pending.sql`: table `explorer_pending`, an outbox for the explorer counts
  kept in MongoDB. The count change of an upload, result edit or delete is inserted in the same transaction as
  the game change and applied to `explorer_buckets` afterwards, so the two databases cannot drift apart when a
  request stops between them. Normally empty.
- `postgres/migrations/015_playlist_details.sql`: `playlist.description` (optional, trimmed, at most 500
  characters) and `playlist.updated_at`, kept by two triggers (`playlist_touch` on the playlist's own name and
  description, `playlist_game_touch` on entries added, removed or re-noted), so every write path updates it.
- `mongodb/migrations/003_explorer_buckets.js`: collection `explorer_buckets` for precomputed explorer counts.
- `mongodb/migrations/004_explorer_keyed_cells.js`: stores bucket cells as objects keyed by their dimensions so
  the backend updates them with atomic `$inc`; the validator checks document structure only (a per-cell schema
  made each update 23 ms instead of 0.5 ms). Removes documents in the 003 array shape; rebuild afterwards.
- `mongodb/migrations/005_move_quality.js`: collection `move_quality`, one document per (position, move) with
  what the move costs its mover on average in the engine-analysed games (`_id: {p, m}`, `san`, `games`,
  `avg_loss`, `avg_cp_loss`, `inaccuracies`, `mistakes`, `blunders`, `built_at`), behind the explorer's "Cost"
  column. Strict validator with no other fields allowed; the explorer reads by `_id`, so there is no further
  index. **Derived and rebuildable**, like the materialized views: `importer/build_move_quality.py` fills it
  with one aggregation pipeline that ends in `$merge` (about 40 s, 2,875 documents and 0.6 MB on 1M at the
  default threshold of 30 games) and must be rerun after imports. Uploads, edits and deletes do not update
  it, and it covers all analysed games whatever filters the explorer is given. Refuses to run when the
  collection exists; to start over, drop the collection (it holds nothing that cannot be rebuilt), apply the
  file and run the builder.
- `mongodb/migrations/006_endgame_types.js`: schema evolution of `game_moves` (see "Schema evolution"
  below). `collMod` replaces the validator with one that accepts `schema_version` 1 (no `endgame` field) and
  2 (`endgame` required: null or `{family, type, white, black}`), still strict with no other fields allowed,
  and builds two partial indexes: `endgame_family_type` on `(endgame.family, endgame.type, _id)` over the
  documents that have an endgame, and `schema_v1_pending` on `(schema_version, _id)` over the documents still
  on version 1. Repeatable. It rewrites no document; `importer/backfill_endgames.py` upgrades existing ones.
- `importer/endgames.py`: the endgame definition and the family rules, shared by the importers, the backfill
  and the backend.

## Schema evolution: `game_moves` version 1 to 2

The endgame label is a new field on documents that already existed, so it shows how a document schema
changes in MongoDB while the application stays up. It was done in three steps on the 1M database.

1. **Validator change** (`006_endgame_types.js`, `collMod`). `game_moves` has a strict validator with
   `additionalProperties: false` and, until now, `schema_version: enum [1]`, so a document with a new field was
   rejected. A migration was therefore needed, but only of the collection's metadata: the new validator
   accepts both versions through `oneOf` (version 1 must not have `endgame`, version 2 must have it).
   `collMod` took effect at once and read no document; all 1,000,000 stored documents stayed valid as
   version 1. The two index builds in the same file took 16 s.
2. **Online backfill** (`importer/backfill_endgames.py`). While it ran (4 minutes, site up), version 1 and
   version 2 documents coexisted. Each document moved from 1 to 2 in one atomic update
   (`{_id, schema_version: 1}` → `$set: {schema_version: 2, endgame}`), so none was ever half upgraded, and
   the validator refuses the two half states (version 2 without the field, version 1 with it). The work list
   is the partial index `schema_v1_pending`: it holds only version 1 documents, so the script resumes where
   it stopped, "how many are left" is an index count, and the index is empty when the backfill is done.
3. **Writers and readers.** The importers and the upload path write version 2 from the start. Readers treat
   a missing `endgame` as "not labelled yet": the game is shown without a label and is absent from the
   endgame lists, and `GET /api/endgames` reports how many documents are still on version 1.

`endgame` is null when the final position is not an endgame or the game has no moves. A final position is an
endgame when each side has at most 13 points of pieces (Q 9, R 5, B 3, N 3; king and pawns not counted),
Speelman's definition. Otherwise the value is:

| Field | Meaning | Example |
|---|---|---|
| `white`, `black` | Material signature of each side: K, then Q R B N in that order, then one P per pawn | `KRPP`, `KRP` |
| `type` | Both signatures, stronger side first, so colours do not matter. Stronger: more points (Q 9, R 5, B 3, N 3, P 1), then more men, then more queens, rooks, bishops, knights, pawns in that order | `KRPP v KRP` |
| `family` | One of 15 names, from the pieces only (table below) | `Rook endgame` |

Family rules, first matching row wins. "Pieces" means queens, rooks, bishops and knights; "minor" means
bishops and knights. Games are the counts on the 1M set (383,785 games, 38.4%, end in an endgame, in 9,330
distinct family and type pairs).

| Condition | Family | Games |
|---|---|---|
| Neither side has a piece (kings and pawns, or bare kings) | Pawn endgame | 26,013 |
| One side has pieces, the other only its king | Pieces v lone king | 34,629 |
| One side has pieces, the other only king and pawns | Pieces v pawns | 81,177 |
| Queen on the board; both sides have only queens | Queen endgame | 5,491 |
| Queen on the board; one side only queens, the other only rooks | Queen v rook | 6,910 |
| Queen on the board; one side only queens, the other only minor pieces | Queen v minor piece | 4,876 |
| Queen on the board; anything else | Queen and pieces | 27,811 |
| No queen, rook on the board; both sides have only rooks | Rook endgame | 40,219 |
| No queen; one side only rooks, the other only minor pieces | Rook v minor piece | 16,491 |
| No queen, rook on the board; anything else | Rook and minor pieces | 121,376 |
| Minor pieces only; one bishop each, on squares of different colours | Opposite-coloured bishops | 3,930 |
| Minor pieces only; one bishop each, on squares of the same colour | Same-coloured bishops | 2,310 |
| Minor pieces only; both sides have only knights | Knight endgame | 2,576 |
| Minor pieces only; one bishop against one knight | Bishop v knight | 4,670 |
| Minor pieces only; anything else | Minor piece endgame | 5,306 |

Indexes and what they serve (explain output on 1M; `queries/mongo_endgames.js` reruns them):

- Counts per family and type: `$match {"endgame.family": {$gte: ""}}` then `$group`, an index-only scan of
  `endgame_family_type` (383,785 keys, 0 documents, about 220 ms). Written as `{$exists: true}` the same
  match fetches every document and takes 20 s, because an index cannot answer `$exists`.
- One page of a family or type: a scan between two index keys, `limit + 2` keys and 0 documents (under 1 ms).
- Total of a family or type: a `COUNT_SCAN` (121,376 keys in 38 ms for the largest family).
- Documents still on version 1: a count on `schema_v1_pending` (1 key when the backfill is complete).

Storage on 1M: the documents grew from 14,143.6 MB to 14,189.0 MB uncompressed (45 bytes a document on
average). The collection file grew from 5.16 GB to 9.44 GB because the backfill rewrote every document; 4.13 GB
of that is free space inside the file that MongoDB reuses for later writes (`compact` would return it to the
operating system; it was not run). The two new indexes take 15.9 MB and 17.3 MB.

The label is not copied into PostgreSQL, so the endgame lists cannot be combined with the SQL search filters:
that would need the label in a PostgreSQL table.

## Stats views (optional)

`postgres/views/` holds two materialized views for reporting. They are not numbered migrations and the site
does not read them (it uses `v_player_totals` from 011 and `v_player_board` from 013), so the site runs
without them. Apply them when you want the statistics for the report or for ad hoc queries.

| View | One row per | Columns | On 1M games |
|---|---|---|---|
| `v_opening_stats` | opening | games, White wins, Black wins, draws and each as a percentage | 2,744 rows, under 1 MB, 0.2 s to build |
| `v_player_stats` | player and time class (Lichess rule: base + 40 x increment) | games, wins, draws, losses, peak and average rating, last played | 800,646 rows, 133 MB, 4 s to build |

Both count ready games only and leave out unfinished games (result `*`), so the percentages add up to 100.

```bash
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/views/v_opening_stats.sql
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/views/v_player_stats.sql
```

Each file drops and recreates its view, so it is safe to run again. Apply them after the import. The importers
do not refresh them; after loading more games run
`REFRESH MATERIALIZED VIEW CONCURRENTLY v_opening_stats;` and the same for `v_player_stats`. More in
`postgres/views/README.md`.

## Apply once to a new project database

Review the schema before applying it. Use PostgreSQL 18.6 and MongoDB 8.0.32. Run from
the repository root with the servers already running and the project database login
configured. Passwords are entered interactively.

With psql and mongosh on PATH, these commands work in macOS Terminal or Windows PowerShell:

```text
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/migrations/001_initial_schema.sql
mongosh "mongodb://localhost:27017/chessmaster" --file database/mongodb/migrations/001_initial_collections.js
```

For Homebrew PostgreSQL without psql on PATH:

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/migrations/001_initial_schema.sql
```

For the default Windows PostgreSQL installation without psql on PATH:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W -v ON_ERROR_STOP=1 -f database/postgres/migrations/001_initial_schema.sql
```

The SQL migration runs in one transaction. It fails on existing objects rather than
resetting a database. MongoDB checks for existing target collections before creating
anything. Its collection and index creation is not one transaction. If execution fails
partway through, inspect the resulting schema and prepare a corrective migration.
Neither file drops existing data. Keep future schema changes in separate numbered files;
these initial files are not a migration runner or a migration history ledger.

## Data contract

- SQL game IDs and MongoDB string IDs must match exactly, including case. SQL imposes
  no fixed ID length. Source recognition and accepted ID formats belong to the importer.
- `allocate_upload_game_id()` allocates UPL:0000 through UPL:FFFF without cycling.
  Sequence values are not reclaimed on rollback. Reuse existing IDs on retries.
- Known Lichess player IDs are lowercase usernames; original names remain for display.
  Unidentified uploaded players are not merged by display name.
- Missing observations stay null or absent. Opening names and tournament identities
  come from source data. Named openings without ECO deduplicate with null ECO equality.
- Result and import state are separate. Exactly one white and one black participant
  must exist at transaction end for a ready game. Participant writes lock their game
  row to serialize with readiness changes. Write complete participant pairs in one
  transaction and retry transactions when PostgreSQL reports a deadlock.
- Base time and increment must both be null or both nonnegative. Their correspondence
  to the original time control and UTC timestamp parsing require importer validation.
- `content_hash` is a lowercase SHA256 fingerprint of the complete accepted source
  record. Its canonicalisation must be fixed before importer implementation. Store the
  same hash in SQL and MongoDB for one version. Hash equality alone is insufficient
  to prove duplicate content or successful cross database writes.
- The upload fingerprint index prevents duplicate unidentified records for one owner.
  Compare complete source records before reusing an ID. A hash conflict with unequal
  content must fail visibly rather than merge games. Ordinary imports cannot acquire
  ownership of an existing game by replacing it.
- Moves use sequence ply starting at 1, actual board fullmove number and actual moving
  colour. `initial_fen` holds all six FEN fields; `position_before` holds the agreed
  four field key with legal en passant. Validate FEN, legal replay, SAN, positions,
  clocks and turn consistency in the importer. Validators check types and contiguous
  plies, but cannot prove chess legality. They do not settle acceptance of empty uploads.
- Evaluations have positive ply and exactly one integer cp or mate score, from White's
  perspective, without duplicate plies. Only create analysis when source scores exist.
  Validate evaluation references against moves in the backend. Initial position scores
  and extra engine metadata require a later policy before being accepted.
- Use `$elemMatch` for turn searches so move number, colour and UCI match one move.
  Explorer aggregation deduplicates game and next move pairs and excludes unfinished
  results from outcome percentage denominators.
- Preserve the complete accepted PGN, including annotations and variations. Enforce
  input and BSON document size limits before writing; reject rather than truncate.

## Backend work still required

The application must enforce uploader and playlist ownership and persisted superuser
roles. Public registration must assign the ordinary user role. Database constraints do
not provide caller authorization or validate the password hashing algorithm.

Only expose ready games. Readiness requires matching MongoDB moves and any expected
analysis to be acknowledged before the final SQL state change. There is no cross database
foreign key or transaction. Implement retries, reconciliation and coordinated deletion.
SQL game deletion cascades participants and every playlist membership and note; it does
not delete MongoDB documents. Deleting a playlist leaves its games intact. Account deletion
is blocked while uploads reference the account until an ownership policy is agreed.

No speed classification, playlist name uniqueness rule, synthetic source data or default
superuser account is added by these migrations.
