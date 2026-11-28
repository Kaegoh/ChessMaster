# Player and search query benchmarks on 1M games

This package uses the first 1,000,000 records from the shared January 2025 PGN, loaded into local `chessmaster_1m` by Zhi Nuo's new importer. It is a benchmark and query handoff, not an API or a change to the team's existing search files. All database checks here were read-only.

## Task 4: player queries

[`queries/levl_player_queries.sql`](../../../queries/levl_player_queries.sql) contains prepared queries for:

1. Ranked player list and total count with a literal username prefix. **Rank means most ready games played**, as agreed with Levl. Ties sort by username and player ID.
2. Name suggestions for a search box.
3. Player record: total games; finished games; wins, draws, losses; score percentage using finished games only; latest title reported within this sample.
4. Rating history for one time category, using the PGN's reported `rating_diff`; a rolling average of five sampled ratings is provided for display.
5. Most-played openings, ranked separately for White and Black, with record in each.
6. Recent games with opponent, colour, result, rating, time control, and opening. This includes unfinished and no-move games when present.

The prepared statements were accepted by PostgreSQL 18 in pgAdmin. Sample result checks: for prefix `mai`, `maia1` (player ID 2907) is first among the tested page with 214 ready games; its record is 105 wins, 24 draws and 85 losses across 214 finished games, giving a 54.7% score. Its latest reported title in this sample is `BOT`. The per-colour top-opening query returned ten White and ten Black rows. The rating history was checked for category consistency with the team's `v_player_stats.sql` view. These are sample checks, not a full API test.

The `mai` autocomplete experiment is in [`measurements.json`](measurements.json): the existing `LIKE` form had a 318.427 ms median, while a **fixed** `['mai','maj')` range took 0.814 ms and returned the same ten IDs in the same order. That range is only valid for the tested prefix. The prepared suggestion query in the SQL file uses general literal-prefix semantics; its speed was not measured by that fixed-range benchmark. A general indexing approach needs a separate decision before calling autocomplete optimized for arbitrary user input.

## Task 11: evidence collected

| Evidence | Result on this 1M load |
|---|---:|
| Import | 1,000,000 games, 2,000,000 player rows; 2,795 s, 358 games/s |
| MongoDB documents | 1,000,000 move documents; 97,254 analysis documents |
| No-move games retained | 1,683 |
| Query 7 original, `180+0` plus White rating 1500–1999 | median 4,263.631 ms |
| Query 7 materialized CTE candidate, same filter and output | median 987.977 ms; 4.316× faster |
| Query 7 correctness | 1,547 opening rows each; 0 differing openings |

| Query 7 execution time | Min | Max | Average | Median |
|---|---:|---:|---:|---:|
| Original | 4,199.160 ms | 4,454.719 ms | 4,305.837 ms | 4,263.631 ms |
| Materialized CTE candidate | 951.825 ms | 989.037 ms | 976.280 ms | 987.977 ms |

The original Query 7 plan made about 190,513 individual `game_player` index lookups. The candidate scanned eligible White player rows once and joined them to games in bulk. This helps the tested common `180+0` choice. On the older 10M test with rare `480+3`, that same candidate was slower. It should **not** replace the original for every filter combination without a broader selection strategy.

Zhi Nuo's separate [time-control index benchmark](../index-benchmark-log.md) is also relevant team evidence. Its 10M data, loader, sampling, and machine differ from this 1M load, so the times must not be compared directly. The new 1M load keeps no-move games; that older 10M benchmark skipped them.

## Task 15: 1M search speed

The next table shows PostgreSQL **median execution time** for a ten-result page or its live count. Each median follows one warmup and three measured runs. The extra fixed-parameter query files are [`postgres_search_additional.sql`](postgres_search_additional.sql) and [`postgres_search_remaining.sql`](postgres_search_remaining.sql). These model the teammate search files' newest-first result pages and counts; they are not the actual backend request times.

| Search example | Matching games | Ten-result page | Live count |
|---|---:|---:|---:|
| Player `maia1`, newest | 214 | 3.931 ms | 3.808 ms |
| Opening name contains `Sicilian`, newest | 107,702 | 0.714 ms | 140.400 ms |
| White rating 1500–1999, newest | 466,462 | 2.413 ms | 819.114 ms |
| Average rating 1500–1999, newest | 469,518 | 0.777 ms | 2,307.658 ms |
| 1 January 2025 UTC, newest | 303,385 | 0.370 ms | 83.661 ms |
| White wins, newest | 498,068 | 3.596 ms | 133.361 ms |
| Time forfeit, newest | 326,964 | 0.648 ms | 228.337 ms |
| Exact time control `180+0`, newest | 190,946 | 0.528 ms | 66.379 ms |
| ECO code `B20`–`B29`, newest | 49,719 | 0.986 ms | 136.715 ms |
| Has analysis, newest | 97,254 | 0.592 ms | 114.934 ms |

Other cases: `maia1` versus `chris31700`, sorted by highest rated, returned four games with a 2.779 ms median for the page. The broad `Sicilian` highest-rated page took a 660.244 ms median because it sorted roughly 107,624 games. The opening count found 107,702 games, but the teammate page uses an inner time-control join and can only see 107,624 of them; 78 have no time-control ID. The page and count should use consistent inclusion rules.

For a person using the site, the **page and count are separate work**. For example, the first ten average-rating matches arrived quickly in the database, but counting all 469,518 matches took about 2.3 seconds. A fast first page does not prove the whole search feels fast.

### Min, max, average, median, and what to prioritise

These four statistics describe **execution time across three measured runs** of each live-count query, in milliseconds. `Min` is the fastest run, `max` the slowest, `average` the arithmetic mean, and `median` the middle run. The matching percentage is the fraction of the 1,000,000 ready games selected by this one example filter; it is not a timing statistic.

