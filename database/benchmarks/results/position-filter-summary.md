# Position (fen) filter: designs compared (18 Nov 2026)

Script `../position_filter_bench.py`, raw data and plans `position-filter.json`. 1M demo set, real tables in a
scratch schema, temporary MongoDB index, all dropped afterwards. A position is the stored four-field key
(en passant only when legal); PostgreSQL designs store a 64-bit blake2b hash of it. Every game passes through
67,570,842 positions in total (including each game's final position), 67,379,081 distinct within their game.

## Designs

- A, no new storage: MongoDB position index; up to 20,000 ids collected within 1 s are handed to PostgreSQL,
  otherwise PostgreSQL candidates are checked against MongoDB in chunks (5 s limit), decided once per search.
- B: PostgreSQL hashes of every position of every game, GIN.
- C: PostgreSQL hashes of the positions after plies 0 to 20 plus the final position, GIN; positions reached
  only after ply 20 come from MongoDB, which needs an index on (moves.position_before, moves.ply).

## Storage and build

| Design | PostgreSQL | MongoDB | Build |
|---|---|---|---|
| A | none | existing position_before_lookup, 4.5 GB | none |
| B | 3.85 GB (heap 628 MB, GIN 3.18 GB) | unchanged | 188 s pass, GIN 79 s |
| C | 896 MB (heap 245 MB, GIN 611 MB) | (position_before, ply) index 2.5 GB fresh, 72.5 s | 188 s pass, GIN 16 s |

The existing single-field position index is 4.5 GB because it was built incrementally during import; the
compound index built fresh is 2.5 GB and serves every query the old one serves.

## Searches (ms; total checked against a reference of every matching game)

| Position + filters (total) | A live / exact / page | B live / exact / page | C live / exact / page |
|---|---|---|---|
| start position (1,000,000) | 107 / wrong (298,662) / 2.7 | 5.4 / 191 / 5.4 | 28 / 929 / 3.7 |
| after 1. e4 (582,218) | 195 / wrong (169,043) / 4.9 | 16 / 183 / 8.2 | 41 / 929 / 5.0 |
| Sicilian 2. Nf3 + blitz + 2000+, top rated (6,772) | wrong (4,784) / wrong / 56 | 2,236 / 1,876 / 94 | 545 / 573 / 10 |
| Italian + bullet (9,162) | wrong (3,063) / wrong / 6.1 | 72 / 57 / 11 | 52 / 52 / 23 |
| QGD by transposition + rapid, top rated (413) | 28 / 25, misses 1 / 28 | 6.4 / 5.8 / 8.7 | 15 / 12 / 56 |
| Najdorf (2,684) | 6.6 / 6.9, misses 1 / 5.1 | 3.5 / 3.0 / 3.5 | 98 / 98 / 29 |
| after 1. e4 + player maia1 (135) | 4.7 / 5.1 / 4.5 | 0.6 / 0.5 / 23 | 1.8 / 1.2 / 16 |
| real game after 16 / 40 plies (3 / 1) | 0.2 / 0.2 / 0.4 | 1.8 to 5.1 / 1.9 to 3.5 / 0.7 | 71 to 73 / 70 to 73 / 1.1 to 1.4 |
| real game, final position (1) | wrong (0) | 1.7 / 1.9 / 0.4 | 72 / 72 / 1.0 |
| never reached (0) | 0.1 / 0.1 / 0.3 | 1.6 / 1.8 / 0.5 | 60 / 60 / 1.0 |

The start position row's reference was built from final positions only (a shortcut in the reference, not
in the designs); B and C's 1,000,000 is correct, as every game passes through the start.

## Findings

- A gives wrong counts for broad positions with metadata filters (as for move filters) and misses games that
  only end in the position: MongoDB stores the position before each move, not the final position
  (1,295 games end right after 1. e4).
- B is exact but costs 3.85 GB, more than half of it a GIN index over about 67M mostly unique positions, and
  its broad combined count was 2.2 s.
- C is exact everywhere at 896 MB. Its constant 60 to 98 ms on rare positions and 929 ms exact totals on very
  broad ones come from the `OR game_id = ANY(late ids)` condition, which stops PostgreSQL using the GIN
  bitmap; the late id list was empty in every case, so dropping the condition when it is empty is expected to
  remove that cost (not yet measured).

## Round 2: design C, 12 against 20 early plies (18 Nov 2026)

