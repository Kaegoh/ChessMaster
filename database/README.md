# Database schema

The initial schema contains eight PostgreSQL tables and two MongoDB collections.
It stores metadata and application records in PostgreSQL, and mainline moves, original
PGNs and optional source evaluations in MongoDB. The same case sensitive game ID links
them. These files create schema only and do not seed accounts or games.

## Files

- `postgres/migrations/001_initial_schema.sql`: tables, constraints, upload ID sequence,
  participant triggers and initial indexes.
- `mongodb/migrations/001_initial_collections.js`: collection validators and move indexes.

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
