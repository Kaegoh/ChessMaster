# Position explorer: precomputed buckets against live counting

Measured 19 November 2026 on the 1M demo dataset in the local `chessmaster` databases (PostgreSQL migrations
001 to 015, MongoDB `explorer_buckets` built 18 November 2026, `explorer_pending` empty).
Script: `database/benchmarks/explorer_compare_bench.py`. Raw results: `explorer-compare.json`.

## Method

- Each request runs the `GET /api/explorer` route logic in process (`explorer.parse`, `explorer.tally`, the
  top game cards and `explorer.response`), without HTTP. Times are wall clock in milliseconds; the PostgreSQL and
  MongoDB parts come from the backend's own per-request timers (the Server-Timing values).
- **A, adopted:** a head document lookup decides the path. Positions reached by at least 1,000 games in their
  first 21 plies or final position (839 positions plus the all-games scope, 840 head documents) are counted from
  `explorer_buckets` with one aggregation; games reaching them after ply 21 are added live; the eight top rated
  games come from PostgreSQL (`game_rating_sums`). Rarer positions are counted live.
- **B, live only:** `explorer.tally(live=True)`, the path rare positions take, used for every position: games
  reaching the position are found through the MongoDB index `position_ply_lookup`, the next moves are read from
  their move arrays, and results, ratings and the filters are applied in PostgreSQL. It stops with 503 after 3 s
  or 50,000 games.
- Cases: six precomputed positions spanning the head document counts (1,000,000 to 9,974 games) under four
  filters each (none; blitz with average rating 2000 to 2399, which covers whole rating bands; blitz with 2050 to
  2350, which reads the two edge bands cell by cell; classical and analysed), and the positions before plies 8,
  16, 30 and 45 of one fixed long game (lowest dataset id with at least 90 plies, `000oH3ws`).
- One discarded run, then the median of three. Where both methods completed, their tallies (games, white wins,
  draws and black wins for the position and for every next move), scope count and top game list were compared.

## Results

| Position (games reaching it) | Filter | A adopted | B live only | Games after filter |
|---|---|---|---|---|
| Start (1,000,000) | none | 15.1 | 503 after 3.1 s | 1,000,000 |
| | blitz, 2000 to 2399 | 24.2 | 503 after 3.5 s | 63,587 |
| | blitz, 2050 to 2350 | 22.9 | 503 after 3.5 s | 45,200 |
| | classical, analysed | 148.5 | 503 after 3.1 s | 2,060 |
| 1. e4 (582,218) | none | 15.2 | 503 | 582,218 |
| | blitz, 2000 to 2399 | 25.5 | 503 | 33,140 |
| | blitz, 2050 to 2350 | 33.7 | 503 | 23,281 |
| | classical, analysed | 137.6 | 503 | 1,307 |
| 1. d4 d5 (102,907) | none | 11.2 | 503 | 102,907 |
| | blitz, 2000 to 2399 | 46.2 | 503 | 5,967 |
| | blitz, 2050 to 2350 | 38.3 | 503 | 4,177 |
| | classical, analysed | 42.0 | 503 | 257 |
| 1. e4 c6 (49,568) | none | 7.7 | 2,242.9 (1 of 3 runs 503) | 49,568 |
| | blitz, 2000 to 2399 | 46.2 | 1,454.2 | 3,820 |
| | blitz, 2050 to 2350 | 53.8 | 1,470.0 | 2,746 |
| | classical, analysed | 42.0 | 928.3 | 127 |
| 1. d4 d5 2. Bf4 (19,728) | none | 13.4 | 615.3 | 19,728 |
| | blitz, 2000 to 2399 | 319.8 | 1,043.5 | 775 |
| | blitz, 2050 to 2350 | 303.5 | 1,011.2 | 540 |
| | classical, analysed | 43.5 | 534.8 | 59 |
| 1. d4 d5 2. c4 c6 (9,974) | none | 10.2 | 314.5 | 9,974 |
| | blitz, 2000 to 2399 | 44.3 | 803.1 | 1,061 |
| | blitz, 2050 to 2350 | 44.6 | 808.7 | 737 |
| | classical, analysed | 43.0 | 308.9 | 29 |
| Game position before ply 8 (342, not precomputed) | none | 15.2 | 63.5 | 342 |
| Before ply 16, 30, 45 (1 game each) | none | 6.3 to 6.6 | 36.0 to 37.5 | 1 |

