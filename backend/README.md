# ChessMaster backend

FastAPI REST API over the PostgreSQL and MongoDB databases. All routes are under `/api`.
Currently provides accounts (register, login, logout, me), game search and detail, move analysis per game and
per player (computed in MongoDB), playlists, PGN upload, edit and delete, and a health check.

## Requirements

- Python **3.12**
- PostgreSQL 18.6 and MongoDB 8.0.32 with the final schema: either the setup files in `database/setup/` on a new
  database (as in `USER_MANUAL.md`), or migrations 001 to 015 and MongoDB migrations 001 to 006 on an existing
  one, followed by `database/importer/backfill_search_tables.py` for games imported before the search tables
  (see `database/README.md`)

The backend and the importer share one environment because uploads reuse the importer's parser.

## Set up

From the repository root.

macOS:

```bash
brew install python@3.12
"$(brew --prefix python@3.12)/bin/python3.12" -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Windows PowerShell (Python 3.12 from python.org, with the `py` launcher):

```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Edit `backend/.env` and set the database password in `CHESSMASTER_PG_DSN`. The file is ignored by Git.

## Run

```bash
cd backend
.venv/bin/uvicorn app.main:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
```

On Windows use `.venv\Scripts\uvicorn` with the same arguments.
Check `http://127.0.0.1:8000/api/health`; it reports each database as `ok` or `unavailable`.
Interactive API docs are at `http://127.0.0.1:8000/docs`.

The frontend dev server should proxy `/api` to `http://127.0.0.1:8000` so the session cookie is same-origin.

## First superuser

Accounts are never seeded. Create the first superuser once per database:

```bash
cd backend
.venv/bin/python scripts/create_superuser.py
```

## Behaviour

- Errors are `{"error": {"code": string, "message": string}}`. Codes: `validation` (422),
  `username_taken` (409), `invalid_credentials` and `unauthenticated` (401), `forbidden` (403),
  `not_found` (404), `payload_too_large` (413: a request body over 4 MB, refused before it is read),
  `unsupported_media_type` (415), `query_timeout` (503: a search over the 5 s limit or a
  position too common after move 10), `unavailable` (503: MongoDB could not be read, so an edit or delete was
  not started), `data_inconsistent` (500: a ready game without its MongoDB document),
  `internal` (500). Also `method_not_allowed` (405), `playlist_name_taken` (409), `upload_ids_exhausted`
  (503: all 65,536 upload ids are used) and `http_error` (any other HTTP error raised by the framework).
- Write requests with a body must be `application/json`.
- The 5 s search limit covers the whole request: a search runs several statements (the count, a walk or a
  collect, a second phase, the card rows) and each is given only the time the earlier ones left
  (`search.time_left`). A first page that already found as many games as its exact total skips the second phase.
- Explorer counts and the two databases (migration 014, added 19 November 2026). An upload, a result edit and
  a delete change a game in PostgreSQL and must move its counts in MongoDB `explorer_buckets`. The count change
  is written to the table `explorer_pending` in the same transaction as the game change, applied to MongoDB
  after the commit and removed once applied (`explorer.record` and `explorer.drain`). Each bucket takes its
  counts and the operation id in one atomic document update and skips an operation it already lists, so a
  change interrupted part way is finished exactly, never applied twice. Rows left by a stopped process or an
  unreachable MongoDB are applied in order by the next write and at start. If MongoDB cannot be read when a
  change is prepared, the edit or delete is refused with 503 and nothing changes; an upload stays unfinished
  and is reported as "try again". `build_explorer.py` removes the rows its rebuild already covers.
- The session is an httpOnly, SameSite=Lax cookie `cm_session` on path `/api`, valid for
  `CHESSMASTER_SESSION_DAYS` days. Only a SHA-256 of the token is stored, in `app_session`.
- Passwords are hashed with Argon2id. Usernames are 3 to 20 letters, digits, `_` or `-`,
  unique ignoring case, enforced in the database as well as the API.
- Every response has `Server-Timing: pg;dur=…, mongo;dur=…, app;dur=…` in milliseconds.

## Games

