# Move filters: methods compared (18 Nov 2026)

Evidence for the report sections on indexing, query optimisation, SQL versus NoSQL and scalability.

## Setup

- 1M demo dataset only (local chessmaster): 1,000,000 games; MongoDB game_moves 14.1 GB uncompressed
  (5.1 GB on disk), average 14 KB per document, 66.6 plies per game (66,570,842 moves), all from the standard start.
  WiredTiger cache 8.05 GB on a 16 GB Mac. Existing MongoDB indexes: position_before_lookup 4.5 GB,
  turn_move_lookup (move_number, color, uci) 991 MB.
- Times in ms. Operations under 5 s: median of 3 warm runs after a discarded first run. Slower ones:
  the second of two runs. Raw data and plans: `move-filters.json`; script: `../move_filter_bench.py`
  (sections turn, line, sanindex, derived, combo, encoding, designs); round 2: `../move_tokens_bench.py`.
- Every method in a comparison returned identical counts (and, for combined searches, identical
  pages); the script checks this for each case.
- Stored SAN never carries `+` or `#` (no stored move ends in either), so input is normalised the same way.

## 1. Turn filter ("Black's 3rd move is Nf6")

Exact count:

| Case (matches) | SAN $elemMatch (current) | UCI candidates | Positional path | SAN index (temporary) | PostgreSQL integer tokens, GIN |
|---|---|---|---|---|---|
| 3... Nf6 (134,255) | 103,939 | 6,549 | 22,462 | 6,568 | 27.3 |
| 1. e4 (582,218) | 54,271 | 19,364 | 23,294 | 20,559 | 53.7 |
| 5. O-O (45,467) | 100,487 | 69.3 | 25,815 | 149.3 | 21.9 |
| 6. Bb5 (19,740) | 107,014 | 31.7 | 24,803 | 23.7 | 16.8 |
| 2... Ke7 (129) | 98,276 | 15.1 | 24,938 | 0.4 | 0.2 |
| 20. Rxe8 (2,177) | 99,198 | 10.2 | 23,995 | 4.7 | beyond 20 plies |

- Current form: the index holds UCI but the query gives SAN, so only move number and colour bound
  the scan: about 1,000,000 index keys and documents examined for every case, even 129 matches.
- UCI candidates: the SAN is translated into every UCI move that could be written that way
  (piece type, destination, disambiguation and pawn rules on an empty board, at most 27 for a queen)
  and the SAN stays as a residual check, so results are exact. Keys examined fall to about the number
  of matches (135,291 keys for 134,255 matches; 4,866 for 129). Verified on all 66,570,842 moves of
  the 1M dataset with zero misses (`uci-candidate-check.json`, 57 s). No new index.
- Temporary SAN index (move_number, color, san): same speed as UCI candidates within noise, 506 MB,
  65 s to build. A fresh build of the existing UCI index is 534 MB (68 s); the existing one is 991 MB
  because it was built incrementally during import. Rejected: no gain for another index in a full cache.
- Broad moves stay slow in MongoDB because every matching 14 KB document is fetched to count it.

## 2. Opening line filter ("starts with d4 d5 Nc3")

| Line (matches) | Positional SAN (current), count | Position key, count | PostgreSQL line text b-tree, 20 plies | PostgreSQL integer tokens, GIN, 20 plies |
|---|---|---|---|---|
| e4 (582,218) | 23,497 | 23,000 | 36.3 | 58.4 |
| e4 c5 (94,348) | 26,826 | 23,136 | 6.4 | 33.2 |
| d4 d5 Nc3 (8,285) | 25,447 | 686 | 0.5 | 16.5 |
| f3 e5 g4 Qh4 (5) | 24,825 | 0.3 | 0.1 | 1.3 |
| Ruy Lopez, 10 plies (294) | 24,653 | 4.5 | 0.1 | 7.2 |
| Giuoco Piano, 13 plies (338) | 24,426 | 4.8 | 0.1 | 9.1 |

