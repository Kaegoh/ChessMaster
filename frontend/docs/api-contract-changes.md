# API contract: changes for sign-off

Date: 19 November 2026.

This is the list of every difference between the API contract as it stood on GitHub
(`frontend/docs/design.md`, section 6) and the contract as it stands now. It is for group
task 1, "Review the frontend API contract and agree changes".

Section 6 was rewritten to describe what the backend does today. It was compared against,
in this order:

1. the backend code (`backend/app/routers/*.py`, `search.py`, `games.py`, `explorer.py`,
   `uploads.py`, `errors.py`, `main.py`, `security.py`, `deps.py`);
2. `backend/README.md`;
3. the frontend client (`frontend/src/api/client.ts`, `types.ts`);
4. read-only requests to the running backend on the 1M-game database, for the public GET
   endpoints.

Signed-in endpoints (playlists, uploads, edit, delete) were checked from the code only; no
account was created and nothing was written. `GET /games/:id/pgn` was added during the
check; it is documented from its agreed description and was confirmed with one request once
it was running.

"Needs a group decision" is *yes* where the backend made a choice the old contract did not
contain and that changes what a user or a marker sees. *No* means the row only records a
detail the old contract left open, or an addition that takes nothing away.

## Changes

| # | Endpoint | What changed | Why | Needs a group decision? |
|---|---|---|---|---|
| 1 | All | Table of every error status and `code` added. New codes: `unauthenticated`, `forbidden`, `method_not_allowed`, `playlist_name_taken`, `payload_too_large`, `unsupported_media_type`, `internal`, `data_inconsistent`, `query_timeout`, `unavailable`, `upload_ids_exhausted`. | The old text said "a sensible HTTP status" and named three codes. | no |
| 2 | All | "Signed out" is `401 unauthenticated` on a call outside `/auth`, not any `401`. | A failed login is also `401` (`invalid_credentials`); the client already makes this distinction. | no |
| 3 | All | A request body over 4 MB is `413 payload_too_large`. | Refused before it is read, so a client cannot make the server hold a huge body. | yes |
| 4 | All | A POST, PUT, PATCH or DELETE with a body that is not `application/json` is `415`. | Blocks plain cross-site form posts. | no |
| 5 | All | An unknown query parameter, a parameter given twice, or an unknown body field is `422 validation`. | Backend validation. | no |
| 6 | All | Date-time format stated (UTC, `Z`). `Server-Timing` header stated: `pg`, `mongo` and `app`. | Section 5.10 asked for the header; the backend sends it on every response. | no |
| 7 | `GET /health` | Added to the contract: `{ postgres, mongo }`, `200` or `503`. | Existed in the backend, not in the contract. | no |
| 8 | `GameSummary` | `timeControl`, `timeClass` and `playedAt` can be `null`. | Uploads without those PGN headers. | no |
| 9 | `GameSummary` | `moveCount` and `finalFen` can be `null` (only when a game's moves document is missing). | The backend reports the fault and still returns the page. | no |
| 10 | `GameSummary` | New field `termination` (raw PGN value). | Returned beside `endedBy`. | no |
| 11 | `GameSummary` | Stated: id form and length, the `timeClass` rule, the `endedBy` rule, `isMine` false when signed out. | Left open before. | no |
| 12 | `GameDetail` | New field `evaluations`. `moves` have no check marks. | Engine scores in the game viewer (added 19 November 2026). | no |
| 13 | `Page`, `GET /games` | `total` is `number \| null`: exact on the first page, `null` on pages fetched with a cursor. | The exact count is computed once. | yes |
| 14 | `POST /auth/register` | Returns `201`. Username and password limits stated (password 8 to 128). Other body fields are `422`. `409 username_taken`. | Backend validation. | no |
| 15 | `POST /auth/login` | Field limits stated; over the limit is `422`, not `401`. Username found ignoring case. | Backend validation. | no |
| 16 | `POST /auth/logout`, `GET /auth/me` | Logout is `204` signed in or not. `me` is `401 unauthenticated`. | Backend behaviour. | no |
| 17 | Session | Cookie stated: `cm_session`, `Path=/api`, `SameSite=Lax`, 7 days by default, `Secure` by setting. `user.id` is a number. | Left open before. | no |
| 18 | `GET /explorer` | Parameter table: `fen` up to 100 characters (full FEN or four fields), `ratingMin`/`ratingMax` 0 to 4000 on the average rating, `analysed` `true` or `false`; `422` cases. | Left open before. | no |
| 19 | `GET /explorer` | En passant rule is confirmed, no longer "to be confirmed". The backend accepts either form of the key. | Importer and backend use the same key. | no |
| 20 | `GET /explorer` | `opening` is always `null`. | Opening names are resolved on the frontend. | yes |
| 21 | `GET /explorer` | Stated: `Tally.games` includes unfinished games; `position` includes games that end in the position; `moves` ties ordered by `uci`; `san` without check marks. | Backend behaviour. | no |
| 22 | `GET /explorer` | `503 query_timeout` for a position that cannot be counted live (over 50,000 games or over 3 s). | Rare positions are counted live. | no |
| 23 | `GET /games`, `GET /games/count` | New filter `exact` (whole username for `player` and `opponent`). | Player page links and uploaded names. | no |
| 24 | `GET /games`, `GET /games/count` | Filter table with values, limits and defaults for every parameter. Notable: `side` default `either`; `opponent` alone matches either side; ECO prefix rules; `line` up to 200 plies; `turn` 1 to 512; ratings 0 to 4000; `movesMin`/`movesMax` 0 to 10000; `text` 2 to 100 characters; text fields up to 100 characters; dates are UTC days, inclusive. | Left open before. | no |
| 25 | `GET /games` | Paging stated: `sort` default `newest`; `rating` sorts by the higher of the two ratings; `limit` 1 to 50, default 8; cursor is opaque and tied to the sort; no offset. | Left open before. | no |
| 26 | `GET /games/count` | Returns `{ total, capped }`, not `{ total }`. Counting stops above 10,000. Does not accept `sort`, `limit` or `cursor`. | Keeps the live count fast. | yes |
| 27 | `GET /games`, `GET /games/count` | `503 query_timeout` over 5 s, or for a `fen` reached after move 10 by more than 20,000 games. | Search time limit. | no |
| 28 | `GET /games/:id` | `404 not_found` and `500 data_inconsistent` stated. | Backend behaviour. | no |
| 29 | `GET /games/:id/pgn` | New endpoint: the PGN as imported or submitted, as a download. | PGN panel in the game viewer (5.5). | yes |
| 30 | `GET /search/suggest` | `q` under 2 or over 30 characters returns no players (`200`). Lichess players only. | The search box sends any text. | no |
| 31 | `GET /players` | `limit` 1 to 100, `prefix` up to 30 characters, `avgRating` can be `null`, ties by name, no paging. | Left open before. | no |
| 32 | `GET /players`, `GET /leaderboard`, `GET /search/suggest`, `GET /players/:username` | Lichess players only; uploaded players are not listed and have no page. | Each upload has its own player rows, never merged by name (README: decided 19 November 2026). | yes |
| 33 | `GET /leaderboard` | New endpoint: ranked players with sort, order, time class, period, minimum games, prefix; offset paging. | Players page. | no |
| 34 | `GET /players/:username` | New fields: `title`, `rank`, `summary`; `outcome`, `opponentRating`, `ratingDiff` on each `ratingHistory` point. | Player page. | no |
| 35 | `GET /players/:username` | `firstPlayed` and `lastPlayed` can be `null`. `byTimeClass` can hold `unknown`. `ratingHistory` is rated finished games, at most the newest 2,000. `games` counts unfinished games at the top, finished only in `byColour` and `openings`. Name matched ignoring case. | Backend behaviour. | no |
| 36 | `GET /players/:username/games` | New endpoint: the player's games as rows, with filters, a summary and offset paging. | Player page. | no |
| 37 | `GET /players/:username/breakdown` | New endpoint: games grouped by opening, opponent, time control or day. | Player page. | no |
| 38 | `GET /playlists` | Each playlist also has `description`, `updatedAt`, `noteCount`, `results`, `openings`. Order: newest created first. | Playlists rebuild (migration 015). | no |
| 39 | `POST /playlists` | Accepts `description`. Returns `201` and the playlist without `gameCount` or `preview`. `409 playlist_name_taken`; `404` for an unknown `gameId`. | Playlists rebuild. | no |
| 40 | `GET /playlists/:id` | Also `description` and `updatedAt`. Items newest added first. | Playlists rebuild. | no |
| 41 | `PATCH /playlists/:id` | Body is `{ name?, description? }` with at least one, not `{ name }`. `409 playlist_name_taken`. | Description edited in place. | no |
| 42 | `PUT /playlists/:id/games/:gameId` | Body is optional. An omitted note keeps the stored one; a blank note clears it; at most 2,000 characters. `404` for an unknown game. | Backend behaviour. | no |
| 43 | `DELETE /playlists/:id/games/:gameId` | `404` when the game is not in the playlist. | Backend behaviour. | no |
| 44 | `GET /playlists/containing` | New endpoint: for 1 to 100 game ids, the user's playlists that hold each. | Bookmarks on a page of games. | no |
| 45 | Playlists, all calls | Another user's playlist is `404`, not `403`. A superuser can open and change any playlist by id. Name 1 to 100 characters, unique per owner ignoring case; description up to 500. | So playlists are not revealed. | yes |
| 46 | `GET /games/:id/playlists` | `404` for an unknown game. | Backend behaviour. | no |
| 47 | `POST /uploads` | Limits: 100 games and 2 MB of PGN per request, 2,000 plies per game. Over a request limit is `422` for the whole request. | Agreed upload rules (README, 18 November 2026); the frontend batches larger files. | yes |
| 48 | `POST /uploads` | Stated: `index` from 0; when `message` and `game` are present; what `duplicate` covers; ids of the form `UPL:0A1F`; `503 upload_ids_exhausted`. | Left open before. | no |
| 49 | `GET /uploads` | Newest first, at most 1,000. | Backend behaviour. | no |
| 50 | `PATCH /games/:id` | Only uploaded games can be edited (`403` for an imported game, for a superuser too). At least one field. Names 1 to 50 printable characters. A game ending in checkmate keeps the mating side's win. `playedAt` needs a time zone and may be `null`. `503 unavailable`. | Imported players are shared by many games; the result must agree with the moves. | yes |
| 51 | `DELETE /games/:id` | A superuser can delete any game, imported ones included. `503 unavailable` when MongoDB cannot be read. | Backend behaviour. | yes |
| 52 | `GET /games/:id/analysis` | New (19 November 2026): per-move judgements (inaccuracy, mistake, blunder), win chance lost and time spent, with accuracy, average centipawn loss and clock figures per side, and the three biggest win-chance swings (`criticalMoments`). Computed by a MongoDB aggregation pipeline with Lichess's formulas. | Gives MongoDB an analytics job; the viewer marks moves and shows time per move. | no |
| 53 | `GET /players/:username/analysis` | New (19 November 2026): accuracy, average centipawn loss, error counts, move-quality distribution, game phases and a per-game series over the player's analysed games (newest 1,000). The game list and colours come from PostgreSQL, the figures from one MongoDB aggregation. | The player page's Analysis tab. | no |
| 54 | `GET /explorer` | New (19 November 2026): every move has `quality`, `{ games, avgLoss, avgCpLoss, inaccuracies, mistakes, blunders }` or `null`: the average win chance the move costs in engine-analysed games. It ignores the request's filters and is `null` under 10 analysed games or when the collection is not built. | "Cost" column in the explorer (5.2), from the MongoDB collection `move_quality`. | no |
| 55 | `GameSummary`, `GameDetail` | New (19 November 2026): `endgame`, `{ family, type }` or `null`: the material left in the final position when it is an endgame (each side at most 13 points of pieces). `null` also for a game not labelled yet. | Read from the game's MongoDB moves document (`schema_version` 2) in the read the card already makes. | no |
| 56 | `GET /endgames` | New (19 November 2026): the 15 endgame families with game counts, number of exact types and the 12 most common types; `unlabelled` games still to be labelled. Cached for 60 seconds. | One MongoDB aggregation over an index (about 250 ms on 1M). | no |
| 57 | `GET /endgames/games` | New (19 November 2026): a cursor page of game summaries for one family or exact type (`family`, `type`, `limit`, `cursor`), ordered by type then game id, `total` on the first page. Takes none of the `GET /games` filters. | The label lives in MongoDB; combining it with the SQL filters would need it copied into PostgreSQL. | no |

57 differences; 10 need a group decision (rows 3, 13, 20, 26, 29, 32, 45, 47, 50, 51).

## Open questions for the group

1. Rows 13 and 26: is `total: null` after the first page, and a live count that stops at
   "10,000+", acceptable for the Games page and the demo?
2. Row 20: keep `opening` in the explorer response (always `null`) or remove it from the
   backend and the frontend type?
3. Row 29: an edited upload still downloads its PGN as first submitted. Accept, or should
   the PGN panel say so?
4. Row 32: confirm that uploaded players have no player page and do not appear in the
   players list, the leaderboard or the suggestions.
5. Rows 50 and 51: confirm the rights. Only uploads can be edited; a superuser can delete
   imported games (the player totals are refreshed afterwards).
6. Row 45: confirm `404` for another user's playlist and superuser access to any playlist.
7. Rows 3 and 47: confirm the upload limits (100 games, 2 MB, 2,000 plies) and the 4 MB
   body limit.
8. Who updates the frontend types and the backend README where they differ from the code
   (found during the check, not changed; reported separately)?
