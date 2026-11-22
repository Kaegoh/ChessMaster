# Explorer speed on 1M games (19 Nov 2026)

Script `../explorer_bench.py`, raw data `explorer.json`. Task: "Test the explorer's speed on 1M games".

## What was measured

`GET /api/explorer` through the running backend, for 21 positions x 7 filter combinations (147 cases):

- 12 positions served from the precomputed MongoDB collection `explorer_buckets` (bucket path), from the
  start position (1,000,000 games) down to positions just over the 1,000-game threshold.
- 9 positions counted live from MongoDB `game_moves` and PostgreSQL (live path), from 994 games down to
  1 game and a position no game reaches, including two positions at 22 and 24 plies.
- Filters: none; average rating 2000 to 2500; bullet; classical; analysed; classical + analysed;
  blitz + 2000 to 2500 + analysed.

Each case: 2 warm-up requests, then 20 timed requests, one after another on one keep-alive connection.
End-to-end time is measured in the script from sending the request to reading the whole body. PostgreSQL and
MongoDB times are the `pg` and `mongo` values of the response's `Server-Timing` header. p95 is the
nearest-rank value (19th fastest of 20). The path is read from `explorer_buckets` (head document present or
not), not assumed.

Two further sections: the same counts with the buckets bypassed (section 3), and a correctness check
against a count written independently in the script (section 4).

## Environment

| | |
|---|---|
| Machine | Apple M4, 10 cores, 24 GB RAM, macOS 26.2; backend, both databases and the client on the same machine |
| PostgreSQL | 18.7 (Homebrew) |
| MongoDB | 9.0.4 as reported by the server |
| Backend | uvicorn, one process, Python 3.13.12, http://127.0.0.1:8000 |
| PostgreSQL rows | games 1,000,000 (all ready), game_positions 1,000,000, game_rating_sums 1,000,000, explorer_pending 0 |
| MongoDB documents | game_moves 1,000,000 (14.1 GB data, position index 4.5 GB); explorer_buckets 21,052 (500 MB data), 839 precomputed positions |
| Run | started 2026-11-19 13:52 UTC, 28 minutes in total |

## 1. Results through the API

Median end-to-end time in ms. Every one of the 2,940 timed requests returned 200; there was no 503.
Games is the unfiltered count at the position.

| Position (games) | Path | None | 2000-2500 | Bullet | Classical | Analysed | Classical + analysed | Blitz + 2000-2500 + analysed |
|---|---|---|---|---|---|---|---|---|
| Start position (1,000,000) | bucket | 20 | 19 | 21 | 27 | 17 | 101 | 29 |
| After 1. e4 (582,218) | bucket | 13 | 17 | 23 | 484 | 26 | 117 | 27 |
| After 1. d4 (251,096) | bucket | 22 | 20 | 36 | 455 | 27 | 116 | 89 |
| 1. e4 e5 (229,698) | bucket | 25 | 19 | 34 | 482 | 28 | 202 | 101 |
| 1. e4 e5 2. Nf3 Nc6 (89,981) | bucket | 21 | 20 | 59 | 221 | 25 | 53 | 111 |
| After 1. Nf3 (36,313) | bucket | 20 | 19 | 32 | 179 | 14 | 47 | 127 |
| QGD 3. Nc3 Nf6, 6 plies (7,270) | bucket | 12 | 14 | 36 | 54 | 192 | 79 | 30 |
| Open Sicilian 5. Nc3, 9 plies (4,343) | bucket | 16 | 26 | 31 | 55 | 157 | 48 | 29 |
| 1. e4 e5 2. Qf3, 3 plies (2,757) | bucket | 346 | 339 | 25 | 30 | 1,625 | 19 | 12 |
| Najdorf 5... a6, 10 plies (2,684) | bucket | 16 | 23 | 28 | 33 | 251 | 33 | 30 |
| Accelerated Dragon 6. Be3, 11 plies (1,123) | bucket | 31 | 33 | 28 | 29 | 30 | 28 | 29 |
| QGD 4. Bg5 Be7, 8 plies (1,114) | bucket | 76 | 59 | 18 | 28 | 30 | 25 | 27 |
| 1. Nf3 b6 (994) | live | 99 | 115 | 87 | 79 | 77 | 76 | 85 |
| Giuoco Piano 7. Nc3, 13 plies (390) | live | 57 | 62 | 58 | 50 | 54 | 49 | 51 |
| Ruy Lopez 5... Be7, 10 plies (313) | live | 53 | 61 | 53 | 51 | 51 | 49 | 54 |
| Ruy Lopez closed 8... O-O, 16 plies (103) | live | 31 | 36 | 32 | 20 | 32 | 24 | 36 |
| 1. e4 e5 2. Ke2 (38) | live | 25 | 23 | 23 | 16 | 25 | 10 | 16 |
| Ruy Lopez Chigorin 11... Qc7, 22 plies (20) | live | 16 | 21 | 15 | 19 | 24 | 19 | 23 |
| King's Indian Mar del Plata, 24 plies (3) | live | 17 | 21 | 17 | 11 | 11 | 11 | 13 |
| 1. e4 e5 2. Ke2 Ke7 (1) | live | 9 | 6 | 9 | 5 | 5 | 5 | 7 |
| Never reached (0) | live | 5 | 6 | 6 | 6 | 5 | 5 | 7 |