Script `../position_filter_c_bench.py`, raw data and plans `position-filter-c.json`. Same 1M set and cases.
Changes from round 1: the `OR game_id = ANY(late ids)` condition is added only when MongoDB returns late games;
the late lookup uses `ply >= N + 2` on the (position_before, ply) index; the start position reference is the
base filters alone (every game passes through it). Every total and first page agreed with the reference.

| Early plies | PostgreSQL | GIN | GIN build |
|---|---|---|---|
| 12 | 448 MB | 227 MB | 7.2 s |
| 20 | 896 MB | 611 MB | 16.9 s |

| Position + filters (total) | N12 late games, live / exact / page | N20 late games, live / exact / page |
|---|---|---|
| start position (1,000,000) | 0, 5.4 / 169 / 9.0 | 0, 11 / 145 / 3.9 |
| after 1. e4 (582,218) | 0, 89 / 117 / 4.5 | 0, 32 / 127 / 5.6 |
| Sicilian 2. Nf3 + blitz + 2000+, top rated (6,772) | 0, 106 / 105 / 74 | 0, 121 / 110 / 78 |
| Italian + bullet (9,162) | 0, 45 / 51 / 6.3 | 0, 47 / 43 / 6.6 |
| QGD by transposition + rapid, top rated (413) | 0, 7.1 / 6.2 / 9.7 | 0, 6.3 / 6.0 / 10 |
| Najdorf, 10 plies (2,684) | 4, 138 / 142 / 5.2 | 0, 4.1 / 3.7 / 4.5 |
| Najdorf English attack, 14 plies (132) | 132, 82 / 81 / 3.6 | 0, 0.8 / 2.6 / 1.1 |
| Ruy Lopez closed, 16 plies (103) | 103, 87 / 87 / 2.6 | 0, 0.8 / 2.7 / 0.9 |
| after 1. e4 + player maia1 (135) | 0, 0.8 / 0.7 / 15 | 0, 1.4 / 1.1 / 16 |
| real game after 16 plies (3) | 3, 86 / 85 / 1.2 | 0, 0.7 / 2.8 / 1.1 |
| real game after 40 plies (1) | 1, 70 / 70 / 1.4 | 1, 70 / 69 / 0.6 |
| real game, final position (1) | 0, 0.7 / 2.5 / 1.1 | 0, 0.8 / 2.5 / 1.1 |
| never reached (0) | 0, 0.8 / 2.6 / 1.1 | 0, 0.8 / 2.5 / 1.0 |

The MongoDB late lookup took 0.5 to 4.4 ms in every case.

Findings:

- Dropping the OR condition when the late list is empty removed round 1's cost: broad exact totals fell from
  929 ms to 145 ms, and rare positions from 60 to 98 ms to about 3 ms.
- With 12 plies, common openings of 10 to 16 plies fall partly or wholly into MongoDB, and the OR condition
  returns at 70 to 140 ms. With 20 plies, only genuinely late positions do (one case, 70 ms).
- The remaining 70 ms is the OR form; it is avoided in the build by putting the late ids into the same GIN
  id list when the total is at most 20,000 (below).
- 20 plies chosen: 448 MB more PostgreSQL storage buys exact, fast results for the opening depth people
  usually search.

## Adopted (18 Nov 2026, to be confirmed by the group)

Design C with 20 early plies: PostgreSQL migration 007 (`game_positions`) and MongoDB migration 002
(`position_ply_lookup` replaces `position_before_lookup`). Query rule: no late games, plain EXISTS
condition (GIN-first for pages at most 20,000 matches); late games and at most 20,000 matches in total,
one id list `ARRAY(GIN matches) || late ids`; otherwise the OR form. More than 20,000 late games, or a late
lookup over 1 s, returns 503 (none in the 1M set came near).

On the real tables (1M, `position-filter-api.json`, through the API: first page plus exact total):
backfill 344 s with no ready game missing a row; table 847 MB (heap 234 MB, GIN 583 MB after REINDEX,
510 MB as left by the backfill); MongoDB index swap 74 s, new index 2.5 GB (old 4.5 GB). Warm requests:
start position 308 ms, after 1. e4 144 ms, Sicilian + blitz + 2000+ 199 ms (1,371 ms on the first, cold
request), Italian + bullet 60 ms, QGD + rapid 29 ms, Najdorf 20 ms, English attack 13 ms, positions after
30 and 45 plies of a real game (found only in MongoDB) 6 to 7 ms. Counts 3 to 310 ms.
