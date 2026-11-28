# Explorer speed on 1M games, local rerun (19 to 20 Nov 2026)

Same script and cases as `explorer-summary.md` (`../explorer_bench.py`, unchanged), rerun on the machine and software
versions recorded in the report (Appendix A), after the schema update. Raw data: `explorer-local.json`.
`explorer.json` and `explorer-summary.md` remain the earlier run on an Apple M4 with PostgreSQL 18.7 and MongoDB 9.0.4.

## Environment

| | |
|---|---|
| Machine | Apple M5, 10 cores, 16 GB RAM, Darwin 25.6.0 arm64 (macOS 26.6); backend, databases and client on one machine |
| PostgreSQL | 18.6 (Homebrew) |
| MongoDB | 8.0.32 |
| Backend | http://127.0.0.1:8000 (uvicorn, one process), client on the same machine, Python 3.12.16 |
| Data | games 1,000,000 ready, explorer_pending 0; game_moves 1,000,000; explorer_buckets 20,785 (839 precomputed positions) |
| Run | started 2026-11-19T16:00:09+00:00, 29 minutes; the client reconnected 3 times and repeated those cases so every timed run is warm |

## 1. Results through the API

Median end-to-end ms over 20 timed requests per case. 2,940 timed requests, 0 cases with a non-200 status.

| Position (games) | Path | none | rating 2000-2500 | bullet | classical | analysed | classical + analysed | blitz + 2000-2500 + analysed |
|---|---|---|---|---|---|---|---|---|
| start position (1,000,000) | bucket | 20 | 24 | 30 | 32 | 15 | 133 | 31 |
| after 1. e4 (582,218) | bucket | 29 | 25 | 39 | 923 | 26 | 210 | 32 |
| after 1. d4 (251,096) | bucket | 28 | 25 | 37 | 922 | 25 | 202 | 133 |
| 1. e4 e5 (229,698) | bucket | 22 | 24 | 36 | 930 | 23 | 357 | 129 |
| 1. e4 e5 2. Nf3 Nc6 (89,981) | bucket | 17 | 20 | 70 | 343 | 25 | 69 | 129 |
| after 1. Nf3 (36,313) | bucket | 27 | 24 | 35 | 259 | 24 | 70 | 130 |
| QGD 3. Nc3 Nf6 (6 plies) (7,270) | bucket | 21 | 27 | 36 | 58 | 200 | 76 | 36 |
| Open Sicilian 5. Nc3 (9 plies) (4,343) | bucket | 10 | 23 | 50 | 50 | 169 | 51 | 24 |
| 1. e4 e5 2. Qf3 (3 plies, low rated) (2,757) | bucket | 257 | 356 | 49 | 48 | 1,718 | 44 | 12 |
| Najdorf 5... a6 (10 plies) (2,684) | bucket | 25 | 27 | 38 | 48 | 274 | 49 | 35 |
| Accelerated Dragon 6. Be3 (11 plies, deepest bucket) (1,123) | bucket | 25 | 17 | 19 | 24 | 28 | 24 | 23 |
| QGD 4. Bg5 Be7 (8 plies) (1,114) | bucket | 78 | 7 | 14 | 12 | 17 | 24 | 12 |
| 1. Nf3 b6 (just under the threshold) (994) | live | 69 | 81 | 76 | 68 | 71 | 32 | 34 |
| Giuoco Piano 7. Nc3 (13 plies) (390) | live | 27 | 36 | 51 | 46 | 46 | 30 | 48 |
| Ruy Lopez 5... Be7 (10 plies) (313) | live | 50 | 53 | 49 | 44 | 44 | 45 | 50 |
| Ruy Lopez closed 8... O-O (16 plies) (103) | live | 30 | 30 | 30 | 21 | 30 | 18 | 21 |
| 1. e4 e5 2. Ke2 (3 plies) (38) | live | 13 | 11 | 13 | 7 | 14 | 8 | 9 |
| Ruy Lopez Chigorin 11... Qc7 (22 plies) (20) | live | 21 | 23 | 20 | 18 | 21 | 18 | 21 |
| King's Indian Mar del Plata 12... g5 (24 plies) (3) | live | 18 | 18 | 15 | 10 | 9 | 8 | 11 |
| 1. e4 e5 2. Ke2 Ke7 (4 plies) (1) | live | 15 | 10 | 9 | 5 | 4 | 4 | 10 |
| never reached (1. h4 a5 ... 4. hxg7 axb2) (0) | live | 8 | 10 | 9 | 9 | 9 | 10 | 10 |