Per path, over all its cases:

| Path | Cases | Median of all timed requests | p95 of all timed requests | Slowest case (median / p95 / max) |
|---|---|---|---|---|
| Bucket | 84 | 30 ms | 441 ms | 1. e4 e5 2. Qf3 + analysed: 1,625 / 2,009 / 2,021 ms |
| Live | 63 | 23 ms | 85 ms | 1. Nf3 b6 + 2000-2500: 115 / 125 / 126 ms |

The eight slowest cases (ms):

| Case (games matching the filter) | Median | p95 | Max | PostgreSQL | MongoDB |
|---|---|---|---|---|---|
| 1. e4 e5 2. Qf3 + analysed (207) | 1,625 | 2,009 | 2,021 | 1,606 | 6 |
| After 1. e4 + classical (3,885) | 484 | 635 | 698 | 471 | 11 |
| 1. e4 e5 + classical (2,093) | 482 | 513 | 518 | 462 | 12 |
| After 1. d4 + classical (1,384) | 455 | 469 | 496 | 437 | 12 |
| 1. e4 e5 2. Qf3, no filter (2,757) | 346 | 441 | 578 | 333 | 8 |
| 1. e4 e5 2. Qf3 + 2000-2500 (31) | 339 | 501 | 513 | 333 | 5 |
| Najdorf + analysed (404) | 251 | 270 | 273 | 232 | 10 |
| 1. e4 e5 2. Nf3 Nc6 + classical (926) | 221 | 232 | 235 | 203 | 9 |

HTTP and JSON overhead (end-to-end minus the server's own handler time) had a median of 1.2 ms. The first
of the two warm-up requests was at most 2,000 ms (1. e4 e5 2. Qf3 + analysed) and 911 ms (after 1. e4 +
classical); in all other cases it was under 550 ms. These are first requests of a case on an already running
system, not a cold start of the databases.

## 2. Findings

1. With no filter or a rating filter, 10 of the 12 precomputed positions take 12 to 33 ms (median), whether
   the position has 1,000,000 games or 1,123; the two exceptions (59 to 346 ms) are covered in finding 3.
   Reading the buckets costs 3 to 12 ms of MongoDB time in every bucket case; it does not grow with the
   number of games.
2. The live path costs 5 to 115 ms and grows with the number of games at the position: 5 ms for no games,
   16 ms for 20 games, about 55 ms for 300 to 400 games, 99 ms for 994 games. Filters change it little.
   Positions beyond the 21 stored plies (22 and 24 plies) answered in 11 to 24 ms.
3. The slow requests are all on the bucket path and all in PostgreSQL, not in the counting. In the eight
   slowest cases MongoDB took 5 to 12 ms and PostgreSQL 203 to 1,606 ms. A separate timing of the top games
   query alone (`explorer._top_games`, 5 runs, not in the JSON) gave the same time as the whole count for these
   cases, so the cost is finding the 8 highest rated games, which walks `game_rating_sums` from the top
   rating down until 8 games match the position and filters. It is slow when few high rated games match:
   classical games on the largest positions (455 to 484 ms), and positions played mostly at low ratings.
4. The slowest case found is outside the README's range of "up to about 400 ms": 1. e4 e5 2. Qf3 with the
   analysed filter, 1,625 ms median and 2,021 ms maximum, for a position with 2,757 games. The same position
   takes 346 ms with no filter. The README's stated slowest case (classical + analysed on the largest
   positions) measured 101 to 202 ms; classical alone was slower at 455 to 484 ms. No request timed out, but
   the top games query has no time limit, so its worst case is not bounded by the 3 s live limit.
5. The buckets are what make large positions answerable at all (section 3): without them the start position
   and 1. e4 fail with 503 after 3 s, 1. e4 e5 2. Nf3 Nc6 fails after about 1.4 s, and 1. Nf3 (36,313 games)
   takes about 1 s instead of 5 ms.

## 3. The same positions with the buckets bypassed

`explorer.tally` called in the benchmark process, with no HTTP and no game cards, 2 warm-ups and 20 runs each. Median
ms of the whole call (counts plus top game ids).

- Buckets: as the endpoint serves it.
- Live position: the position is counted live; the all-games scope count still comes from the buckets, as it
  does for any rare position. Done by replacing `explorer._heads` in the benchmark process only; no
  application file was changed.
- No buckets: `tally(live=True)`, the switch the tests use. The state before the buckets are built, so
  `scopeGames` is also counted in SQL.