- **Agreement:** in all 16 cases where B completed, A and B returned identical tallies, scope counts and top
  game lists. Twelve of these are bucket cases; no game reaches any of the six benchmark positions after ply 21,
  so the late-game correction added nothing in them and is not tested by this benchmark. The four game positions
  take the live path in both methods, so they check only the scope count.
- **Precomputed positions:** A answered every case in 7.7 to 320 ms. B could not answer any position reached by
  more than about 50,000 games within its limits (12 of 24 precomputed cases returned 503 after 1.6 to 3.5 s),
  was at the limit for 1. e4 c6 (49,568 games; one of three runs timed out) and took 309 to 1,470 ms in the other 11 cases, 3.3 to 46 times slower than A (1. e4 c6 without a filter:
  1,053 and 2,243 ms in the two runs that finished).
- **Where A's time goes:** all MongoDB work (head lookup, bucket aggregation, late
  games and card documents) took 3 to 22 ms in every precomputed case. The slower A cases are the
  PostgreSQL top games query: it walks `game_rating_sums` from the highest rating until eight games match, so a
  narrow filter on a smaller position walks further (London with blitz and 2000 to 2399: 308 ms of 320 ms in
  PostgreSQL; start with classical and analysed: 135 of 149 ms).
- **Scope count in B:** before counting moves, B counts all ready games passing the filters in PostgreSQL,
  where A reads that figure from the scope buckets. In the 503 cases, which stopped before any move tally,
  this count alone took 55 to 85 ms without a rating filter and 455 to 515 ms with one, so part of each B time
  above is this count rather than move counting (for example about 460 ms of the 803 ms for the Slav with
  blitz and 2000 to 2399).
- **Rare positions:** A and B use the same live counting; B is 30 to 50 ms slower, mostly because of the
  scope count (before ply 8: PostgreSQL 37.1 against 8.2 ms, MongoDB 22.0 against 4.9 ms).
- **Storage:** `explorer_buckets` holds 20,785 documents, 500 MB uncompressed and 106 MB on disk, with a 0.4 MB
  `_id` index. The build on 18 November recorded 20,777 documents and 71 MB on disk (database/importer/README.md);
  uploads, edits and deletes since then update bucket documents in place and can add new ones, which likely
  explains the difference. The report uses this run's figures.

## Interpretation

- Live counting from `game_moves` scales with the number of games reaching a position, so it cannot serve the
  positions users open most (the start and the first moves; the 1. d4 d5 timeouts at 1.6 to 2.4 s hit the
  50,000 game cap rather than the 3 s limit). Precomputing counts for the 839 positions reached
  by at least 1,000 games keeps every measured request at or under about 320 ms for 106 MB on disk, and the
  exact agreement in the 12 bucket cases shows the buckets give the same counts as counting live (the late-game
  correction was not exercised).
- The remaining cost is in the top games list, not in the counts; a further step would be to store a few top
  games per bucket, not measured here.

## Limitations

- Warm runs only, one machine (Table A2 of the report); the operating system cache was not cleared.
- Requests ran one at a time in process; HTTP, JSON encoding and concurrency are not included.
- B for the 12 timed-out cases measures the time to the 503, not the time a full live count would take.
- The bucket build time (`build_explorer.py`) and the per-upload bucket update cost (about 10 ms per game,
  backend/README.md) were not remeasured in this run.