| Path | Cases | Median of all timed requests | p95 of all timed requests | Slowest case (median / p95 / max) |
|---|---|---|---|---|
| bucket | 84 | 32 ms | 392 ms | 1. e4 e5 2. Qf3 (3 plies, low rated) + analysed: 1,718 / 1,770 / 1,800 ms |
| live | 63 | 19 ms | 68 ms | 1. Nf3 b6 (just under the threshold) + rating 2000-2500: 81 / 89 / 90 ms |

Slowest eight cases (ms, medians):

| Case | End to end | PostgreSQL | MongoDB |
|---|---|---|---|
| 1. e4 e5 2. Qf3 (3 plies, low rated) + analysed | 1,718 | 1,705 | 6 |
| 1. e4 e5 + classical | 930 | 913 | 10 |
| after 1. e4 + classical | 923 | 905 | 11 |
| after 1. d4 + classical | 922 | 905 | 10 |
| 1. e4 e5 + classical + analysed | 357 | 341 | 9 |
| 1. e4 e5 2. Qf3 (3 plies, low rated) + rating 2000-2500 | 356 | 344 | 4 |
| 1. e4 e5 2. Nf3 Nc6 + classical | 343 | 329 | 8 |
| Najdorf 5... a6 (10 plies) + analysed | 274 | 261 | 6 |

In every slow case the time is in PostgreSQL (the top rated games query; finding 3 of `explorer-summary.md`) under a selective
filter); MongoDB stays under 12 ms at the median.

## 2. The same positions with the buckets bypassed

`explorer.tally` in process, median ms. 503 is the 3 s or 50,000-game limit.

| Position + filter (games) | Buckets | Live position | No buckets |
|---|---|---|---|
| start position + none (1,000,000) | 6 | 503 after 3,044 | 503 after 3,101 |
| start position + rating 2000-2500 (174,899) | 4 | 503 after 3,036 | 503 after 3,406 |
| start position + classical + analysed (2,060) | 171 | 503 after 3,031 | 503 after 3,098 |
| after 1. e4 + none (582,218) | 4 | 503 after 3,023 | 503 after 3,094 |
| after 1. e4 + rating 2000-2500 (84,264) | 4 | 503 after 3,031 | 503 after 3,390 |
| after 1. e4 + classical + analysed (1,307) | 198 | 503 after 3,034 | 503 after 3,090 |
| 1. e4 e5 2. Nf3 Nc6 + none (89,981) | 4 | 503 after 1,665 | 503 after 1,505 |
| 1. e4 e5 2. Nf3 Nc6 + rating 2000-2500 (7,633) | 2 | 503 after 1,422 | 503 after 1,873 |
| 1. e4 e5 2. Nf3 Nc6 + classical + analysed (305) | 58 | 503 after 1,428 | 503 after 1,486 |
| after 1. Nf3 + none (36,313) | 3 | 980 | 1,056 |
| after 1. Nf3 + rating 2000-2500 (10,873) | 7 | 1,112 | 1,518 |
| after 1. Nf3 + classical + analysed (68) | 60 | 927 | 990 |
| QGD 3. Nc3 Nf6 (6 plies) + none (7,270) | 8 | 268 | 365 |
| QGD 3. Nc3 Nf6 (6 plies) + rating 2000-2500 (1,974) | 7 | 320 | 726 |
| QGD 3. Nc3 Nf6 (6 plies) + classical + analysed (14) | 65 | 210 | 290 |
| Open Sicilian 5. Nc3 (9 plies) + none (4,343) | 3 | 168 | 234 |
| Open Sicilian 5. Nc3 (9 plies) + rating 2000-2500 (1,868) | 9 | 208 | 592 |
| Open Sicilian 5. Nc3 (9 plies) + classical + analysed (17) | 41 | 137 | 190 |
| Najdorf 5... a6 (10 plies) + none (2,684) | 3 | 134 | 187 |
| Najdorf 5... a6 (10 plies) + rating 2000-2500 (1,163) | 12 | 128 | 495 |
| Najdorf 5... a6 (10 plies) + classical + analysed (8) | 38 | 98 | 131 |
| Accelerated Dragon 6. Be3 (11 plies, deepest bucket) + none (1,123) | 16 | 63 | 106 |
| Accelerated Dragon 6. Be3 (11 plies, deepest bucket) + rating 2000-2500 (453) | 6 | 75 | 417 |
| Accelerated Dragon 6. Be3 (11 plies, deepest bucket) + classical + analysed (6) | 6 | 54 | 84 |

Where the bypassed count finished (30 runs), scope, counts per move and top games matched the bucket result in 30 of 30.

## 3. Correctness

32 of 32 cases agreed with the independent reference count on position counts, scope and games per next move.

## Limitations

As in `explorer-summary.md`: one client, requests one at a time, warm caches only, 21 hand-picked positions.