| Position + filter (games) | Buckets | Live position | No buckets |
|---|---|---|---|
| Start position (1,000,000) | 7 | 503 after 3,019 | 503 after 3,102 |
| Start position + 2000-2500 (174,899) | 5 | 503 after 3,048 | 503 after 3,384 |
| Start position + classical + analysed (2,060) | 121 | 503 after 3,050 | 503 after 3,118 |
| After 1. e4 (582,218) | 6 | 503 after 3,038 | 503 after 3,116 |
| 1. e4 e5 2. Nf3 Nc6 (89,981) | 4 | 503 after 1,423 | 503 after 1,599 |
| After 1. Nf3 (36,313) | 5 | 979 | 1,069 |
| After 1. Nf3 + 2000-2500 (10,873) | 7 | 1,178 | 1,741 |
| After 1. Nf3 + classical + analysed (68) | 60 | 969 | 992 |
| QGD 6 plies (7,270) | 9 | 323 | 347 |
| QGD 6 plies + 2000-2500 (1,974) | 8 | 335 | 825 |
| Open Sicilian 9 plies (4,343) | 8 | 188 | 154 |
| Open Sicilian 9 plies + 2000-2500 (1,868) | 9 | 216 | 700 |
| Najdorf 10 plies (2,684) | 13 | 132 | 174 |
| Najdorf + 2000-2500 (1,163) | 15 | 139 | 638 |
| Accelerated Dragon 11 plies (1,123) | 19 | 87 | 103 |
| Accelerated Dragon + 2000-2500 (453) | 22 | 88 | 529 |

All 24 cases (8 positions x 3 filters) are in `explorer.json`. The 503 is `query_timeout`: the MongoDB step
reached 3 s (start position, 1. e4) or passed 50,000 games (1. e4 e5 2. Nf3 Nc6). A filter does not help the
live count, because the games at the position are collected from MongoDB before the filter is applied in
PostgreSQL. With no buckets, a rating filter adds 350 to 500 ms for counting `scopeGames` in SQL. In all 15
cases where the live count finished, scope, counts per move and top games were identical to the bucket
result (the comparison used in `backend/tests/test_explorer_db.py`).

## 4. Correctness

For 8 positions x 4 filters (6 bucket positions, 2 live), the API response was compared with a reference
written in the script, sharing no code with the explorer: every game that plays a move from the position at
any ply (MongoDB `game_moves`, no time limit) plus every game holding it in PostgreSQL `game_positions`,
counted in PostgreSQL with the filter conditions written out again. Compared: games, white wins, draws and
black wins at the position; `scopeGames`; games per next move. All 32 cases agreed on all three, including
the start position (1,000,000 games, 20 moves) and 1. e4 (582,218). Collecting the reference took 34 s for
the start position and 22 s for 1. e4.

## Limitations

- One machine, one client, requests one at a time. No concurrent load was tested, and the backend runs as a
  single process, so times under several simultaneous users are not known.
- Warm measurements only. The databases had been running and nothing was restarted or flushed, so cold-cache
  times are not measured; `first_request_ms` in the JSON is the first request of each case on a warm system.
- 21 hand-picked positions out of 839 precomputed ones and an unbounded number of rare ones. The slowest
  position was found by a one-off scan of the precomputed positions with no filter before the benchmark; a
  slower position and filter combination may exist. The scan itself is not part of the script.
- No precomputed position is deeper than 11 plies on this dataset, so "near the 21-ply limit" could not be
  tested on the bucket path; the deepest bucket (11 plies) and live positions at 16, 22 and 24 plies were
  used instead.
- No live position on this dataset comes near the 3 s limit through the API (the largest has 994 games), so
  the 503 was only observed with the buckets bypassed.
- Section 3 excludes HTTP and building the 8 game cards, so its numbers are slightly lower than section 1
  for the same case and are only comparable with each other.
- Other work was going on on the machine during the run (the backend was in use by another person), which
  may explain some of the spread between median and maximum.
- `backend_reconnects` is 4 in the JSON. No timed case was repeated (the script repeats and reports a case
  whose connection drops), so the reconnects fell in the correctness section, after the client connection
  had been idle; the likely cause is the server closing an idle keep-alive connection, but this was not
  confirmed.
- The attribution of slow cases to the top games query rests on the Server-Timing split plus a one-off
  timing of that function; query plans (EXPLAIN) were not collected.

## How to reproduce

With PostgreSQL, MongoDB and the backend running on the 1M set (see `backend/README.md`), from `backend/`:

```
.venv/bin/python ../database/benchmarks/explorer_bench.py           # full run, about 28 minutes, writes explorer.json
.venv/bin/python ../database/benchmarks/explorer_bench.py smoke     # a few cases, 3 runs, saves nothing
```

Options: `--base-url`, `--runs`, `--warmups`, `--skip-direct`, `--skip-checks`. Connection settings are read
from `backend/.env`. The script only reads: GET requests, SELECT, and MongoDB find and aggregate; its
PostgreSQL session is set read-only.