- Current form: no index on positional paths, collection scan of all 1,000,000 documents.
- Position key: replay the line, look up the position before its last move with the existing
  position index, keep the move and ply as residual checks and the positional UCI path for exact order
  (transpositions excluded). Fast from 3 plies; 1 and 2 ply lines pass through almost every game.

## 3. Combined with PostgreSQL filters and sorting (page of 8 / exact total)

| Case (total) | MongoDB first | PostgreSQL first, 500-id chunks | PostgreSQL text tokens (page / count) |
|---|---|---|---|
| e4 c5 + blitz + 2000+, newest (11,023) | 28,750 | 23.4 (1 chunk) | 286.9 / 312.9 |
| same, top rated | 22,013 | 50.5 (1) | 300.1 / 276.3 |
| d4 d5 Nc3 + bullet, top rated (2,236) | 5,372 | 57.1 (4) | 33.3 / 25.5 |
| e4, newest (582,218) | 25,129 | 5.5 (1) | 297.7 / 277.8 |
| Ruy 10 plies + one day (10) | 18.0 | 225.6 (32) | 6.3 / 6.2 |
| 3... Nf6 + classical (886) | 9,247 | 106.0 (1) | 43.4 / 42.7 |
| 1. e4 + 2500+, top rated (4,961) | 23,749 | 20.5 (1) | 289.4 / 314.8 |
| 5. O-O + 1-0 + one day (711) | 818 | 5.6 (1) | 36.9 / 37.3 |
| 2... Ke7 (129) | 20.3 | 320.3, page not filled after 40 chunks | 0.7 / 0.5 |

- MongoDB first moves every matching id across databases: 5 to 29 s whenever the move filter is broad.
- PostgreSQL first is fastest for broad move filters but degrades for rare ones and cannot give an
  exact total.
- One PostgreSQL query over derived move tokens always gives exact totals and stays under 600 ms in
  these cases, but it is not within every target (see section 5: 1. e4 + 2500+ misses the 300 ms page
  and 500 ms count targets).

## 4. Storage of derived move tokens (PostgreSQL, 1M games)

| Design | Table | Primary key | Indexes | Total |
|---|---|---|---|---|
| Line text + text tokens, 12 / 20 / 30 plies | 255 / 390 / 568 MB | 40 MB | 102 / 191 / 301 MB | 396 / 620 / 909 MB |
| Text tokens only, 12 / 20 / 30 plies | 194 / 289 / 406 MB | 40 MB | 28 / 58 / 104 MB | 262 / 388 / 550 MB |
| Integer tokens only, 20 plies | 141 MB | 40 MB | 53 MB | 234 MB (+ 0.2 MB SAN dictionary) |

- Integer token = ply x 8192 + id of the SAN in a dictionary table (1,315 distinct SAN in the first
  20 plies) in this encoding run; the end to end run in section 5 used ply x 65536, which leaves room
  for the 8,754 SAN and colour pairs found across all moves (`uci-candidate-check.json`). GIN build 1.9 s against 33 s for text tokens, and counts 10 to 45 percent faster.
- 30 plies costs more and slows broad turns (text tokens, 1. e4: 89 ms at 20 plies, 302 ms at 30).
- A slim MongoDB collection holding only the first 20 plies as a line string with a normal index
  (derived section) was 45 MB plus a 72 MB index and answered line counts from the index alone
  (0 documents examined): e4 41.7 ms, e4 c5 6.9 ms, d4 d5 Nc3 0.9 ms, longer lines 0.3 ms. That is as
  fast as the PostgreSQL forms at about half the size. Its limitation is not speed in MongoDB but the
  hand-off: combining with PostgreSQL filters still needs the matching ids moved across databases,
  and it does not serve turn filters. The slow MongoDB results above come from the 14 KB document
  shape and the cross-database hand-off, not from MongoDB as such.
- games is 239 MB with 209-byte rows; adding about 100 bytes per row to it would slow every scan of
  games, so a separate narrow table is preferred.

