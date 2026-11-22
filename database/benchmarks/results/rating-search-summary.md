# Rating search: index, query forms and method choice (18 Nov 2026)

Evidence for the report section on indexing, query optimisation and scalability.

## Setup

- Local month-wide 1M dataset (January 2025): 1,000,000 ready games, 2,000,000 participant rows.
  Rating quartiles 1376, 1663, 1926.
- PostgreSQL 18.6 (Homebrew) on the development Mac. Times are medians of 3 warm runs after 1 cold
  run, in milliseconds, through the backend search functions on one connection.
- Index under test: migration 005, `game_player (rating, game_id)`. 60 MB built fresh on 2M rows
  in 1.15 s (62,873,600 bytes reported by the final run).
- Raw data: `rating-search-read.json` (final run, reproducible with `../rating_search_bench.py`)
  and `rating-index-write-cost.json` (write side, `../rating_index_write_cost.py`).
  Numbers marked "earlier run" come from exploratory runs on the same day, kept here because the
  later run replaced them in the JSON; they were produced with the same method.

"Top rated" means sorting by the higher of the two players' ratings, ties by game_id.

## 1. Read side: with and without the index (final run)

| Search | No index | With index |
|---|---|---|
| Top rated, no filter | 340.7 | 0.8 |
| Sicilian, top rated | 90.2 | 2.2 |
| Rating 2500+, top rated | 420.5 | 1.0 |
| Blitz, rating 2400+, Sicilian, top rated | 102.0 | 56.6 |
| White 1500 to 1600, top rated | 93.6 | 14.9 |
| Next page of top rated, continuing from rating 2500 / 1600 / 1200 | 414.8 / 128.5 / 71.8 | 0.9 / 1.1 / 1.0 |
| Newest, no filter (date index, unaffected) | 0.3 | 0.4 |

The index lets a LIMIT query stop after one page of matches, so its cost depends on page size rather
than table size. Without it the database must find and sort every matching game; the original form of
the unfiltered top rated query (a per game rating subquery) took 2,923 ms (earlier run).

## 2. Average rating filter: query form

| Exact count | First form: per game aggregate | Join of the white and black rows |
|---|---|---|
| Average 1500 to 1600 (91,225 games) | 2,205.1 without index, 1,897.4 with | 178 to 179 |
| Average 2500 and above (12,798 games) | 1,435.9 without index, 1,274.9 with | 170 to 174 |

The first form ran an aggregate subquery for every candidate game. Rewriting it as a join of the two
participant rows (sum of ratings between twice the bounds, exact for integer ratings) removed that
cost regardless of the index. An index alone did not fix a poorly formed predicate.

## 3. When the index walk fails: rating bands far below the top

The walk reads participants from the highest rating down until it has a page of matches. It is slow
when matches sit far below the top, because the planner cannot see how a rating band in game_player
relates to the walk order (correlated columns across tables, so its estimates are wrong).

Each method forced on its own, with the index (final run):

| Search, top rated | Walk the index | Collect matches, then sort |
|---|---|---|
| Average 800 to 900 | 7,893.1 | 230.7 |
| Average up to 800 | 8,986.9 | 216.2 |
| Rapid, average 1500 to 1600 | 932.0 | 370.1 |
| Average 2000 to 2100 | 10.7 | 433.3 |
| Average up to 1600 | 430.1 | 1,679.6 |
| White up to 1600 | 5.9 | 1,706.1 |
| Average up to 2500 | 2.9 | 3,329.3 |

Neither method is always better, and both return identical pages and cursors (checked for every row).

### Choosing the method

First attempt (earlier run): collect whenever 50,000 or more participant rows rate above the requested
maximum. It removed the 8 to 9 s cases but misfired where a walk was far faster:

| Search, top rated | Walk | First rule chose collect |
|---|---|---|
| Average 2000 to 2100 | 10.3 | 427.0 |
| White 1500 to 1600 | 13.5 | 450.4 |
| Average up to 1600 | 417.9 | 1,661.8 |
| White up to 1600 | 5.6 | 1,630.4 |

Rows above the maximum are the wrong measure: a 2300 player against an 1800 player still averages
2050, so matches appear early. What makes the walk slow is rows that cannot match.

Final rule:
1. Average with a maximum H: the higher rating in a matching game is at most 2H minus the lowest
   rating stored (read in one index lookup). This bound is exact. The walk starts at that ceiling, and
   if 50,000 or more rows lie above it (counted with a capped index-only count) the walk is skipped
   and matches are collected instead.
2. Every walk runs inside a savepoint with a 500 ms statement timeout. If it is cancelled, the same
   page is computed by collecting matches. This bounds the cost when the planner misjudges.

Chosen method, with the index (final run):

| Search, top rated | Chosen | Time |
|---|---|---|
| Average 800 to 900 | collect | 237.0 |
| Average up to 800 | collect | 221.6 |
| Average 2000 to 2100 | walk (ceiling 3800) | 11.6 |
| Average 1500 to 1600 | walk (ceiling 2800) | 462.4 |
| Average up to 1600 | walk (ceiling 2800) | 425.9 |
| White 1500 to 1600 | walk | 14.9 |
| White up to 1600 | walk | 5.7 |
| White 800 to 900 | walk | 218.8 |
| Rapid, average 1500 to 1600 | walk cancelled at 500 ms, then collect | 983.1 |

Remaining limitation: a combination the bound cannot detect (the rapid case) pays the 500 ms budget
before falling back, about 1 s in total. A lower budget would cancel legitimate walks of about 430 to
480 ms and make those cases slower, so 500 ms was kept.

## 4. Write side cost of the index (full 1M, rerun 18 Nov)

Scratch table in the test database with the existing three game_player indexes (no foreign keys or
triggers, identical in every variant). All 2,000,000 participant rows of the 1M dataset loaded from an
empty table by COPY in batches of 2,000 games, in import order. Uploads: the newest 2,000 games deleted
and re-inserted one game per transaction, ending at the full dataset. Three alternating repeats, medians.
Script `../rating_index_write_cost.py`, raw data `rating-index-write-cost.json`.

| Variant | Bulk load of 1M games | Index build | Upload, per game | Index size |
|---|---|---|---|---|
| No rating index | 19.54 s | none | 0.199 ms | none |
| Index maintained during load | 28.90 s | none | 0.214 ms | 82.2 MB |
| Loaded without, then built | 20.57 s | 3.45 s | 0.249 ms | 62.9 MB |

- Maintaining the index during a full load adds 9.4 s per 1M games (about 9 microseconds per game, 48 percent
  of the participant load); loading first and building afterwards costs 3.9 s extra in total and leaves a
  smaller index (62.9 MB against 82.2 MB, pages filled in one pass).
- Per upload the index adds about 0.015 ms (0.199 to 0.214 ms); the rebuilt variant's 0.249 ms has the same
  index and shows the run to run noise at this scale.
- An earlier exploratory test preloaded only about 898,000 games and appended 100,000; it reported a 2.3 times
  slower bulk load and 0.15 ms per upload. It is superseded by this full dataset run and not used as evidence.

## 5. Decision

Migration 005 applied to the local chessmaster database on 18 Nov 2026. The index costs 60 MB and a
small write overhead (section 4); it makes the default top rated view and deep paging independent of table size.
The rating band cases that defeat it are handled by the method choice in `backend/app/search.py`.
