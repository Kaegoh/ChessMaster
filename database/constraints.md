# Constraints and why each one exists

This lists every integrity rule the databases enforce themselves, as they stand after PostgreSQL migrations
001 to 015 and MongoDB migrations 001 to 006. It was taken from the live schema (`pg_constraint`, `pg_trigger`,
`pg_indexes` and the collection validators), so it matches what is running, not only what the migration files
say. Rules the application enforces instead are listed at the end.

The reasoning behind most of them is the same: the data arrives from three places (the Lichess importer, user
uploads, and edits through the site), and a rule that lives in the database holds for all three, including
scripts and manual fixes that never pass through the backend.

## 1. PostgreSQL

### 1.1 Keys

| Table | Primary key | Why this key |
|---|---|---|
| `users` | `user_id` | Surrogate key, so a username could change without touching playlists and uploads |
| `players` | `player_id` | A chess player is not an account. Uploaded games name players who have no Lichess identity, so the Lichess id cannot be the key |
| `opening` | `opening_id` | Surrogate for the pair (ECO code, name), which is long and repeated on every game |
| `tournament` | `tournament_id` | Surrogate for (source, event kind, source id) |
| `time_control` | `time_control_id` | Surrogate for the notation, added in migration 002 so the base and increment are stored once (BCNF) |
| `games` | `game_id` (text) | The Lichess id for imported games and a generated `UPL…` id for uploads. It is the shared identifier with MongoDB, so it has to be stable and meaningful outside PostgreSQL |
| `game_player` | (`game_id`, `color`) | A game has exactly one White and one Black. Keying on colour makes a second White impossible |
| `playlist` | `playlist_id` | Surrogate, so a playlist can be renamed |
| `playlist_game` | (`playlist_id`, `game_id`) | A game is in a playlist once, which is also what gives "one note per game" |
| `app_session` | `token_hash` | Lookup is always by the token, and storing only its hash means a leaked table does not give working sessions |
| `game_move_tokens`, `game_positions`, `game_endings`, `game_rating_sums` | `game_id` | One derived row per game |
| `explorer_pending` | `op_id` (identity) | Operations must be applied to MongoDB in the order they were recorded |

### 1.2 Foreign keys and what happens on delete

| From | To | On delete | Why |
|---|---|---|---|
| `games.opening_id` | `opening` | RESTRICT | An opening that games still use cannot be removed |
| `games.time_control_id` | `time_control` | RESTRICT | Same for time controls |
| `games.tournament_id` | `tournament` | RESTRICT | Same for tournaments |
| `games.uploaded_by` | `users` | RESTRICT | An account cannot be deleted while it owns uploads. This forces a decision about the uploads first instead of silently orphaning or deleting them |
| `game_player.game_id` | `games` | CASCADE | Participants have no meaning without the game |
| `game_player.player_id` | `players` | RESTRICT | A player with recorded games cannot be removed |
| `playlist.user_id` | `users` | CASCADE | Playlists are private to their owner |
| `playlist_game.playlist_id` | `playlist` | CASCADE | Deleting a playlist removes its entries and notes, never the games |
| `playlist_game.game_id` | `games` | CASCADE | Deleting a game removes it from every playlist (task 20) in the same statement |
| `app_session.user_id` | `users` | CASCADE | Sessions end with the account |
| `game_move_tokens`, `game_positions`, `game_endings`, `game_rating_sums` `.game_id` | `games` | CASCADE | Derived search rows can never outlive their game, so a deleted game cannot appear in a search |

`explorer_pending.game_id` deliberately has **no** foreign key: a "delete" operation has to stay in the table
after its game row is gone, until MongoDB has been updated.

There is no foreign key between PostgreSQL and MongoDB. That link is kept by `games.import_state`
(section 1.5) and by the application.

### 1.3 Uniqueness

| Rule | Where | Why |
|---|---|---|
| Usernames are unique ignoring case | unique index on `lower(users.username)` | `Mark` and `mark` would be indistinguishable to other users, and login is by username |
| One player per Lichess id | `players.lichess_id` UNIQUE | Importing the same player twice must reuse the row. Uploaded players have NULL here, and NULLs do not collide |
| One opening per (ECO, name) | `opening` UNIQUE NULLS NOT DISTINCT (`eco`, `name`) | Stops duplicate openings. NULLS NOT DISTINCT matters because games without an ECO code would otherwise each create a new "unknown" row |
| One tournament per (source, event kind, source id) | `tournament` UNIQUE | Same reason |
| One row per time control notation | `time_control.notation` UNIQUE | Same reason |
| A player appears once in a game | `game_player` UNIQUE (`game_id`, `player_id`) | Nobody plays themselves |
| Playlist names are unique per owner, ignoring case | unique index on (`user_id`, `lower(name)`) | Task 18. Different users may reuse a name |
| The same user uploading the same PGN gets the same game | partial unique index on (`uploaded_by`, `content_hash`) where `source = 'upload'` | Task 19. The index is partial because Lichess games have no uploader, and two different users may upload the same PGN |
| One row per player in `v_player_totals`; one per (player, scope, period) in `v_player_board` | unique indexes | Required for `REFRESH MATERIALIZED VIEW CONCURRENTLY`, which lets the site keep reading during a refresh |