| Example filter | Matching games | Share of 1M | Min | Max | Average | Median |
|---|---:|---:|---:|---:|---:|---:|
| Average rating 1500–1999 | 469,518 | 46.95% | 2,235.261 | 2,613.607 | 2,385.509 | **2,307.658** |
| White rating 1500–1999 | 466,462 | 46.65% | 801.370 | 867.636 | 829.373 | **819.114** |
| Time forfeit | 326,964 | 32.70% | 218.498 | 264.557 | 237.131 | **228.337** |
| ECO `B20`–`B29` | 49,719 | 4.97% | 135.168 | 168.185 | 146.689 | **136.715** |
| White wins | 498,068 | 49.81% | 130.145 | 136.591 | 133.366 | **133.361** |
| Has analysis | 97,254 | 9.73% | 114.745 | 155.002 | 128.227 | **114.934** |
| 1 January 2025 UTC | 303,385 | 30.34% | 77.850 | 84.759 | 82.090 | **83.661** |
| Exact time `180+0` | 190,946 | 19.09% | 65.870 | 74.498 | 68.916 | **66.379** |

**Priority from these measurements:** investigate the average-rating live count first, then the White-rating live count. The average-rating count took the longest even though it matched about the same number of games as White rating. Fewer matches alone does not guarantee a faster query; the work needed to calculate and join data matters. The MongoDB move-filter issues below are slower still and should be prioritised with the team. Actual implementation priority also depends on which filters users use most often, which we have not measured.

The [older filter-analysis SQL](../../../queries/levl_filter_analysis.sql) shows how to count games surviving each condition of Query 7 on the separate `chessmaster_bench` dataset. Its filter funnel explains *selectivity* (how much the candidate set shrinks). The table above uses the new shared 1M dataset and measures *query cost*. They answer different questions.

### MongoDB move filters

| Move search example | Result |
|---|---:|
| Starts with `d4`, `d5`, `Nc3`: first ten | median 24 ms; collection scan examined 1,579 documents |
| Same line: live count | 7,884 matches; one run 38.7 s |
| Black's third turn is `Nf6`: first ten, default plan | median 12.6 s; examined 374,274 documents and index keys |
| Same turn: live count, default plan | 134,454 matches; one run 42.3 s |
| Same turn: first ten with natural-scan hint | median reported 1 ms; examined 96 documents |
| Same turn: live count with natural-scan hint | 134,454 matches; one run 23.4 s |
| Sort by shortest game, all lengths | one run 33.0 s; shortest results had zero moves |
| Sort by shortest / longest within length 18–22 | one run each, 33.6 s / 32.7 s |
| Combine line, turn and length 19 | one run 40.4 s |

The specific-turn query uses SAN move text, but the available `turn_move_lookup` index uses UCI move text. The current default index plan is a poor fit for this tested common turn. A natural scan helps the **unsorted first ten** here, but changes which ten records are found first, and should not be applied blindly. A SAN-aligned index or query/index redesign is worth testing. Length filters currently derive a count from every move array; storing or indexing a move count could help if the team chooses to implement it. The shortest results confirm zero-move games are present in MongoDB.

### How to reproduce

Open the SQL files in pgAdmin Query Tool connected to `chessmaster_1m` as `chessmaster_app`. The benchmark SQL files only issue `SELECT` and `EXPLAIN` inside `DO` blocks and print timings in **Messages**. The player SQL only prepares read-only statements; run an `EXECUTE` example in the same session to get rows.

From the `ChessMaster` directory, the MongoDB read-only scripts can be run with:

```powershell
mongosh 'mongodb://localhost:27017/chessmaster_1m' --quiet --file 'database/benchmarks/levl_1m/mongo_move_pages.js'
mongosh 'mongodb://localhost:27017/chessmaster_1m' --quiet --file 'database/benchmarks/levl_1m/mongo_move_counts.js'
mongosh 'mongodb://localhost:27017/chessmaster_1m' --quiet --file 'database/benchmarks/levl_1m/mongo_move_length.js'
```

The count and length scripts can each take minutes. Full raw values, min/max/mean/median where repeated, and provenance are in [`measurements.json`](measurements.json). MongoDB reports execution time only to a whole millisecond; `0 ms` means below that resolution. Count and length examples were run once, so their timing is exploratory. PostgreSQL numbers exclude planning, pgAdmin, network, and frontend time. All tests are local and warm-cache; production hardware and concurrent traffic remain untested.

## Team decisions and integration

- Confirm that “most games played” is the desired rank for the player list, then connect the prepared queries to the agreed backend API contract. The referenced `frontend/docs/design.md` was not present in this local checkout, so this package cannot certify response field names against that contract.
- Keep player record and recent games inclusive of no-move and unfinished games. Exclude unfinished results only from win/draw/loss percentages.
- Align the `Sicilian` page and count; review expensive broad rating counts and highest-rated opening sorts.
- Review the SAN/index mismatch and computed length cost before using those move filters at 1M scale.
- Treat Query 7's CTE as a tested option for a common filter case, not a hard-coded rule for all user choices.

Copy-ready progress note:

> I completed player-query SQL and tested representative search and move filters on our shared 1M import, including the 1,683 no-move games. The player page covers record, rating history, openings by colour, and recent games; I used most games played for the ranked list. For Query 7, the tested common time-control/rating case fell from a 4.26 s median to 0.99 s with identical results, but the same plan is not best for every time control. Search pages are often fast, while some live counts and Mongo move filters are still slow; I recorded the exact cases and proposed fixes in `database/benchmarks/levl_1m/README.md`. Please review the ranking rule and API fields before integration.