## 5. Complete designs compared end to end

The pieces above were also assembled into the two complete designs and timed request by request, as the
API would serve them (each request pays its own decision step). Same 9 cases, page of 8, live count capped
at 10,000, 5 s limit per request for both designs.

- A, no storage: fixed MongoDB queries (UCI candidates, position key). It first collects up to 20,000
  matching ids from MongoDB within 1 s; if that succeeds the ids go to PostgreSQL, otherwise it treats the
  filter as broad and scans PostgreSQL candidates in sort order, checking chunks against MongoDB.
  (A first version gave the collection step the whole 5 s and failed on e4 c5: collecting its ids
  needed longer than that.)
- B, integer move tokens (20 plies) in PostgreSQL with GIN, one SQL query.

| Case (true total) | A live count | A page 1 / page 2 | A exact total | B live count | B page 1 / page 2 | B exact total |
|---|---|---|---|---|---|---|
| e4 c5 + blitz + 2000+, newest (11,023) | 5,267, wrong (7,142, stopped at limit) | 1,081 / 882 | 5,422, wrong (8,728) | 196 | 243 / 251 | 255 |
| same, top rated (11,023) | 5,046, wrong (9,125) | 467 / 460 | 5,183, wrong (10,369) | 189 | 262 / 273 | 253 |
| d4 d5 Nc3 + bullet, top rated (2,236) | 5,143, wrong (179) | 1,123 / 1,132 | 5,236, wrong (219) | 24.6 | 30.1 / 29.9 | 22.1 |
| e4, newest (582,218) | 261 (10,000+) | 87.7 / 93.9 | 5,078, wrong (125,444) | 12.1 | 254 / 264 | 239 |
| Ruy 10 plies + one day (10) | 13.3 | 11.6 / 12.6 | 15.9 | 11.1 | 8.1 / 6.9 | 6.3 |
| 3... Nf6 + classical (886) | 135 | 130 / 155 | 114 | 27.1 | 26.4 / 26.0 | 25.7 |
| 1. e4 + 2500+, top rated (4,961) | 1,588 | 92.5 / 81.4 | 1,782 | 535 | 409 / 1,095 | 412 |
| 5. O-O + 1-0 + one day (711) | 949 | 56.2 / 61.5 | 230 | 24.7 | 25.1 / 24.7 | 24.2 |
| 2... Ke7 (129) | 18.3 | 18.1 / 17.1 | 16.6 | 1.2 | 1.3 / 1.5 | 1.1 |

Both designs returned identical first and second pages in every case. "Wrong" means the request hit the
5 s limit and could only report a partial count.

Findings:
- A has multi-second holes exactly where the pieces predicted: a move filter too broad to hand over within
  1 s, combined with metadata filters that keep only some of those games. Its live counts there are not
  only slow but incorrect, and it cannot give exact totals for broad filters.
- A is faster for the first page of a very broad move filter (e4: 88 ms against 254 ms), because almost
  every PostgreSQL candidate matches.
- B is within 600 ms for every live count and exact total and always correct. Its slowest result is page 2
  of "1. e4 + 2500+, top rated" (1,095 ms): the top rated walk exceeds its 500 ms budget and falls back to
  collecting, the known cost of the method choice in rating-search-summary.md.

Conclusion: the derived token table is the only design with correct exact totals in every case.

Limitations of this comparison (from an independent review, 18 Nov):
- B was measured on TEMP tables, which use local buffers and no parallel plans; no query plans were
  recorded for B.
- A paid its 1 s decision step separately for live count, page and total; an API could decide once per
  search, so A's page times are pessimistic. A's incorrect counts for broad filters are structural.
- B's broad pages cost about as much as a full count (e4: page 254 ms, total 239 ms), against 5.5 ms for
  PostgreSQL first, so there is little headroom against a 300 ms target.
- The fallback beyond 20 plies, GIN write cost, cold-cache behaviour and cases with a player filter,
  line plus turn, zero results or deep paging were not measured.