### 1.4 CHECK constraints

| Table | Rule | Why |
|---|---|---|
| `users` | `username` matches `^[A-Za-z0-9_-]{3,20}$` | Usernames appear in URLs and are compared ignoring case; this keeps out spaces, look-alike characters and empty names |
| `users` | `password_hash` not blank | An account with no hash could never log in, or worse, might match an empty comparison |
| `users` | `role` is `user` or `superuser` | Authorisation branches on this value. An unknown role must be impossible, not treated as a default |
| `players` | `username`, `source` not blank; `country_code` NULL or not blank | Blank strings would act as a second kind of "missing" beside NULL |
| `players` | `lichess_id` NULL, or non-empty and lower case | Lichess ids are case-insensitive. Storing them lower case makes the UNIQUE constraint case-insensitive too |
| `players` | a Lichess player must have a `lichess_id` | Without it the importer could not find the player again and would create duplicates |
| `opening` | `eco` matches `^[A-E][0-9]{2}$`; `name` not blank | ECO range search (`B20` to `B99`) compares codes as text and only works if every code has this shape |
| `tournament` | `event_kind`, `source`, `source_tournament_id` not blank; `name` NULL or not blank | As for players |
| `time_control` | `notation` not blank; `base_seconds` ≥ 0; `increment_seconds` ≥ 0 | No negative clocks |
| `time_control` | if the notation is `N+M` then base = N and increment = M; otherwise both are NULL | Base and increment are derived from the notation. This stops the two from disagreeing, which would put a game in the wrong time class (bullet, blitz, …) |
| `games` | `game_id`, `source` not blank | |
| `games` | `result` is `1-0`, `0-1`, `1/2-1/2` or `*` | The four PGN results. Every win-rate query groups on this column |
| `games` | `import_state` is `pending`, `ready` or `failed` | See 1.5 |
| `games` | `content_hash` is 64 lower-case hex characters | It is a SHA-256 of the PGN, compared with the same hash stored in MongoDB to confirm both databases hold the same game |
| `games` | an upload must have `uploaded_by` | Edit and delete rights depend on the uploader. An upload with no owner could be changed by nobody except a superuser |
| `game_player` | `color` is `white` or `black`; `rating` ≥ 0; `title_at_game` NULL or not blank | |
| `playlist` | `name` not blank, trimmed, at most 100 characters | Trimmed so that `"Mates"` and `"Mates "` cannot both exist under the uniqueness rule |
| `playlist` | `description` NULL, or trimmed, non-empty and at most 500 characters | One representation of "no description" (NULL), and a bounded size |
| `playlist_game` | `note` NULL, or non-empty and at most 2,000 characters | Same |
| `app_session` | `token_hash` is exactly 32 bytes | It is a SHA-256 digest; anything else is a bug |
| `app_session` | `expires_at` after `created_at` | A session cannot be born expired |
| `game_move_tokens` | `ply_count` ≥ 0 | |
| `game_move_tokens` | `tokens` is NULL, or a one-dimensional array with one entry per ply (up to 1,023) in ply order (`move_tokens_in_ply_order`) | The move filters use array containment on this column. A token out of order or missing would silently give wrong search results, so the shape is checked on write |
| `game_positions` | `hashes` is a one-dimensional array of 1 to 22 values with no NULL | The start position plus up to 21 plies. A NULL or an empty array would make a game unfindable by position |
| `game_rating_sums` | `rating_sum` ≥ 0 | |
| `explorer_pending` | `game_id` not blank; `reason` is `upload`, `edit` or `delete`; `updates` is a JSON array | The drain step applies `updates` to MongoDB without re-validating it, so the shape is fixed here |

Most columns are also NOT NULL; those are in the migration files and are not repeated here. The nullable
columns are the ones where "unknown" is a real value in the source data: ratings (unrated or anonymous
players), ECO and opening, time control, tournament, title, country.

### 1.5 Non-standard constraints (triggers)

| Rule | How | Why |
|---|---|---|
| **A game marked `ready` has exactly two participants** | Constraint triggers `games_ready_participants` and `game_player_ready_participants`, both DEFERRABLE INITIALLY DEFERRED, calling `require_ready_participants()` | "Exactly two rows in another table" cannot be written as a CHECK or a foreign key. It is deferred to commit time because the game and its two participants are inserted in separate statements; checking after each statement would reject every valid import |
| Participant changes and readiness changes cannot interleave | BEFORE trigger `game_player_lock` locks the parent `games` row (`FOR UPDATE`, in id order) | Without the lock, one transaction could remove a participant while another marks the game ready, and both deferred checks would pass on their own snapshot. Locking in id order avoids deadlocks |
| `playlist.updated_at` is always current | Triggers `playlist_touch` and `playlist_game_touch` | "Recently updated" ordering stays right even if a row is changed outside the backend |
| Upload ids cannot wrap around | Sequence `upload_game_number`, 0 to 65,535, NO CYCLE | A wrapped sequence would reissue an id that an existing game and its MongoDB documents already use. Running out raises an error instead |