- `GET /api/games`: filters `player`, `side` (`either|white|black`), `opponent` (both username prefixes, case
  insensitive; `%` and `_` are literal; `exact=true` makes both match the whole username instead, for the
  player page and uploaded names, and needs `player` or `opponent`), `opening` (contains),
  `ecoFrom`/`ecoTo` (code, prefix such as `C5`, or range), `ratingMin`/`ratingMax` with `ratingOf`
  (`avg|white|black`), `dateFrom`/`dateTo` (UTC days, inclusive), `timeClass` (comma list of
  `bullet,blitz,rapid,classical`), `timeControl` (`180+0`), `result` (comma list), `analysed`, `uploaded`
  (`true|false`); move filters `line` (space-separated SAN from the start, move numbers and check marks
  allowed, up to 200 plies) and `turn` + `turnColor` (`white|black`) + `turnMove` (SAN), all three together,
  move 1 to 512 for White and 1 to 511 for Black (tokens cover plies 1 to 1023); position filter `fen` (a full FEN or its first four fields: games that reach the position
  at any point, transpositions included, or end in it); game length `movesMin`, `movesMax` (full moves, 0 to
  10,000, inclusive); `endedBy` (comma list of `checkmate|resignation|time|draw|other`); `sort` `newest|rating|shortest|longest` (rating: higher of the two ratings; shortest and longest by plies, ties by game id); `limit` 1 to 50 (default 8); `cursor`.
  Returns `{items, total, nextCursor}`. `total` is exact on the first page and `null` on later pages.
- `GET /api/games/count`: same filters, returns `{total, capped}`; counting stops above 10,000.
- `GET /api/games/{id}`: the summary plus `moves` (SAN), `initialFen` (`null` for the standard start) and
  `evaluations`: for an analysed game, one entry per move from White's side read from MongoDB `game_analysis`
  (`{cp}` in centipawns or `{mate}` in moves, negative when Black mates, `null` where the source had no score);
  `null` for a game without analysis, which skips the MongoDB lookup. An analysed game whose analysis document
  is missing still opens, with `evaluations: null` and a logged warning.