## 6. Round 2: the token table as it would be built (real table, plans recorded)

Run on 18 Nov after the independent review. Script `../move_tokens_bench.py`, raw data and query plans
`move-tokens.json`. A scratch schema in chessmaster held a real (not TEMP) table with a foreign key to
games and was dropped after each run. Tokens: deterministic 21-bit SAN code (no dictionary table),
token = ply shifted left 21 bits OR the code, SAN produced by replaying the stored UCI moves.

Backfill of all 1M games: 204 s (138 s of it replaying moves for canonical SAN), GIN build 1.8 s,
table 240 MB (heap 148, primary key 39, GIN 52). Every ready game got a row (2,643 games with no moves
hold an empty array); no game has a non-standard start; stored SAN equalled canonical SAN in every game,
so the replay matters for uploads only.

Write cost, all 1M token rows in batches of 2,000, then the newest 2,000 games deleted and inserted one per
transaction; median of 3 alternating repeats:

| Variant | Load | GIN build | Upload, per game | GIN size |
|---|---|---|---|---|
| No GIN | 3.93 s | none | 0.147 ms | none |
| GIN maintained during load | 8.46 s | none | 0.262 ms | 64.0 MB |
| Loaded, then GIN built | 3.96 s | 1.62 s | 0.158 ms | 52.2 MB |

