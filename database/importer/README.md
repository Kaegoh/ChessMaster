# Lichess sample importer

Imports identified standard chess games from an uncompressed UTF8 PGN file into
existing PostgreSQL and MongoDB schemas. Run commands from the repository root.
The default destination is chessmaster in both databases. No schemas are created
or reset and no application accounts or playlists are seeded.

## Environment

The tested interpreter is Python 3.9.6 on macOS. Python 3.9 or later is required;
other interpreter versions and Windows execution have not yet been tested.
Dependencies and their transitive versions are pinned in requirements.txt.

Mac:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r database/importer/requirements.txt
```

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r database/importer/requirements.txt
```

On Windows, use .\.venv\Scripts\python.exe wherever python appears below.

## Run

Replace path/to/sample.pgn with the sample file received from the group.
Parse ten games without database writes first:

```text
python database/importer/import_lichess.py path/to/sample.pgn --limit 10 --dry-run
```

Import ten games, entering the existing PostgreSQL role password interactively:

```text
python database/importer/import_lichess.py path/to/sample.pgn --limit 10 --password-prompt
```

Import the full sample:

```text
python database/importer/import_lichess.py path/to/sample.pgn --limit 1000 --password-prompt
```

Repeat the same command to verify existing records and recover interrupted imports.
An identical record retains its game ID and participant rows. Conflicting source content
fails visibly without replacing an existing MongoDB document. Records imported before
an error remain stored; no later records are processed.

The importer accepts --pg-dsn, --mongo-uri and --mongo-db for other destinations.
Both database names must match. PostgreSQL DSNs must not contain passwords; use the
interactive prompt or private libpq configuration. Keep credentials out of shell history.
Local MongoDB defaults assume the README localhost setup without authentication.

## Fast batch import

bulk_import.py loads large files. It applies the same rules as import_lichess.py by
calling its prepare function, so both importers store the same records. Use
import_lichess.py for small samples and bulk_import.py for large subsets.

```text
python database/importer/bulk_import.py path/to/games.pgn.zst --limit 1000000 --dry-run
python database/importer/bulk_import.py path/to/games.pgn.zst --limit 1000000 --password-prompt
```

- Input is a PGN file, or a .pgn.zst file streamed through zstd, which must be on PATH.
  The archive is never extracted to disk. --limit is required and bounds the games read.
- Records are split at Event header lines, parsed and replayed in parallel worker
  processes (--workers, default all cores), then written in batches (--batch-size,
  default 1000, maximum 2000).
- Each batch follows the same protocol as the single game importer: advisory locks on
  every game ID, metadata and participants committed as pending, MongoDB documents
  written and read back for comparison with the source, then the batch marked ready.
  Constraints and triggers stay enabled.
- Repeat the same command after an interruption. Ready games are verified and not
  rewritten, unfinished games are completed, and a differing record stops the run
  without replacing stored data. Any invalid record stops the run and reports its number.
- Progress is printed as one JSON line about every 10000 games.


- Read one game at a time, with a default 1 MiB record cap and 10000 mainline move cap.
  --limit always bounds the number of games. import_lichess.py reads uncompressed PGN only;
  bulk_import.py also reads zstd compressed files.
- Preserve supplied PGN headers and the complete accepted PGN including variations and comments.
  Fingerprints normalise line endings and outer blank lines only. Other formatting changes
  count as different source content. Hash equality alone never proves duplicate content.
- Require a recognised eight character Lichess Site ID and identifiable players.
  Custom FEN requires SetUp 1. Nonstandard variants are rejected. Games with no moves
  are kept with an empty moves array so their results count toward win rates.
  This trusted dataset importer does not implement application uploads or authentication.
- Reject parser errors and replay the mainline legally. Keep supplied SAN, derive UCI,
  actual move number, colour and the four field position key. Missing clocks remain absent.
- Store only available move evaluations as White perspective cp or mate scores. Initial
  position scores are rejected until a separate policy is agreed.
- Preserve original UTC date and time. Unknown timestamps remain null. Preserve time
  control text and derive numeric fields only for recognised base plus increment formats.
- Reuse players, openings and source tournament identities. An Event URL supplies tournament
  identity; no missing tournament name, title or country is fabricated. Existing global player
  display names and country observations are retained rather than overwritten by later games.

## Recovery and concurrency

A PostgreSQL session advisory lock serialises cooperative imports of the same game ID.
Metadata and both participants commit as pending. MongoDB documents are written with
acknowledgement and checked against the source before SQL commits ready. Normal document
write failures mark unfinished imports failed; process interruption can leave pending.
Reimporting the source checks existing documents, fills missing documents and marks ready.
A differing document requires manual investigation rather than automatic replacement.

There is no transaction or foreign key spanning PostgreSQL and MongoDB. Backends must
show only ready games and respect the import locking protocol. Automatic background
reconciliation, game deletion coordination and upload ownership are separate backend work.
The parser is suitable for the trusted dataset trial; complete adversarial upload validation
and large archive throughput have not been established.

## Checks

The validation tests use the original group sample and make no database writes:

```text
python database/importer/test_import_lichess.py path/to/sample.pgn
```

The sample import was checked on PostgreSQL 18.6 and MongoDB 8.0.32: 1000 games,
2000 participant rows, 68831 moves, and 9777 evaluations across 141 games.
All records were compared with their parsed source, including shared IDs, metadata,
participants, opening and tournament references, move documents and analysis documents.
Reimporting verified 1000 existing games and inserted none. Controlled interruptions
at the move and analysis write boundaries recovered with the same IDs. A full source
record conflict was rejected without changing an existing ready record.

bulk_import.py was checked on the same server versions on 11 November 2026. Both importers
loaded the same 2000 games into separate database pairs and every PostgreSQL row and MongoDB
document matched, compared by natural keys. Repeating the run verified all games and wrote
none, five games set back to pending with missing documents were completed, and an altered
stored document stopped the run without being replaced.

A 1000000 game subset then loaded into chessmaster in 3635 seconds on a 10 core Mac with
16 GB of memory: 1000000 ready games, 2000000 participant rows, 66570842 moves, 2643 games
with no moves, and 6201390 evaluations across 95002 games. The PostgreSQL and MongoDB ID
sets matched, and 2500 source records sampled evenly from the file matched both databases
in full. The rate fell from about 1000 games per second to about 160 as the MongoDB
position index grew to 4.5 GB and the cache filled. Storage was about 1 GB in PostgreSQL
and 10.7 GB in MongoDB. The first minute of a load into empty tables is slower until
PostgreSQL refreshes its table statistics. Windows execution has not been tested.

Driver references: [Psycopg transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
and [PyMongo collection operations](https://pymongo.readthedocs.io/en/stable/api/pymongo/collection.html).
