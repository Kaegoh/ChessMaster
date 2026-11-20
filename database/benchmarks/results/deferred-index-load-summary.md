# Bulk load with indexes maintained or built after the load

Measured 19 November 2026 on the 1M demo dataset (`data/lichess-2025-01-1m.pgn.zst`, SHA-256 `daf3ddb6...9098`).
Script: `database/benchmarks/deferred_index_load_bench.py`. Raw results: `deferred-index-load-maintained.json`
and `deferred-index-load-deferred.json` (progress every 10,000 games with MongoDB cache figures).

## Method

- Each variant loaded into its own new database pair (`cm_load_maintained`, `cm_load_deferred`) created from
  PostgreSQL migrations 001 to 012 and MongoDB migrations 001 to 004, with `database/importer/bulk_import.py`
  at its defaults (10 workers, batches of 1,000 games). The local `chessmaster` databases were not used.
- **Maintained:** every index present during the load, as the importer runs today.
- **Deferred:** before the load, the 12 non-unique secondary PostgreSQL indexes on the large tables and both
  MongoDB `game_moves` secondary indexes (`turn_move_lookup`, `position_ply_lookup`) were dropped; after it,
  they were recreated from their exact original definitions, timed one by one. Primary keys and unique
  constraints stayed in both variants because the importer's lookups, `ON CONFLICT` clauses, foreign key checks
  and participant triggers use them.
- Both PostgreSQL and MongoDB were restarted before each variant. Machine: 10 core Mac, 16 GB memory,
  PostgreSQL 18.6 and MongoDB 8.0.32 (the project versions in `database/README.md`). Recorded settings:
  shared_buffers 128 MB and maintenance_work_mem 64 MB; WiredTiger cache maximum 8,053,063,680 bytes (7.5 GiB,
  the MongoDB default for 16 GB of memory).
- Both runs were checked before their results were written: 1,000,000 ready games with the ID fingerprint of
  the demo set, 2,000,000 participant rows, 1,000,000 `game_moves` and 95,002 `game_analysis` documents, no
  ready game without its four search rows, 715,002 rows in `v_player_totals`, and identical index definitions.

## Results

| | Maintained | Deferred |
|---|---|---|
| Import | 6,252 s | 1,308 s |
| Index build after the load | none | 206 s |
| **Total** | **6,252 s (104 min)** | **1,514 s (25 min)** |
| Speed-up | | **4.1 times** |
| MongoDB `game_moves` indexes | 5.40 GB | 3.08 GB |
| PostgreSQL database | 3.03 GB | 3.00 GB |

Index build times after the load: MongoDB `position_ply_lookup` 94 s and `turn_move_lookup` 73 s; PostgreSQL
`game_positions_search` 19 s, `game_move_tokens_search` 12 s, the other ten 0.2 to 1.9 s each. Both totals
include the `v_player_totals` refresh at the end of the import (about 10 to 12 s).

### Throughput during the load

Rate over each block of 100,000 games (from the importer's progress lines, so the last block excludes the
`v_player_totals` refresh), with the WiredTiger cache size and the cumulative number of pages MongoDB read
from disk into the cache:

| Games | Maintained rate | Cache | Pages read | Deferred rate | Cache | Pages read |
|---|---|---|---|---|---|---|
| 100,000 | 850/s | 2.1 GB | 127 | 847/s | 1.4 GB | 32 |
| 200,000 | 545/s | 4.0 GB | 3,539 | 890/s | 2.7 GB | 33 |
| 300,000 | 339/s | 6.0 GB | 16,450 | 836/s | 4.1 GB | 41 |
| 400,000 | 227/s | 6.3 GB | 112,000 | 759/s | 5.3 GB | 253 |
| 500,000 | 187/s | 6.2 GB | 417,589 | 788/s | 6.4 GB | 303 |
| 600,000 | 140/s | 6.3 GB | 883,024 | 765/s | 6.4 GB | 442 |
| 700,000 | 123/s | 6.3 GB | 1,587,731 | 740/s | 6.5 GB | 1,690 |
| 800,000 | 105/s | 6.2 GB | 2,439,276 | 700/s | 6.4 GB | 1,891 |
| 900,000 | 98/s | 6.0 GB | 3,404,168 | 690/s | 6.4 GB | 1,990 |
| 1,000,000 | 86/s | 6.2 GB | 4,468,936 | 737/s | 6.4 GB | 3,472 |

With the indexes maintained, the rate fell by a factor of about 10. It fell from the first blocks onwards
(850, 545 and 339 games per second while the cache grew to 6 GB), and the pages read from disk accelerated once
the cache passed about 6 GB, which is close to WiredTiger's documented default eviction target of 80 percent of
the cache maximum; by the end they reached 4.5 million. The likely cause, inferred from the page reads rather
than measured directly, is that index pages for random position keys no longer fitted in memory, so inserts
waited on disk reads. With the indexes deferred, the cache filled to the same level but MongoDB read only 3,472
pages, and the rate stayed between 690 and 890 games per second, falling by about a fifth over the load.

## Interpretation

- Building the secondary indexes after a bulk load made the full 1M import 4.1 times faster on this machine,
  and produced smaller MongoDB indexes (3.08 GB against 5.40 GB) because they were built in one sorted pass
  rather than by random inserts. Most PostgreSQL B-tree indexes were also smaller; the GIN index
  `game_positions_search` was larger when built in one pass (611 MB against 473 MB).
- The slowdown in the maintained load followed the cache: throughput dropped once the indexes outgrew the
  memory available to MongoDB, and stayed flat when there were no secondary indexes to maintain. This run
  measures one dataset size, so it does not show how load time grows with size; the data is consistent with
  the slowdown being tied to index size against memory rather than to the number of games loaded as such.
- For larger loads (a full month is about 100 million games), the deferred method is expected, but not
  measured, to keep the load rate much closer to its starting value; index builds, storage and memory still
  grow with the data. Beyond one machine this
  points to partitioning by month and to sharding MongoDB, which this benchmark does not measure.
- Deferring indexes suits trusted bulk loads into an offline database. Searches that rely on the dropped
  indexes are slow or unavailable until the rebuild ends (206 s here), so it does not apply to uploads into a
  live system, which keep the maintained indexes (the move token rows measured 0.41 ms per uploaded game, `move-filters-summary.md` section 8).

## Limitations

- One run per variant, maintained first; the operating system file cache was not cleared between runs.
- Default PostgreSQL maintenance_work_mem (64 MB, recorded) and MongoDB index build memory (documented
  default 200 MB, not recorded) were kept for the rebuild, so the deferred builds were not tuned and the speed-up is, if anything, understated.
- The deferred variant ran ANALYZE after the rebuild, which was not timed (the maintained variant relies on
  autovacuum during the load, whose cost is part of its measured time).
- The earlier 1M load on 11 November (3,635 s, `database/importer/README.md`) used the older schema without migrations 004 to 012 and is not
  comparable with these runs.