Searches (ms, median of 3 warm runs; every variant returned identical pages, and B's totals were exact):

| Case (total) | Live count | Exact total | Page: planner's choice | Page: GIN first | Page: rule 2 | A: exact total |
|---|---|---|---|---|---|---|
| e4 c5 + blitz + 2000+, newest (11,023) | 138 | 164 | 1.3 | 341 | 11.9 | 3,065 |
| same, top rated | 142 | 172 | 60 | 460 | 90 | 4,857 |
| d4 d5 Nc3 + bullet, top rated (2,236) | 34 | 32 | 610 | 70 | 84 | wrong (417, limit) |
| e4, newest (582,218) | 58 | 130 | 0.4 | 453 | 5.1 | wrong (119,542) |
| Ruy 10 plies + one day (10) | 6.3 | 6.2 | 6.3 | 6.3 | 12.3 | 5.9 |
| 3... Nf6 + classical (886) | 20 | 19 | 6.9 | 219 | 15.1 | 85 |
| 1. e4 + 2500+, top rated (4,961) | 205 | 235 | 2.5 | 3,368 | 6.1 | 1,570 |
| 5. O-O + 1-0 + one day (711) | 27 | 26 | 0.8 | 154 | 8.9 | 177 |
| 2... Ke7 (129) | 2.3 | 3.5 | 133 | 0.5 | 0.7 | 1.3 |
| player maia1 + e4 (135) | 0.8 | 0.7 | 0.9 | 3,292 | 17.5 | 3.5 |
| e4 c5 Nf3 + 3... d6 + blitz, top rated (1,239) | 23 | 21 | 13.4 | 14.7 | 23.2 | wrong (126) |
| rare line, no matches (0) | 0.3 | 0.2 | 0.5 | 0.5 | 0.8 | 0.1 |
| page 25 of e4, newest | | | 0.4 | 471 | 5.1 | |
| page 25 of e4 c5 + blitz + 2000+, top rated | | | 60 | 466 | 84 | |

- The TEMP-table measurements in section 5 overstated B's page cost: on a real table broad pages take
  0.4 to 60 ms instead of 240 to 300 ms (parallel plans, shared buffers).
- Planner's choice fails for moderately rare moves: it walks the sort order index and checks each game's
  tokens, reading over 800,000 buffers for 129 to 8,285 matches (plans in the JSON). Collecting through
  GIN first fails the other way for broad moves.
- Rule 2: count token matches through GIN up to 20,001 (0.2 to 18 ms); at most 20,000 means collect through
  GIN, otherwise leave the planner to walk. Every page in every case took 0.6 to 104 ms.
- An earlier rule (walk in sort order within a budget for broad moves) was slower in every case and is
  dropped.
- Design A, deciding once per search, still gave wrong exact totals in 3 of 12 cases and needed up to 4.9 s
  for exact totals in others.

Beyond the stored 20 plies (MongoDB fallback, 20-ply token prefix kept in PostgreSQL, checked against a
reference built from every matching id):

| Case (reference total) | Live count | Page | Exact total |
|---|---|---|---|
| 11. O-O, newest (50,897) | 1,784, shows 10,000+ | 4.9 | 5,069, wrong (18,913) |
| 11. O-O + blitz, top rated (24,005) | 5,249, wrong (2,182) | 53 | 5,234, wrong (3,922) |
| 20. Rxe8, newest (2,177) | 12.9 | 6.9 | 10.3 |
| 22-ply lines (0 and 1) | 0.4 to 0.7 | 0.6 to 2.9 | 0.3 to 0.5 |

- Lines longer than 20 plies are unique or nearly so (no 22-ply line occurred twice in a random 20,000
  game sample), so the hand-off is exact and fast.
- Broad turn filters beyond move 10 have the same structural hole as design A.

## 7. Round 3: turn filters at any depth

Run on 18 Nov because turn filters should reach as many moves as possible. Script
`../move_tokens_depth_bench.py`, raw data and plans `move-tokens-depth.json`. Real tables in a scratch
schema (foreign key to games), dropped afterwards. Tokens built from stored SAN (equal to canonical SAN
in every game, section 6). Page method: rule 2 from section 6, applied to the narrowest token table.

- V2: the 20-ply table plus a second table holding ply 21 to the end of each game.
- V1: one table holding every ply.

Build (1M games, 66,570,842 tokens; longest game 600 plies; one MongoDB pass 115 s for all tables):

| Table | Heap | Primary key | GIN | Total | GIN build |
|---|---|---|---|---|---|
| V2 early (plies 1 to 20) | 140 MB | 39 MB | 52 MB | 232 MB | 2.9 s |
| V2 late (ply 21 on) | 257 MB | 39 MB | 234 MB | 530 MB | 9.0 s |
| V2 total | | | | 762 MB | 11.9 s |
| V1 all plies | 339 MB | 39 MB | 298 MB | 677 MB | 13.1 s |

Upload per game with the GIN maintained (median of 3, noisy: single runs ranged 0.14 to 2.07 ms):
early 0.175 ms, late 0.197 ms, all 0.643 ms. Below 1 ms per game in every variant.

Late turns (ms; every total and both pages matched a reference built from every matching MongoDB id):

| Case (total) | V2 live / exact / page | V1 live / exact / page |
|---|---|---|
| 11. O-O, newest (50,897) | 13 / 55 / 6.1 | 14 / 62 / 7.4 |
| 11. O-O + blitz, top rated (24,005) | 34 / 48 / 17 | 38 / 54 / 20 |
| 11. O-O + 2500+, top rated (679) | 118 / 125 / 44 | 132 / 135 / 47 |
| 11. O-O + player maia1 (11) | 0.5 / 0.6 / 6.1 | 0.5 / 0.5 / 6.9 |
| 11. h3, newest (19,817) | 24 / 37 / 59 | 31 / 45 / 69 |
| 20. Rxe8, newest (2,177) | 7.6 / 5.4 / 5.4 | 2.8 / 2.7 / 3.0 |
| 20... Kf7 + bullet, top rated (1,423) | 5.5 / 4.9 / 9.7 | 5.0 / 4.5 / 9.5 |
| 30. Kf2, newest (6,354) | 9.3 / 7.9 / 8.1 | 6.7 / 6.3 / 8.2 |
| 40. Kg2, newest (4,538) | 8.9 / 6.4 / 7.5 | 5.3 / 5.0 / 6.0 |
| 150. Kf2, beyond every game (0) | 1.8 / 1.6 / 0.5 | 2.1 / 2.1 / 0.6 |
| e4 c5 + 15. h3, newest (1,106) | 32 / 33 / 72 | 3.8 / 3.9 / 13 |
| 11. O-O + 12. h3, top rated (2,138) | 3.2 / 2.8 / 11.4 | 3.0 / 3.0 / 10.6 |
| page 25 of 11. O-O, newest | 5.9 | 6.7 |
| page 25 of 11. O-O + blitz, top rated | 8.6 | 13.1 |

The 12 cases of section 6 (V1 against V2, identical totals and pages): V1 is 0 to 60 percent slower on
broad early counts (e4 exact total 118 to 156 ms; 3... Nf6 + classical 18 to 29 ms), worst count 191 ms,
worst page 72 ms. No plan in either variant used lossy bitmap blocks (work_mem 4 MB).

Findings:
- Storing every ply in PostgreSQL fixes the late-turn hole: 11. O-O went from a wrong total after 5 s
  (MongoDB fallback) to an exact 55 to 62 ms.
- Both variants are within target everywhere (counts at most 191 ms, pages at most 72 ms).
- V1 is simpler (one table, one sync path, one query form), 85 MB smaller, and faster when a line is
  combined with a late turn (one array holds both); V2 keeps early counts up to about 40 ms faster.
- Rule 2 again chose correctly: planner's choice alone reached 600 to 1,021 ms on rare late moves, GIN
  first alone 2,716 ms on broad early ones; rule 2 stayed at or below 72 ms.

## 8. Adopted: migration 006 on the real database (18 Nov)

One table with every ply (V1 of section 7), applied to local chessmaster as `game_move_tokens`
(migration 006, CHECKs on token count and ply order, NULL tokens for a non-standard start).

- Backfill (`importer/backfill_search_tables.py`, replay of every move for canonical SAN, GIN maintained):
  1,000,000 rows, 66,570,842 tokens, 1,063 s, no ready game without a row. The GIN index was 346 MB after
  the backfill and 284 MB after `REINDEX` (9.9 s); table total 637 MB.
- Checks (`../move_filter_checks.py`, raw data `move-filter-checks.json`). One search here = live count,
  first page and exact total together, so it is slower than any single API request:

| Search | Warm | First after a PostgreSQL restart | Total |
|---|---|---|---|
| line e4 | 170 | 234 | 582,218 |
| line e4 c5 + blitz + 2000+, top rated | 393 | 916 | 11,023 |
| line d4 d5 Nc3 + bullet, top rated | 98 | 340 | 2,236 |
| 3... Nf6 + classical | 75 | 86 | 886 |
| 11. O-O | 96 | 98 | 50,897 |
| 11. O-O + 2500+, top rated | 314 | 308 | 679 |
| 2... Ke7 | 4.9 | 7.3 | 129 |
| line e4 c5 + 15. h3 | 16 | 24 | 1,106 |

  The restart empties shared_buffers only; the operating system file cache was not cleared (needs
  sudo purge), so these are partly cold.
- 8 concurrent clients, 320 searches, no errors: median 477 ms and 95th percentile 1,973 ms per search
  (maximum 3,672) against 107 and 515 ms for one client; 10.7 searches per second on the development Mac.
  Concurrent heavy searches compete for CPU and parallel workers; acceptable for a demonstration, a
  limitation to state for wider use.
- Uploads and the GIN pending list: 2,000 token rows reinserted one per transaction, 0.41 ms per game;
  searches with the pending list (343 pages) were not slower than after `gin_clean_pending_list` (1.0 s).
- API end to end (FastAPI test client, 1M): line e4 c5 + blitz + 2000+ top rated first page with exact total
  498 ms (first request of the process), 11. O-O 108 ms, page 2 of each correct; validation errors 422.

## Status

Adopted 18 Nov 2026 by the user and Claude (section 8): migration 006, one token table with every ply.
To be confirmed with the group at the first review (database ownership change).