`import_state` is what stands in for a cross-database transaction. A game is inserted as `pending`, its moves
and analysis are written to MongoDB, and only then is it set to `ready`. Every query the site runs filters on
`ready`, so a game whose MongoDB half is missing is never shown.

## 2. MongoDB

MongoDB has no foreign keys or CHECK constraints. The equivalent is a JSON Schema validator on each
collection, with `validationLevel: "strict"`, so a document that breaks the schema is rejected on insert and on
update.

| Collection | Rule | Why |
|---|---|---|
| `game_moves`, `game_analysis` | `_id` is the PostgreSQL `game_id` | The shared identifier. `_id` is unique by definition, so a game cannot have two move documents |
| both | `additionalProperties: false` at every level | A misspelt field name is rejected, not stored beside the real one |
| `game_analysis` | `schema_version` is 1 | A later change of shape can be detected per document |
| `game_moves` (migration 006) | `schema_version` is 1 or 2 (an int) | The collection holds two document versions while the endgame backfill runs; each document says which it is |
| `game_moves` version 1 | no `endgame` field (`oneOf` branch: `schema_version` 1 and `not: {required: ["endgame"]}`) | Documents written before migration 006 stay valid exactly as they were, and nothing can add the field without also raising the version |
| `game_moves` version 2 | `endgame` is required: null, or an object with exactly `family` (one of the 15 family names), `type` (`^KQ*R*B*N*P* v KQ*R*B*N*P*$`), `white` and `black` (`^KQ*R*B*N*P*$`) | A version 2 document always answers "which endgame, if any". A misspelt family or a signature out of piece order is rejected, so grouping by family or type cannot split one group in two |
| both | `content_hash` is 64 lower-case hex characters | Compared with `games.content_hash` to confirm both databases hold the same game |
| `game_moves` | `initial_fen`, `original_pgn` and `moves` are required | The viewer, the explorer and PGN export each depend on one of them |
| `game_moves.moves[]` | `ply` ≥ 1, `move_number` ≥ 1, `color` is `white` or `black`, `san` not blank, `uci` matches `^[a-h][1-8][a-h][1-8][qrbn]?$`, `position_before` required, `clock_ms` NULL or ≥ 0 | Every move can be replayed and searched. The UCI pattern rejects anything that is not a from-square, to-square and optional promotion |
| `game_analysis` | `source` is `pgn`; `score_perspective` is `white` | All evaluations are from White's side. Mixing perspectives would flip the evaluation graph for some games |
| `game_analysis` | `evaluations` has at least one item | A game with no evaluations has no analysis document at all, which is how "has analysis" stays meaningful |
| `game_analysis.evaluations[]` | each item has exactly one of `cp` or `mate` | An engine score is either a centipawn value or a forced mate, never both |
| `move_quality` (migration 005) | `_id` is exactly `{p, m}`: a non-blank position key and a UCI move; `san`, `games` ≥ 1, `avg_loss` 0 to 100, `avg_cp_loss` 0 to 2000, the three judgement counts ≥ 0 and `built_at` (a date) are all required; `additionalProperties: false`; `inaccuracies + mistakes + blunders` ≤ `games` | One document per position and move, by `_id`. The collection is derived (rebuilt by `build_move_quality.py` with `$merge`), so the validator is what stops a changed pipeline from storing a different shape or an impossible average, and `built_at` is what lets a rebuild remove documents that no longer qualify |

Indexes that act as constraints: none beyond `_id`. The position index (`position_ply_lookup`, migration 002),
the explorer collections and the two partial indexes of migration 006 (`endgame_family_type`,
`schema_v1_pending`) exist for speed only. The validator does not check that `endgame` agrees with the moves:
that comes from one function (`database/importer/endgames.py`) used by every writer, and
`backfill_endgames.py --audit` recomputes and compares every stored value.

## 3. What the application enforces, and why not the database

| Rule | Where | Why it is not a database constraint |
|---|---|---|
| Only the uploader or a superuser may edit or delete an upload; only the owner may see or change a playlist | `backend/app/routers/` | It depends on who is asking, which the database does not know. All requests use one database role |
| Passwords are hashed with a strong algorithm | `backend/app/security.py` | The database can check the hash is present, not how it was made |
| A game exists in both databases or neither | `import_state`, then `backend/app/uploads.py` for deletion | No transaction spans the two systems. The order of writes and the `pending` state make a half-written game invisible |
| Explorer counts in MongoDB match the games in PostgreSQL | `explorer_pending` (migration 014) and `backend/app/explorer.py` | Same reason. The change is recorded in PostgreSQL in the same transaction as the game, then applied to MongoDB exactly once, so a crash in between is repaired on the next start |
| The derived search tables match the MongoDB moves | The importers and `database/importer/backfill_search_tables.py`, which ends with a completeness check | They are computed from MongoDB documents by replaying the game, which SQL cannot do |
| A registered user gets the `user` role | `backend/app/routers/auth.py` | The CHECK only limits the allowed values. Superusers are created by `backend/scripts/create_superuser.py` |
