# Time control index: benchmark log

Zhi Nuo, 7 November 2026. Notes on how we picked the time control index, including the things that didn't work, so we can use it in the report.

## Setup

- MacBook, Apple silicon, 10 cores, 16 GB RAM.
- A separate PostgreSQL 18.6 instance, not our chessmaster database. Default memory settings (shared_buffers 128MB, work_mem 4MB).
- Migrations 001 and 002 applied as they are.
- Data: 10,000,000 games from the January 2025 Lichess archive (100,412,379 games). We took every 10th game or so across the whole month rather than the first 10M, because the first 10M only covers 1 to 3 January. All 31 days are in there, 294k to 340k games per day.

## Getting 10M games into PostgreSQL

**Our importer first.** On the first 2,000 games it managed 148 games/s with both databases, which works out to about 19 hours for 10M. It also stops the whole run on a game with no moves (aborted games). There were 5 of those in the first 2,000 and about 26,000 in the full 10M, so it couldn't run unattended anyway.

**So we wrote a quick bulk loader** that only fills the PostgreSQL tables. It uses the importer's own header parsing and rejection rules but skips move replay and MongoDB, which the index tests don't need. On the same 2,000 games it produced exactly the same rows as the importer. It's only for benchmarking.

**Keeping indexes during the load backfired.** At 1M games it made no difference (32 s vs 36 s). At 10M it fell apart: 31 s for the first million, then 42 s, then 263 s for the third. The primary key on random game IDs stopped fitting in memory, so nearly every insert hit the disk. Dropping all keys and indexes on games and game_player, loading, then rebuilding them fixed it:

| Step | Time |
|---|---|
| Load 10M games | 304 s |
| Rebuild keys and foreign keys | 79 s |
| Rebuild other indexes | 28 s |
| Check every game has two players | 40 s (no problems) |
| Total | about 7.7 min |

9,973,874 games loaded, 26,126 rejected for having no moves.

## What the data looks like

| | |
|---|---|
| Top time controls | 60+0 28%, 180+0 19%, 300+0 13%, 600+0 10%, 180+2 9% |
| By speed | blitz 47%, bullet 37%, rapid 15%, ultrabullet 1%, classical 0.6% |
| Games per player | median 6, 99th percentile 108, max 2,268 (maia1, a bot) |

## How we measured

Each query ran once to warm up, then 7 more times with `EXPLAIN (ANALYZE, BUFFERS)`. We report the median. `results/<variant>/summary.json` has the median, min, max, pages touched and which index was used. The other JSON files are the raw EXPLAIN output. These are warm cache numbers only.

| Query | What it does |
|---|---|
| Q1a | maia1 as white, 1 to 15 Jan, one opening, 300+3, newest 50 |
| Q1b | A player with 108 games, as white, 1 to 15 Jan, 120+1, newest 50 |
| Q1c | maia1 as black, newest 50 |
| Q2a / Q2b | Newest 50 games at 60+0 / 480+3 |
| Q3a | 600+5 on 15 Jan, first 50 |
| Q3b | Count of 600+5 games, 1 to 15 Jan |
| Q4a / Q4b | Newest 50 bullet / classical |
| Q5 | Philidor Defense at 60+0, newest 50 |
| Q6a | Win/draw/loss counts for 600+5 |
| Q6b | Win/draw/loss counts for every time control |

## Index options we tried

| Variant | Index | Size |
|---|---|---|
| V0 | `(time_control_id)`, what 002 has now | 66 MB |
| V1 | `(time_control_id, played_at, game_id)` | 472 MB |
| V2 | V1, only ready games | 472 MB |
| V3 | V2 plus `INCLUDE (result)` | 476 MB |
| V4 | `game_player (player_id, color, game_id)` | 772 MB |

Median time in ms:

| Query | V0 | V1 | V2 | V3 |
|---|---|---|---|---|
| Q1a player multi-filter | 1.217 | 1.170 | 1.165 | 1.223 |
| Q2a newest 60+0 | 0.016 | 0.017 | 0.018 | 0.007 |
| Q2b newest 480+3 | 0.562 | 0.012 | 0.014 | 0.008 |
| Q3a 600+5 on one day | 0.204 | 0.013 | 0.014 | 0.009 |
| Q3b count 600+5 | 2,027.9 | 148.3 | 6.3 | 6.6 |
| Q4a newest bullet | 0.039 | 0.058 | 0.037 | 0.037 |
| Q4b newest classical | 1.545 | 2.282 | 1.461 | 1.484 |
| Q5 opening and control | 0.048 | 0.070 | 0.046 | 0.045 |
| Q6a results for 600+5 | 1,592.9 | 435.7 | 334.0 | 10.5 |
| Q6b results for all controls | 1,357.9 | 1,254.2 | 1,162.3 | 1,125.4 |

What changed at each step:

- **V1:** adding `played_at` means the index is already in date order, so "newest 50" stops after 50 entries without sorting. Counting still had to visit about 245k scattered rows in the table.
- **V2:** `import_state` only lives in the table, so even V1 had to check every row. Making the index ready-only means it doesn't, and the count goes from 148 ms to 6 ms.
- **V3:** adding `result` lets the win/draw/loss query run from the index alone (334 ms to 10 ms) for 4 MB more.
- **V4:** barely moved the player queries (1.22 to 0.91 ms, and Q1c got slightly slower). One player only has a few thousand games, so those queries are fast already. Passing this to Yuanwei for the player index task.
- **Speed categories:** bullet and blitz are so common that scanning by date finds 50 straight away, and classical still only takes 1.5 ms. We don't need a speed column.
- **Q6b** reads the whole table no matter what. If we want stats for every time control, a materialized view makes more sense.

## Cost on inserts

We inserted 100k copied rows and rolled back, 5 times each:

| Index | Median |
|---|---|
| No time control index | 26.2 s |
| V0 | 26.2 s |
| V3 | 39.9 s |

That's about 0.14 ms more per game. The importer takes about 6.8 ms per game, so roughly 2% slower imports. The runs were noisy (V3 ranged 31.7 to 59.8 s).

## What we went with

V3, in migration 003. It replaces the old index.

```sql
CREATE INDEX games_time_control_ready
    ON games (time_control_id, played_at, game_id)
    INCLUDE (result)
    WHERE import_state = 'ready';
DROP INDEX games_time_control_lookup;
```

Why:

- Counting by time control and date went from 2 s to 7 ms, and results for one time control from 1.6 s to 10 ms.
- Column order follows the usual B-tree rule: the exact-match column first, then the column we filter by range and sort on, then game_id so paging is stable.
- The app only ever shows ready games, so the partial index matches every search.
- Costs about 410 MB more at 10M games and about 2% on imports.

Downsides we're accepting:

- Deleting a row from `time_control` would have to scan games for the foreign key check. The app never does that.
- It doesn't help the player queries. Those use the player index and are already 1 to 2 ms.

The final run with 003 applied matches V3 (see `results/FINAL_003`). Not applied to chessmaster yet.

## Caveats

- 1 in 10 games means each player has about a tenth of their real games, so player queries would be around 10x slower on the full month. Time control proportions aren't affected.
- One laptop, warm cache, default settings.
- The bulk loader skips move checks and MongoDB.