- `GET /api/games/{id}/pgn`: the game's PGN text as a download (`Content-Type: application/x-chess-pgn;
  charset=utf-8`, `Content-Disposition: attachment; filename="{id}.pgn"`), read from `original_pgn` in MongoDB
  `game_moves`. It is the PGN as imported from the dataset or as submitted in the upload: editing an upload
  changes its SQL record, not this text. No sign-in needed. `404 not_found` for an unknown, pending or
  malformed id, and when the game has no stored PGN (logged).
- `GET /api/games/{id}/analysis` (added 19 November 2026): move quality and clock use for one game, computed
  by one MongoDB aggregation pipeline (`app/analysis.py`, `game_pipeline`; standalone copy in
  `queries/mongo_game_analysis.js`). The pipeline starts from the game's `game_moves` document, `$lookup`s its
  `game_analysis` document, `$unwind`s the moves, uses `$setWindowFields` with `$shift` twice (over the game
  for the previous ply's score, per colour for the same player's previous clock) and ends in a `$facet` with
  the ply list, a `$group` per colour and the critical moments (`$topN`). Python only builds the pipeline and
  renames fields. Returns `{gameId, hasEvaluations, hasClocks, timeControl: {baseSeconds, incrementSeconds} |
  null, white, black, criticalMoments, plies}`; `white` and `black` are `{quality: {accuracy, acpl, inaccuracies, mistakes, blunders, judgedMoves}
  | null, clock: {avgMoveSeconds, longestThink: {ply, san, seconds}, timeTroubleMoves, timedMoves} | null}`;
  `plies` has one `{ply, colour, judgement, winLoss, seconds}` per move (index ply - 1); `criticalMoments`
  holds the up to 3 biggest win-chance swings among the judged moves (a loss of 5 points or more), largest
  first and the earlier ply first on a tie, each `{ply, san, colour, judgement, winLoss, before, after}` with
  the engine scores before and after the move as `{cp}` or `{mate}` (`before` is `{cp: 15}` for ply 1).
  Nothing is stored: `game_analysis` keeps only the source scores (its validator allows no other field). A game with clocks
  but no engine scores has `quality: null`; a game with neither returns the same shape with nulls and
  `hasEvaluations` and `hasClocks` false. `404 not_found` as for game detail. On 1M (200 random analysed
  games and 200 without analysis, each asked once over HTTP): median 16 ms, p95 23 ms; the ten longest
  analysed games median 23 ms, p95 33 ms; MongoDB's share is 7 ms at the median.
- The per-move loss is one reusable block, `analysis.move_loss_stages(evaluation, ply, partition_by,
  white_moved, standard_start)`: given one document per ply it adds `cp`, `wp`, `score`, the previous ply's
  `prev_cp`, `prev_wp` and `prev_score` (`$setWindowFields` with `$shift`), and `loss`, `cp_loss`, `accuracy`
  and `judgement`. Both pipelines are built on it, and so is the explorer's `move_quality` pipeline (below).
- Definitions used by both analysis endpoints (Lichess's, see the comment at the top of `app/analysis.py`):
  - Win chance from an engine score: `50 + 50 * (2 / (1 + exp(-0.00368208 * cp)) - 1)`, centipawns clamped to
    ±1000 (lila `WinPercent.scala`). A forced mate counts as ±1000 centipawns and as 100% or 0%. The start
    position is +15 centipawns.
  - Loss of a move: the mover's win chance before it minus after it. Inaccuracy from 5, mistake from 10,
    blunder from 15 percentage points (Lichess's 0.1, 0.2 and 0.3 on its -1 to 1 scale, lila `Advice.scala`).
  - Accuracy of a move: `103.1668 * exp(-0.04354 * loss) - 3.1669`, clamped to 0 to 100 (lila
    `AccuracyPercent.scala`). A game's accuracy is the plain mean of its moves. Lichess itself blends a
    volatility-weighted mean with a harmonic mean, so lichess.org shows slightly different figures.
  - ACPL (average centipawn loss): the mean of max(0, centipawn drop for the mover), scores clamped to ±1000.
  - Which moves are judged: a ply is judged only when it has an evaluation and the ply directly before it has
    one too (ply 1 is compared with the start position, and only in a game from the standard start). Scores
    are never carried across a gap, unlike the viewer's graph, which keeps drawing the last known score. So
    the move after a gap and a mating move (the source has no score for it) get no judgement and are left out
    of every average. `mate: 0` names no side and is treated as no evaluation.
  - Time spent on a move: the same player's previous clock + increment - the clock after the move, in
    seconds; the increment comes from the PGN header `TimeControl` (`180+2`). A player's first move is
    measured from the base time without the increment. A negative result (Lichess lag compensation) counts
    as 0. `null` when either clock is missing or the time control is not `base+increment`.
  - Time trouble (`timeTroubleMoves`): moves made with under 10% of the base time on the clock before the move.
  - Game phases (player view): opening = plies 1 to 20, middlegame = plies 21 to 60, endgame = ply 61 onward.
- `GET /api/players/{username}/analysis` (added 19 November 2026): move quality over a player's analysed
  games. PostgreSQL supplies the game ids with the player's colour, time class, date, result and opponent
  (the newest 1,000 analysed games at most; `limited` is true when the player has more); one aggregation over
  `game_analysis` (`player_pipeline`) computes everything else: `$match` on the ids, `$unwind` of the
  evaluations, `$setWindowFields` with `$shift` per game, a `$match` keeping the player's own judged moves,
  and a `$facet` of seven views (per game, overall, by colour, by time class, a `$bucket` histogram of moves
  by win chance lost, by game phase, and the best and worst game with `$top`). Returns `{username,
  totalGames, analysedGames, gamesLimit, limited, overall, byColour: {white, black}, byTimeClass, quality,
  byPhase, best, worst, series}`. `overall`, the colours and the time classes are `{games, moves, accuracy,
  acpl, inaccuracies, mistakes, blunders}` where accuracy and ACPL are means over games (each game counts
  once) and the three counts are per game; `quality` is `[{label: best|good|inaccuracy|mistake|blunder, from,
  moves}]` with lower bounds 0, 2, 5, 10 and 15 points; `byPhase` is per move; `series` has one row per game,
  oldest first (`gameId, playedAt, colour, timeClass, result, outcome, opponent, opponentRating, accuracy,
  acpl, moves, inaccuracies, mistakes, blunders`); `best` and `worst` are series rows, chosen among games
  with at least 10 judged moves. White is taken to move on odd plies (every Lichess game in the dataset starts
  from the standard position). A player without analysed games gets the same shape with zero games and
  `null` averages; `404 not_found` for an unknown player. No clock figures here. No precomputed collection
  was needed: only 9.5% of games are analysed and the most any player has in the 1M dataset is 21 (median 1,
  99th percentile 4 among players with any). On 1M: the five players with the most analysed games median 16
  to 23 ms, worst single request 37 ms (10 requests each); 60 typical players median 17 ms, p95 24 ms. The
  pipeline run directly on 1,000 analysed games (the limit) takes 0.23 to 0.37 s.
- `GET /api/games/{id}/playlists` (signed in): ids of the user's playlists that contain the game.
- Playlists (signed in; frontend contract section 6.7): `GET /api/playlists` (own playlists, newest first,
  with `gameCount` and up to 3 preview game cards), `POST /api/playlists` `{name, gameId?}` (201),
  `GET /api/playlists/{id}` (items newest first: `{game, note, addedAt}`), `PATCH /api/playlists/{id}`
  `{name}`, `DELETE /api/playlists/{id}` (204), `PUT /api/playlists/{id}/games/{gameId}` `{note?}` (adds the
  game or updates its note; an omitted note keeps the stored one, a blank note clears it),
  `DELETE /api/playlists/{id}/games/{gameId}` (204). Names are trimmed, 1 to 100 characters and unique per
  owner ignoring case (`409 playlist_name_taken`); notes up to 2,000 characters; only ready games can be
  added. Playlist routes by id allow the owner or a superuser; anyone else gets `404`, so playlists are not
  revealed. Removing an entry or a playlist never removes a game.
- Playlists, added 19 November 2026 (migration 015): every playlist also has `description` (up to 500
  characters, empty string when none) and `updatedAt`, which triggers move whenever the playlist is renamed or
  described or a game is added, removed or its note changed. `POST /api/playlists` accepts `description`;
  `PATCH /api/playlists/{id}` accepts `name`, `description` or both (a blank description clears it). The list
  also returns `noteCount`, `results` (`{white, draws, black}` over the saved games) and `openings` (the three
  most saved opening families, ranked per playlist with a window function). `GET /api/playlists/containing?
  gameIds=a,b,c` (1 to 100 ids) returns `{gameId: [playlistId, ...]}` for the signed-in user's playlists, so a
  page of games can mark the ones already saved.
- Uploads (signed in; contract 6.8): `POST /api/uploads` `{pgn, dryRun?}` returns `{results: [{index, status,
  message?, game?}]}` with status `added|ok|duplicate|invalid`; `dryRun` stores nothing (`ok` for a game that
  would be added). At most 100 games and 2 MB per request (the frontend sends larger files in batches) and
  2,000 plies per game. Parsing and validation are the dataset importer's (`prepare` with an uploader), so
  uploads get the same MongoDB documents and search rows. Rules agreed 18 November 2026: every upload gets a
  new `UPL:` id (a Lichess game already stored is a `duplicate`, one not stored is still kept as the upload);
  each upload has its own player rows, never merged by name; a game with no moves, no White or Black name,
  an illegal move, a result that differs from the movetext or contradicts a final checkmate, a date outside
  the year 1000 to today, or an out of range clock or evaluation is `invalid`; a game that cannot be parsed at
  all (such as thousands of nested variations) fails the request with `422`. The date is read from `UTCDate`
  and `UTCTime`, or `Date` and `Time` when `UTCDate` is missing (agreed 19 November 2026, upload mode only), with
  midnight UTC when there is no time and no date for a partial date such as `2026.??.??`; an invalid `UTCDate`
  rejects the game, while an unreadable `Date` or `Time` only means no date (or midnight). Games not separated by a blank
  line are split before parsing, so each record is stored exactly as it would be with the blank line. The same record again from the
  same user is a `duplicate` of the same id (compared on the complete stored PGN, not only the hash); another
  user's identical upload is their own game. Write order per game, under an advisory lock on (user, hash):
  SQL rows committed pending, MongoDB documents written and read back, then the three search rows and ready
  in one transaction; a failed attempt is marked failed and the next identical upload resumes it with the
  same id. A server error on one game reports that game `invalid` with "try again" and the rest carry on;
  resending is safe. Every game is parsed before a database connection is taken.
- `GET /api/leaderboard` (added 19 November 2026): ranked players from the materialized view `v_player_board`
  (migration 013), which holds one row per Lichess player, scope and period for players with at least 5 games
  there. Parameters: `sort` (`games|rating|score|change|peak|avgRating|lastPlayed|username`), `order`
  (`desc|asc`), `timeClass` (`all` or `ultrabullet|bullet|blitz|rapid|classical`), `period` (`all|14|7`: the last
  14 or 7 days counted back from the newest dataset game, since the data is historical), `minGames` (5 to 500,
  default 10), `prefix`, `limit` (1 to 100, default 25), `offset` (0 to 10,000). Returns `{total, period: {from,
  to}, items}`; each item has `rank, username, title, games, won, drew, lost, score, avgRating, ratingClass,
  rating, peak, change, mix, favouriteOpening, lastPlayed, trend`. The three rating columns refer to
  `ratingClass` (the chosen class, or the player's most played class for `all`), because a rating only means
  something inside one time class. `trend` is that class's rating line for the rows on the page only (at most
  40 points), read from `game_player` in one query. On 1M: 20 to 230 ms; the view holds 292,000 rows (149 MB)
  and refreshes in about 30 s, together with `v_player_totals`, after an import or a superuser delete.
- `GET /api/players/{username}/games`: the player's games as table rows, newest first, with `outcome`
  (`won|drew|lost`), `colour` and `timeClass` filters, `limit` (1 to 100, default 20) and `offset`. `summary`
  gives the record, score, average opponent, average length, checkmates given and taken and upsets over every
  game the filters match, not only the page. Each row has the Lichess rating change of that game.
- `GET /api/players/{username}/breakdown?by=opening|opponent|timeControl|day`: the player's games grouped one
  way (at most 1,000 groups), each with the record, score, average opponent, average length, the summed rating
  change and the last game, plus `asWhite`/`asBlack` for openings, the opponent's latest rating, the time class,
  latest and peak rating and losses on time for time controls, and the classes played for days.
- `GET /api/players/{username}` also returns `title`, `rank` (by games, from `v_player_totals`), a `summary`
  (average opponent, record against higher rated opponents, longest run of wins found with a gaps and islands
  window query, average game length, best win, busiest day, active days, how wins and losses ended), and
  `outcome`, `opponentRating` and `ratingDiff` on every `ratingHistory` point.
- `GET /api/players?prefix=&limit=25` (limit 1 to 100): Lichess players, most games first (ties by name), from
  the materialized view `v_player_totals` (migration 011): `{username, games, won, drew, lost, avgRating}`.
  `games` counts every ready game including unfinished ones; won, drew and lost count finished games (the
  rules of Levl's queries in `queries/levl_player_queries.sql`). About 2 to 4 ms on 1M, against about 700 ms
  computed live. The view is refreshed at the end of every import run and after a superuser deletes a dataset
  game (in the background after the response). Uploaded players are not listed: each upload has its own player
  rows, never merged by name (decided 19 November 2026); their games are found through game search.
- `GET /api/explorer?fen=&timeClass=&ratingMin=&ratingMax=&analysed=` (contract 6.3): for a position (default the
  start), `{scopeGames, position: {games, white, draws, black}, opening: null, moves: [{san, uci, games, white,
  draws, black, quality}], topGames}`. `scopeGames` counts all ready games passing the filters; `position.games` counts
  every game that reaches the position (including unfinished games and games ending there); each move counts
  the games that played it from there, once per game. The rating range applies to the average of both
  ratings (sum between 2 x min and 2 x max), as in game search. `topGames`: 8 games with the highest average
  rating, through `game_rating_sums` (migration 012). Positions reached by at least 1,000 games in their first
  21 plies or final position (839 on 1M) are read from the MongoDB collection `explorer_buckets` (migrations
  003 and 004, built by `database/importer/build_explorer.py`), with games reaching them later added live;
  rarer positions are counted live from `game_moves` and SQL (3 s limit, then 503 `query_timeout`). Uploaded
  ratings are at most 4,000 so every game falls in a rating band. Decrements never take a count below zero:
  on stale buckets they are skipped and logged. Both paths
  give identical counts (tested on 1M: 24 position and filter cases). On 1M: 5 to 90 ms for most requests,
  up to about 500 ms for the classical filter on the largest positions. The slowest case found by
  `database/benchmarks/explorer_bench.py` (147 cases, `results/explorer-summary.md`) is 1. e4 e5 2. Qf3 with the
  analysed filter at 1.6 s median: the time is in the PostgreSQL query that picks the 8 top-rated games, which
  has no time limit. Uploads, result
  edits and deletes update the bucket counts in the same request (about 10 ms per game); after a bulk import
  rerun the builder. Without built buckets every position is counted live.
- Explorer "common mistakes": each move's `quality` is `{games, avgLoss, avgCpLoss, inaccuracies, mistakes,
  blunders}` or `null`. `avgLoss` is what the move costs its mover on average, in win-chance points (0 to 100,
  one decimal), over the engine-analysed games that played it from this position; `avgCpLoss` the same in
  centipawns; the three counts are the games in which the move was judged an inaccuracy, mistake or blunder
  (each game in one class at most). It is read from the MongoDB collection `move_quality` (migration 005), one
  document per (position, move) with `_id: {p, m}`, by a single `find` with `$in` on the `_id`s of the listed
  moves (the `_id` index; 0.1 to 0.2 ms on 1M, counted in the `mongo` part of `Server-Timing`). The explorer's
  times did not change measurably: medians over 22 requests on six positions were 20 to 32 ms before and 16
  to 33 ms after.
  - Where the numbers come from: `analysis.move_quality_pipeline`, one aggregation over `game_analysis` that
    joins each game's first moves from `game_moves` (`$lookup`), pairs every evaluation with its move, runs
    the reusable `move_loss_stages` block, keeps each game once per (position, move) (`$group` with `$top`),
    groups all games by position and move, drops groups under the threshold and writes the rest with `$merge`.
    `database/importer/build_move_quality.py` runs it (`--min-games`, default 30) and then deletes documents
    carrying an older `built_at`, which are the pairs that no longer qualify. On 1M: 33 to 41 s for 95,002
    analysed games, 2,875 documents over 1,569 positions, 0.6 MB of data. `queries/mongo_move_quality.js` is
    the same pipeline for mongosh.
  - Rules: moves at plies 1 to 21 (the depth the explorer precomputes); a move's cost is max(0, loss), so a
    move that improved the engine's view counts as losing nothing, as in ACPL; a move is counted only when its
    ply and the ply before both have an evaluation; positions are matched by position key, so transpositions
    count together; a game that repeats a position and move counts once, with the first occurrence.
  - `quality` is `null` when no document is stored for the move or it has fewer than 10 games
    (`explorer.QUALITY_MIN_GAMES`). Ten is enough because the stored evaluations of one opening position
    hardly differ between games: on 1M the spread of a move's losses around its average is 0 for most moves
    and at most 2.3 points. For the same reason the three counts are usually all or nothing.
  - **Derived and rebuildable, like the materialized views.** Nothing keeps `move_quality` current: an upload
    with engine scores, an edit or a delete leaves it as it was until the builder is rerun (after imports,
    after `build_explorer.py`). A stale average is the only effect; the explorer never fails because of it,
    and a move that no longer has games is simply not listed. **It reflects all analysed games whatever the
    request's filters**: `timeClass`, `ratingMin`, `ratingMax` and `analysed` change the counts of a move, not
    its `quality`.
  - Old databases: without migration 005, or before the first build, every `quality` is `null` and the rest
    of the response is unchanged. A failed read of the collection is logged and answered the same way.
- **Endgame types** (served from MongoDB; `app/endgames.py`, `app/routers/endgames.py`). Every game summary
  and `GET /api/games/{id}` carries `endgame`: `{family, type}` for a game whose final position is an endgame
  (each side at most 13 points of pieces, Q 9, R 5, B 3, N 3), otherwise `null`. It is read from the
  `endgame` field of the game's `game_moves` document (MongoDB migration 006, `schema_version` 2), in the
  same read that already fetches the last move for the card, so it adds no query. A document still on
  `schema_version` 1 has no such field and gives `null`: the site works on a database where
  `database/importer/backfill_endgames.py` has not run or is half done. Rules and families:
  `database/importer/endgames.py` and `database/README.md`.
  - `GET /api/endgames` → `{total, unlabelled, families: [{family, games, typeCount, types: [{type, games}]}]}`:
    all 15 families in a fixed order (0 games when none), each with its 12 most common exact types.
    `unlabelled` is the number of documents still on version 1 (0 after the backfill). One aggregation
    (`$match` on the family, `$group` by family and type, `$group` by family with `$topN`) over the partial
    index `endgame_family_type`, index only: 383,785 keys and 0 documents on 1M, 220 to 270 ms. Because that
    is close to the 300 ms budget the answer is kept in the process for 60 seconds (1 to 3 ms when cached),
    so an upload or delete shows in the counts within a minute. No parameters (`422` for any).
  - `GET /api/endgames/games?family=&type=&limit=&cursor=` → `{items, total, nextCursor}` like `GET /api/games`:
    one page of game summaries for a family, or for one exact type inside it. `family` is required and must
    be one of the 15 names; `type` is two material signatures such as `KRPP v KRP`; `limit` 1 to 50
    (default 8); anything else, an unknown parameter or a cursor from another list is `422 validation`. A
    well-formed type that no game has gives an empty page. MongoDB picks the ids from the index, ordered by
    type and then game id (a family list is therefore grouped by exact type); the page is the part of the
    index between two keys (`limit + 2` keys, 0 documents). The summaries are then built exactly as for
    `GET /api/games`, from PostgreSQL and the last move in MongoDB, so a card is identical in both lists.
    `total` is exact and comes with the first page only (a `COUNT_SCAN`, 38 ms for the largest family).
    Measured on 1M, 25 rows: 15 to 85 ms (MongoDB 5 to 20 ms, the rest is the PostgreSQL summary read).
    The counts and totals come from MongoDB alone, so a game that is not `ready` in PostgreSQL is counted
    but not listed (a page can then hold fewer rows than `limit`).
  - This list cannot be combined with the search filters of `GET /api/games`: the label lives in MongoDB and
    the filters run in PostgreSQL, so combining them would need the label copied into PostgreSQL.
  - `503 unavailable` when MongoDB cannot be read, or when the index is missing (migration 006 not applied):
    the request then fails at once instead of scanning every game.
- `GET /api/search/suggest?q=`: up to 4 players from the same view by username prefix (`{players: [{username,
  games}]}`); fewer than 2 or more than 30 characters returns none (the search box may send long text).
- `GET /api/players/{username}`: a Lichess player by id (case insensitive), computed live from their games:
  record, first and last played, peak and latest rating, `byTimeClass` (Lichess speed rule with `ultrabullet`
  split out, `unknown` without a time control), `byColour`, `ratingHistory` (rated finished games with a time
  and rating, oldest first, the newest 2,000 at most), `openings` (top 8 by opening family, the name before the first
  colon, per colour) and `recentGames` (8 newest). `games` at the top counts unfinished games too; in
  `byColour` and `openings` it counts finished games only, so it equals won + drew + lost (Levl's opening
  rule). About 16 to 25 ms on 1M. `404 not_found` for unknown names.
- `GET /api/uploads`: the user's ready uploads as game cards, newest first (at most 1,000).
- `PATCH /api/games/{id}` `{white?, black?, result?, playedAt?}` (uploader or superuser, `403` otherwise; only
  uploaded games, since dataset players are shared): corrects the SQL record; the uploaded PGN in MongoDB
  stays as submitted, so re-uploading it is still a duplicate. A game ending in checkmate must keep the
  mating side's win. `playedAt` needs a time zone and may be `null`.
- `DELETE /api/games/{id}` (uploader or superuser; 204): hides the game (pending), deletes its MongoDB move
  and analysis documents, then deletes the SQL row, which cascades participants, playlist entries with their
  notes and search rows, and removes the upload's own player rows. Interrupted part way, the game stays
  hidden and a repeated delete finishes; `GET /api/uploads` lists only ready games, so the frontend keeps the
  id to retry (re-uploading the same PGN instead restores the game with its playlist entries).
- Move filters use the `game_move_tokens` table (migration 006): one token per ply, so they combine with
  every other filter, sort and cursor in one SQL query and counts stay exact. A line matches games whose
  first moves are exactly those moves (transpositions excluded); `turnMove` must be written as standard SAN
  with minimal disambiguation (`Nd2`, not `Nbd2`, when only one knight can move there). Games that do not
  start from the standard position never match a move filter. Pages collect token matches through the GIN
  index when there are at most 20,000 of them, otherwise the planner walks the sort order
  (`_move_page_where` in `app/search.py`).
- The position filter uses `game_positions` (migration 007: 64-bit hashes of the positions after plies 0 to 20
  and of the final position) and, for positions reached only later, the MongoDB index `position_ply_lookup`
  (MongoDB migration 002), whose few matching games join the same SQL query. A position found after move 10
  in more than 20,000 games returns `503 query_timeout` (none in the 1M dataset was close). A 64-bit hash can
  in principle match a different position; the chance for one search is about 1 in 300 billion.
- Game length uses `game_move_tokens.ply_count` with the index from migration 008. Full moves are
  ceil(plies / 2), which equals the card's `moveCount` for games from the standard start (all imported games;
  an uploaded game from a custom FEN can differ). At most 20,000 games in the range are collected first,
  otherwise the planner walks the sort order, as for move filters.
- The shortest and longest sorts walk the migration 008 index. On the first page the exact total is computed
  first; at most 2,000 games are collected and sorted directly (top rated pages use the same rule). A page
  sorted from collected matches marks its cursor when the collect took under 200 ms, so the next page
  collects without walking first; a broad search that collected once goes back to walking. Otherwise a walk that takes over 200 ms
  (matches sparse in length order) is cancelled and the matching games are collected instead (`_length_rows`).
  Measured on 1M: sparse first pages about 10 ms; later pages of sparse searches up to about 0.8 s
  (longest, blitz, rating 2600+; most of it is the average rating filter itself).
- `endedBy` uses the card rule below with `game_endings.ends_in_mate` (migration 009: whether the final
  position is checkmate). All selected labels go into one EXISTS on `game_endings`; labels decided by the
  result alone (`draw`, or every decisive label) need no lookup. A ready game without a `game_endings` row
  or MongoDB document (prevented by the importers and the backfill check) would match no label.
- `text` (2 to 100 characters) matches games where either player's username starts with the text (case
  insensitive) or the opening name contains it, the union of the search box suggestions. At most 20,000
  candidate games are collected by id; otherwise counts use one OR condition with a hashed player subquery
  and pages check each visited game's two players (the id list is cast to `int8[]` to match `player_id`, so
  PostgreSQL hashes it). Accents are significant in opening names (`grunfeld` does not find `Grünfeld`);
  ignoring them would need the `unaccent` extension. Uploaded players are matched by scanning the uploaded
  players' names, fine at coursework scale. Unknown parameters return `422`.
- The PostgreSQL pool disables server-side prepared statements (`prepare_threshold=None`), so every search is
  planned with its own values; with prepared statements a broad text count switched to a generic plan after
  five runs and went from 54 ms to 5 s.
- Time class uses the Lichess rule (base + 40 x increment seconds; under 180 bullet, under 480 blitz,
  under 1500 rapid, otherwise classical); ultrabullet counts as bullet. `endedBy` is `draw` for drawn results,
  `checkmate` when the final position is mate, `time` for Time forfeit, `resignation` for other decisive Normal
  endings, otherwise `other`; the raw `termination` is also returned.
- Top rated pages either walk the rating index from the top or collect matching games and sort them,
  chosen per request (see `rating_method` in `app/search.py`); a walk slower than 500 ms falls back to
  collecting. Both give the same order and cursors.
- A search slower than 5 s is cancelled with `503 query_timeout`.

## Tests

Offline tests need no database. Database tests need a separate, empty test database with the final schema, created
from the setup files in `database/setup/` (`USER_MANUAL.md` section 11) or by applying PostgreSQL migrations 001 to
015 and MongoDB migrations 001 to 006, and `CHESSMASTER_TEST_PG_DSN` set in `backend/.env`; otherwise they are
skipped.
Tests delete only the accounts they create (usernames starting `tst_`).

```bash
cd backend
.venv/bin/python -m pytest -q
```
