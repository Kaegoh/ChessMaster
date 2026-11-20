# ChessMaster frontend: design

Date: 2026-11-11
Status: approved by frontend owner; API contract open for team review
Owner: frontend (Group 38, INF2003)

## 1. Intent

ChessMaster is a study tool for historical Lichess games. A player types a move or a
line, sees what was actually played next and how often, and opens real games that
followed it. The frontend is the part the markers see, and it is what the rest of the
team wires their PostgreSQL and MongoDB work into.

The immediate need: a frontend pushed to git that **runs on a fresh clone with no
backend**, looks and behaves like the approved mockup, and makes it obvious to the
backend, SQL and NoSQL owners what each screen needs from them. As each endpoint is
built, the team flips that part from mock data to the real API and sees it work.

The approved look and behaviour is the mockup at
`frontend/docs/mockup/chessmaster-mockup.html` (open it in a browser). It is a single
throwaway HTML file. It is the visual and behavioural reference, not code to keep.

## 2. Goals, non-goals, anti-goals

**Goals**

- Every screen in the mockup, built as a real app: home with search, opening explorer,
  game search and results, game viewer, players list, player page, sign in and
  registration, playlists with notes, PGN upload, and an API log.
- Runs fully against built-in mock data after `npm install && npm run dev`.
- One typed API contract (section 6) that the mock and the real backend both satisfy.
  Switching is a config change, per feature area.
- The same visual design and motion as the mockup.

**Non-goals**

- Puzzles, live play, running an engine, searching by pasted FEN. (Showing the engine scores already
  stored with analysed games was added on 19 November 2026, see 5.5.)
- A superuser/admin screen.
- Phone-first polish. Layout must not break at narrow widths, but desktop is the target.
- Building the backend. This document only states what the frontend calls.

**Anti-goals** (these make it a failure even if it works)

- A frontend that only works when all three other parts are finished.
- Screens that silently show mock data when the app is set to use the real API.
- Board colours clashing with the interface (see section 4).

## 3. How it gets made (decided)

Scope: frontend only; username and password accounts; the page set above.

Stack decisions:

- **React 18 + Vite + TypeScript.** Not Next.js: the backend is a separate REST API, so
  server rendering adds a second server for no benefit, and Vite is simpler to run for
  the user manual.
- **React Router** for pages. **TanStack Query** for fetching, caching and loading states.
- **chess.js** for chess rules (legal moves, SAN, FEN). The mockup uses it already.
- **Own `Board` component**, ported from the mockup (an 8×8 CSS grid with SVG pieces,
  last-move and checkmate highlights, an arrow overlay, click-to-move). No board library.
- **Plain CSS** with the mockup's custom properties, in CSS modules or one global
  stylesheet per the builder's preference. No Tailwind, no component library.
- **Vitest** for unit tests of pure logic. No end-to-end test suite.
- **Location:** a `frontend/` folder at the root of the team repository, so the backend
  can sit beside it.
- **Piece images:** the Lichess "cburnett" SVG set, as in the mockup. It is GPL-licensed;
  keep the attribution in the README.

## 4. Visual design

Take values from the mockup's `:root` block. The rules that matter:

- Page: pale cool grey gradient (`#f4f5f8` to `#e6e8ef`), near-black text `#101216`.
- Surfaces are translucent white cards with a 1px hairline (`rgba(16,24,48,.08)`), never
  a hard white border. Inputs and chips are borderless "wells" (`rgba(16,24,48,.045)`).
- Accent blue `#2f6bf0` means "a control" or "selected", or "you" on the player page. It
  never appears on a board.
- Board squares are warm wood (`#ecd9b9` / `#b88c64`). Last move is amber, the suggested
  move arrow is green, a checkmated king has a red glow. None of those colours are used
  by interface chrome.
- Game results use white / grey / near-black segments (white wins, draw, black wins),
  not green and red.
- A player's own record uses blue / grey / faint (won, drew, lost).
- The opening explorer sits in a "window" frame with three traffic-light dots, as in
  the reference design.

Motion, as in the mockup: headings reveal word by word (fade, de-blur, slight rise);
cards and panels fade and de-blur in when scrolled into view, staggered; the search box
grows smoothly to show suggestions or the advanced form; pieces that changed pop in; the
arrow cross-fades. All motion is disabled under `prefers-reduced-motion`.

Lesson from the mockup: do not reuse one class name for two meanings (a reveal class
named `in` collided with the input class `in`). CSS modules avoid this.

## 5. Pages and behaviour

Routes use the browser history API (not hash routes).

| Route | Page |
|---|---|
| `/` | Home: hero search, popular first moves, opening explorer, eight games to study |
| `/games` | Games: every game behind a filter rail, as a table or as boards (added 19 November 2026) |
| `/players` | Most active players, with a find box |
| `/players/:username` | Player statistics |
| `/playlists` | The signed-in user's playlists |
| `/playlists/:id` | One playlist with per-game notes |
| `/upload` | PGN upload and "your uploads" |

The game viewer and the sign-in form are modal dialogs over the current page. Explorer
state lives in the URL query (`/?line=e4+e5+Nf3`) so a position can be shared and the
back button works. A game search lives in the address of the Games page
(`/games?player=...&timeClass=bullet`, section 5.3); older `/?s=...` links redirect there.

### 5.1 Hero search

One input. As the user types:

- If the text parses as legal moves from the starting position, show the line (opening
  name, game count) and the most played next moves, each with % played, game count and
  result bar. Enter or click opens it in the explorer.
- Otherwise, with 2+ characters, show matching openings (by name or ECO prefix), matching
  players (by username prefix), and a final "search all games for this text" row.
- Arrow keys move the highlight, Enter selects, Escape closes.

Move text accepted everywhere a line is typed: `e4 e5 Nf3`, `1. e4 e5 2. Nf3`,
`e2e4`, lowercase `nf3`, `0-0`, and plain words `pawn e4, knight f3`. Parsing is
client-side with chess.js. On an illegal move, keep the legal prefix and name the bad
token.

The "Advanced" button expands the same box into the advanced form (5.3).

### 5.2 Opening explorer

Three panes inside the window frame.

- **Left:** a move text box; the path as clickable chips (Start, 1. e4, 1… e5, …); an
  opening card (ECO code, name, games that reached the position, share of games in
  scope, result bar); the next-moves table (move, % played with a small bar, games,
  cost, result bar), top 12 rows with a "+N rarer moves" line. Clicking a row plays it.
  Hovering a row moves the arrow.
- **Middle:** the board. Click a piece then a target square to play a move (promotion
  auto-queens). Controls: start, back, forward, end, flip. Left/right arrow keys step
  when no input is focused. "White/Black to move" line.
- **Right:** tabs. *Filters*: time control checkboxes (bullet, blitz, rapid,
  classical; none ticked means all), average rating min and max, "only with engine
  analysis" toggle, "N of M games in scope" with Reset. *Games (N)*: the top-rated
  games that reached the position; click opens the viewer.

**The arrow is always explained.** By default the green arrow points at the most played
next move from the current position. It is a suggestion from the data, not the move
that a particular game or the typed line played next. A caption under the board says
so in words ("Green arrow = most played next move: 2. c4, played in 60% of games
here") and the matching row in the move table is highlighted. While a row is hovered
the arrow and caption switch to that move ("Showing: …"), and return to the most played
move when the pointer leaves the table.

Stepping back keeps the later moves as dimmed "future" chips; playing a different move
replaces them.

**Cost column (added 19 November 2026).** `moves[].quality.avgLoss` as win chance lost:
"−3.4%" (one decimal below ten points), "−14%" from ten, "0%" for a move that loses
nothing. A row without `quality` shows nothing, never "0%". The number is quiet (muted,
like Games); only a move losing 10 points or more on average, Lichess's mistake threshold,
is drawn in `--loss`, so a table is not a column of red. The cell's tooltip reads "Average
win chance lost by this move, from 1,200 engine-analysed games: 12.3 points (130
centipawns). Judged mistake in 25%, blunder in 3% of them." A caption under the table says
where the number comes from and that the filters do not apply to it, in the same words
whether or not a filter is on ("Cost = win chance the move loses on average, in all
engine-analysed games. The filters do not apply to it."); when no listed move has a figure
it says so instead. The left pane is 360px wide (340px before) to hold the column; under
480px the small "played" bar is dropped and its width goes to the result bar. The
formatting lives in `features/home/quality.ts`.

Games are matched **by position**, not move order, and each game counts once per
position. That is the backend's job (section 6.3); the frontend sends the position.

### 5.3 Game search: the Games page (`/games`)

Rebuilt on 19 November 2026 from the approved Games and Playlists mock-up. Every search in the
app ends here: the home search box ("search all games", and "Show games" in its Advanced
form), the explorer ("See all N games on this line"), the home grid ("See all N games"), a
player page ("Show all N games", an opening row) and the playlists ("Add games").

**Filters.** A rail on the left with every group visible (all optional, combined with AND).
A change applies as it is made, text about 400 ms after typing stops; there is no "apply"
step. Under 1000px the rail folds behind a "Filters" button.

| Group | Controls | Sent to `GET /api/games` as |
|---|---|---|
| Players | player (username prefix) with Either / White / Black, opponent, "Whole usernames only" | `player`, `side`, `opponent`, `exact` |
| Opening | name contains; ECO code, prefix or from–to range | `opening`, `ecoFrom`, `ecoTo` |
| Moves | game starts with (move text); a move on a given turn (turn, W/B, move) | `line`; `turn` + `turnColor` + `turnMove` |
| Rating | min, max, on Average / White / Black | `ratingMin`, `ratingMax`, `ratingOf` |
| Date played | from, to ("All time" when empty) | `dateFrom`, `dateTo` |
| Time control | the four classes, plus exact text like `180+0` | `timeClass`, `timeControl` |
| Result | White wins, Draw, Black wins | `result` |
| Ended by | Checkmate, Resignation, Out of time, Draw, Other | `endedBy` |
| Game length | min and max full moves | `movesMin`, `movesMax` |
| Extras | Has engine analysis, Uploaded games only | `analysed`, `uploaded` |

Two more filters have no box in the rail and arrive by link: `text` (player name starts with,
or opening name contains: the home search box and quick find) and `pos`, a move line whose
final position the games must reach in any move order. `pos` is what the explorer links
with, because the explorer counts positions; the page turns it into the API's `fen`.

The active filters are chips above the results, each with a remove button, and "Reset" clears
them all. Beside the time class, result and analysis options the rail shows the unfiltered
totals (from `GET /api/explorer`, which returns them exactly) while no filter is set; there is
no endpoint for totals that follow the other filters, so they are hidden once one is set.

**Quick find.** One box over the page that works out what was typed: a move line (games
starting with it, or reaching its position), an ECO code, an opening name, a player (a second
player becomes the opponent), or plain text. The choice becomes filters. `/` focuses it.
There is no search by game id or Lichess link.

**Results.** A table (played, White and rating, Black and rating, result, opening with its ECO
code, time control and class, moves, ended by, an engine-analysis dot, a bookmark) or the
board cards of 5.4, switched by "Table / Boards". Sort: newest, highest rated, shortest,
longest (the sorts the API has; the Played, Rtg and Moves headings set them). A row or card
opens the game viewer over the page; player names open their profile.

**Paging.** Previous / Next, 25 rows a page in the table and 20 boards a page (so the grid of
4, 2 or 1 columns ends on a full row), with "Page 3 of 244" from the exact total the API
returns with page 1. The API pages by cursor, so there is no jump to a page: the cursors of
the pages visited are kept in the browser's history entry, Next adds one, Previous goes back
one. Reload, back and forward keep the page. A link with `page=` opened somewhere that has no
cursors for it starts at page 1. A change of filter, sort or view returns to page 1.

**Bookmark.** For a signed-in user the bookmark on a row or card is filled when the game is in
one of their playlists (`GET /api/playlists/containing`, one call per page) and opens the save
popover of 5.8. Signed out, it opens sign-in and then carries on.

**States.** Loading; "No games match"; with fewer than five results, a card that counts the
games without each filter (`GET /api/games/count`) and offers to drop it; a server error with
"Try again", which for `503 query_timeout` shows the server's own message.

State in the URL: every filter under its API name, plus `pos`, `sort`, `view=boards`, `page`.

The home page keeps the earlier Advanced form inside the search box; its "Show games" opens
the Games page with those filters.

#### 5.3a Endgames (`/games/endgames`)

Added 19 November 2026. Games grouped by the material left in their final position, from
MongoDB (6.4). Reached from "Browse by endgame type" under the Games title and from the
endgame label on any game; the top navigation is unchanged (Games stays active).

- **Label.** A game that ended in an endgame carries a quiet label: a pill with the family
  on cards ("Rook endgame"), the family and exact type in the viewer ("Rook endgame · KRPP v
  KRP"), and in the Games table a small chip with a short form ("Rook", "R + minor",
  "Bishops ≠") after "Ended by", shown from 1360px wide only; the column takes its room from
  Opening and Played. The tooltip gives family and type. Clicking it opens that family (the
  viewer's opens the exact type). No label when `endgame` is null.
- **Overview** (no selection): one line that defines "endgame" (at most 13 points of pieces a
  side, pawns not counted), the number and share of games that ended in one, and a card with
  one row per family: name, a dithered slate bar relative to the largest family, share, count
  and its three most common exact types as chips (hidden under 1180px).
- **A family or exact type** (`?family=…&type=…`): the Games layout. The rail lists the
  families with counts and thin bars; the selected one opens into "All N types" and its 12
  most common types (a rarer selected type is added). Right: count, removable chips for the
  family and type, Table / Boards and the Games pager (25 rows, 20 boards), using the Games
  table and board cards. There is no sort: a family is listed by exact type, a type by game
  id. Under 1000px the rail folds behind a "Families" button.
- The footer says the Games filters do not apply: this list cannot be combined with them.
- **States.** Loading; error with "Try again"; "No games here" with a link back; while the
  database backfill is unfinished, a line says how many games are not labelled yet.

State in the URL: `family`, `type`, `view=boards`, `page` (cursor trail as on the Games page).

### 5.4 Games grid (home)

"Games to study": the eight top games for the explorer's current position; at the starting
position, top-rated games that ended in checkmate. Sort: highest rated, newest, shortest,
longest. Under the grid, "See all N games →" opens the Games page with the same filters and
sort; the grid itself does not grow.

Each card shows the **final position** as a thumbnail (last move highlighted, mated king
glowing), both players with ratings (winner bold), ECO and opening, and pills for result,
how it ended, move count, time control, and "Uploaded" where relevant. The Games page uses the
same card in its Boards view.

### 5.5 Game viewer (modal)

Board at the final position, move list with the current move highlighted, step controls
and arrow keys, flip, game details. Player names link to their player page. Buttons:
"Open in explorer" (sends the moves up to the current point) and "Save to playlist"
(5.8). A PGN panel shows the game's PGN with Copy and Download (6.4).

Analysed games only (about one game in ten, the ones whose source PGN carries Lichess engine
scores): a bar beside the board shows who is ahead at the current move, each move in the list
shows its score, and a graph under the controls shows the score across the whole game with a
marker at the current move; clicking or dragging on the graph jumps to that move. Scores are
from White's side: `+1.7` is White ahead by about 1.7 pawns, `#-2` is Black mating in 2. A game
without analysis looks exactly as before. Nothing is computed by the app; the scores are read
from MongoDB `game_analysis`.

Move analysis (added 19 November 2026; `GET /games/:id/analysis`, 6.4), fetched when the viewer
opens a game that has analysis or a time control; the figures are computed in MongoDB, not in
the browser. Analysed games: judged moves carry `?!` (inaccuracy), `?` (mistake) or `??`
(blunder) in the move list, with the win chance lost as a tooltip; mistakes and blunders are
small dots on the evaluation graph (inaccuracies are left off it to keep it quiet). Games with
clocks: a "Time per move" chart under the evaluation graph, dithered like the Players charts,
with the player at the top of the board above the middle line and the other below, so it turns
with the board like the evaluation bar; the current move is marked and a click or drag jumps
to a move. Beside the move list a White against Black table: accuracy, average centipawn loss,
inaccuracies, mistakes, blunders, average time per move, longest think (click to go to it) and
moves made short of time (under 10% of the starting time). Under it, "Critical moments": the
up to three biggest win-chance swings (`29… Rhg8??  +0.1 → +3.8  −30%`); a click shows the
position after that move. The table's rows and the three critical-moment rows are laid out
before the figures arrive and the chart area has a fixed height, so the board does not move.
A game with neither scores nor clocks (most uploads) shows none of this and is not asked about.

### 5.6 Players and player page

`/players`: table of the most active players (rank, name, games, won, drew, lost,
record bar, score, average rating) and a prefix find box. Row click opens the player.

`/players/:username`: header (name, game count, date span, most played time control);
four stat cards (games by time control, record, score, peak and latest rating); rating
history line chart with a selector per time control (Lichess keeps a separate rating
per time control, so never mix them on one line); results by colour; most played
openings table (opening family, colour, games, record, score), where clicking a row runs
a game search for that player, opening and colour; recent games as cards. "Show all N
games" runs a game search for the player. Unknown player shows a clear empty state.

Analysis tab (added 19 November 2026; `?tab=analysis`, `GET /players/:username/analysis`,
6.6), fetched when first opened: figures for accuracy, average centipawn loss, blunders per
game, how many of the player's games have engine analysis (about one in ten do), and the best
and worst game by accuracy (click to open); a dithered chart of accuracy game by game with a
line through the mean of the last ten games (hover for the game, click to open it); bars for
the share of moves by quality (best, good, inaccuracy, mistake, blunder) and for accuracy by
colour, by game phase (opening to move 10, middlegame to move 30, then endgame) and by time
class; a sortable, paged table of the analysed games. A player with no analysed games gets an
empty state that says so.

### 5.7 Accounts

Username and password only. No email is collected.

- Register: username (3 to 20 characters: letters, numbers, `_` or `-`), password
  (8+ characters), confirm password.
- Sign in: username, password. Sign out from the top bar, which shows the username.
- Usernames are unique ignoring case (`Carl_K` and `carl_k` are the same account) and
  are shown as first typed.
- Inline errors: invalid username, short password, mismatch, username already taken,
  wrong username or password.
- Playlists and Upload show a "sign in or create an account" panel when signed out.
  "Save to playlist" when signed out opens sign-in, then continues the save.
- The frontend never stores the password or a token in `localStorage`. See 6.2.

### 5.8 Playlists

Rebuilt on 19 November 2026 from the approved Games and Playlists mock-up.

- **List (`/playlists`).** One row per playlist: the three latest games as small boards (a
  click opens that game in the viewer), name and description, number of games, a results bar
  (White wins / draws / Black wins), the two most saved opening families, notes written, and
  when it last changed. Search and sort (recently updated, name, most games, newest) run in
  the browser. Rename in the row; delete asks in the row and says the games stay in the
  database. "New playlist" opens a dialog: name, optional description (up to 500 characters),
  how games get added, and "Create" or "Create and browse games". With no playlists: an
  explanation, three starting searches with their totals, and the same two buttons. Signed
  out: a panel that says why an account is needed, with sign-in and "Browse games first".
- **Detail (`/playlists/:id`).** Name and description are edited in place (click, Enter saves,
  Escape cancels; a blank description removes it). Chips for games, notes, created and
  updated; "Add games" (to the Games page), Rename, Delete (asks in place). A summary worked
  out in the browser from the saved games: games, average rating and range, results, average
  length, dates played, analysed games, opening families, time classes, endings, and the
  spread of game ratings as a dithered chart. Then the games as rows: final position (opens
  the viewer), players and ratings, result and ending, opening, **the note**, date added, Open
  and Remove. The note is edited in the row and saves about 500 ms after typing stops, on
  blur and on leaving the page, with "Typing… / Saving… / ✓ Saved" beside it; text that returns
  to what is saved sends nothing. Remove offers Undo in the toast, which puts the game back
  with its note. Search (players, opening, note), result and with/without-note filters and
  five sorts run in the browser. There is no manual ordering: entries have no position.
- **Save popover.** Opened by the bookmark on a Games row or card and by "Save to playlist" in
  the game viewer (the button reads "Saved in N" once the game is in a playlist). A checklist
  of the user's playlists with game counts: a tick saves at once, an untick removes, each with
  Undo in the toast. "New playlist" turns into a name box that creates the playlist with the
  game in it, then confirms and takes an optional note for that game, with Undo (removes the
  new playlist) and "Open playlist".

### 5.9 PGN upload

- Paste text, drop a file, or choose a file. "Use sample games" fills a demo PGN.
- "Check games" parses every game client-side and shows a table: white, black, result,
  moves, and a check result of *All moves legal*, *Illegal move "X" at move N*,
  *No moves found*, or *Already in the database* (the last comes from the server).
- "Add N games" sends only the valid ones. The server validates again and is the
  authority.
- "Your uploads": table with View, Edit (white, black, result, date; inline) and Delete
  (inline confirm). Uploaded games are public and appear in search and the explorer.
  Only the uploader sees Edit and Delete.

### 5.10 API log

A Postman-style console for the whole app, so the team and the markers can see which
calls each action makes and how long they take.

- An "API log" button in the top bar shows the number of calls so far and opens a
  drawer docked to the bottom of the window. It stays open across pages.
- Every call made through the `Api` client is recorded, newest first: time, method
  (GET / POST / PUT / PATCH / DELETE as a coloured badge), path with query string,
  which database served it, HTTP status (errors in red) and response time.
- Clicking a row expands the request (method, path, body) and the response body.
  Passwords are masked in the log and never stored in it.
- Filter by method, Clear, and a summary line: number of calls, average time, slowest
  call.
- The log keeps the latest 300 calls in memory only.
- Each row is marked "sample data" or "live" according to which implementation served
  it (section 7), so mock timings are never mistaken for database timings.

Response time is measured in the client around the whole call. For the database
breakdown, the backend should send a standard `Server-Timing` response header, for
example `Server-Timing: pg;dur=3.2, mongo;dur=11.8`. When present, the log shows those
figures beside the total and uses them for the "database" column; when absent, the
column falls back to a static map of which store each endpoint is expected to use.
This gives the SQL versus MongoDB comparison for the report directly from the running
app.

Recording happens in one place: a wrapper around the `Api` interface, so the HTTP and
mock implementations are both logged without either knowing about it.

## 6. API contract

All paths are under `/api`. JSON in and out (the one exception is `GET /games/:id/pgn`, 6.4).
Errors are `{ "error": { "code": string, "message": string } }`; the frontend shows `message`.

| Status | `code` | When |
|---|---|---|
| `401` | `unauthenticated` | a signed-in call without a valid session |
| `401` | `invalid_credentials` | `POST /auth/login` with a wrong username or password |
| `403` | `forbidden` | editing or deleting a game without the right to (6.8) |
| `404` | `not_found` | unknown game, player, playlist or path; a malformed id |
| `405` | `method_not_allowed` | a path called with a method it does not have |
| `409` | `username_taken`, `playlist_name_taken` | 6.2, 6.7 |
| `413` | `payload_too_large` | a request body over 4 MB, refused before it is read |
| `415` | `unsupported_media_type` | a POST, PUT, PATCH or DELETE with a body that is not `application/json` |
| `422` | `validation` | a bad or unknown query parameter, a parameter given twice, a bad or unknown body field |
| `500` | `internal`, `data_inconsistent` | unexpected error; a game whose moves are missing |
| `503` | `query_timeout` | a game search over 5 s, or a position too common to count (6.3, 6.4) |
| `503` | `unavailable`, `upload_ids_exhausted` | 6.8 |

`401 unauthenticated` on any call outside `/auth` means "signed out": clear the cached user
and, for a user-initiated action, open sign-in.

Date-times are ISO 8601 in UTC with a `Z` (`2025-01-31T23:59:59Z`). Every response carries
`Server-Timing: pg;dur=…, mongo;dur=…, app;dur=…` in milliseconds (5.10). `GET /health`
returns `{ postgres, mongo }`, each `'ok'` or `'unavailable'`, with `200` when both are ok and
`503` otherwise (not the error shape).

This contract started as the frontend's proposal. On 19 November 2026 it was checked against
the backend code and now describes what the backend does; the differences are listed in
`frontend/docs/api-contract-changes.md`. The frontend keeps one typed client (`src/api/`) so a
change is made in one place.

### 6.1 Shared types

```ts
type Result = '1-0' | '0-1' | '1/2-1/2' | '*';
type TimeClass = 'bullet' | 'blitz' | 'rapid' | 'classical'; // ultrabullet counts as bullet in filters
type EndedBy = 'checkmate' | 'resignation' | 'time' | 'draw' | 'other';

interface GameSummary {
  id: string;                 // the shared game_id: a Lichess id, or "UPL:…" for an upload; at most 64 characters
  white: string; black: string;
  whiteRating: number | null; blackRating: number | null;
  result: Result;
  eco: string | null; opening: string | null;
  timeControl: string | null; // "180+0"; null when the game has none
  timeClass: TimeClass | null; // null when timeControl is null
  playedAt: string | null;    // UTC date-time; null when the game has no date
  termination: string | null; // the raw PGN Termination, e.g. "Normal", "Time forfeit"
  endedBy: EndedBy;
  moveCount: number | null;   // full moves, 0 for a game without moves
  finalFen: string | null;    // board part only; used for the thumbnail
  lastMove: string | null;    // UCI, e.g. "h3h7"; null for a game without moves
  endgame: { family: string; type: string } | null; // material left at the end, e.g. "Rook endgame", "KRPP v KRP"
  hasAnalysis: boolean;
  uploadedBy: string | null;  // username of the uploader; null for imported games
  isMine: boolean;            // true if the signed-in user uploaded it
}

interface GameDetail extends GameSummary {
  moves: string[];            // SAN, in order, without check marks
  initialFen: string | null;  // null means the standard start
  // One entry per move from White's side, null where the source had none; null without analysis
  evaluations: Array<{ cp: number } | { mate: number } | null> | null;
}

interface Tally { games: number; white: number; draws: number; black: number; }
interface Page<T> { items: T[]; total: number | null; nextCursor: string | null; }
```

`moveCount` and `finalFen` are `null` only for a game whose moves document is missing (a data
fault that is logged). `timeClass` follows the Lichess rule: base + 40 × increment seconds,
under 180 bullet, under 480 blitz, under 1500 rapid, otherwise classical. `endedBy` is `draw`
for a drawn result, `other` for `*`, `checkmate` when the final position is mate, `time` for
`termination` "Time forfeit", `resignation` for any other "Normal" decisive ending, otherwise
`other`. In `evaluations`, `cp` is centipawns and `mate` is moves to mate, negative when Black
mates. `isMine` is always `false` when signed out. `endgame` is `null` when the final position
is not an endgame (a side has more than 13 points of pieces: Q 9, R 5, B 3, N 3), when the
game has no moves, and for a game whose stored moves have not been labelled yet.

### 6.2 Accounts

| Call | Body | Returns |
|---|---|---|
| `POST /auth/register` | `{ username, password }` | `201` `{ user }`, and signs in; `409 username_taken`; `422 validation` |
| `POST /auth/login` | `{ username, password }` | `200` `{ user }`; `401 invalid_credentials`; `422 validation` |
| `POST /auth/logout` | none | `204`, signed in or not |
| `GET /auth/me` | none | `200` `{ user }` or `401 unauthenticated` |

`user` is `{ id: number, username: string, role: 'user' | 'superuser' }`. Register takes a
username of 3 to 20 letters, digits, `_` or `-` (unique ignoring case) and a password of 8 to
128 characters. Login takes a username of 1 to 20 and a password of 1 to 128 characters
(longer is `422`, not `401`) and finds the username ignoring case. Any other body field,
such as `role`, is `422`.

The session is an **httpOnly cookie** set by the server: `cm_session`, `Path=/api`,
`SameSite=Lax`, valid 7 days (`CHESSMASTER_SESSION_DAYS`), `Secure` only when
`CHESSMASTER_COOKIE_SECURE` is set. The frontend sends `credentials: 'include'` and holds no
token. The dev server proxies `/api` to the backend so the cookie is same-origin. Error
codes used by the UI: `username_taken`, `invalid_credentials`, `validation`.

Schema note for the relational owner: this uses the existing `users` table as it is
(`username`, `password_hash`, and the unique index on `lower(username)`). No schema
change is needed.

### 6.3 Explorer

`GET /explorer?fen=<4-field FEN>&timeClass=blitz,rapid&ratingMin=&ratingMax=&analysed=true`

Public; `topGames[].isMine` uses the session when there is one.

| Parameter | Values | Meaning |
|---|---|---|
| `fen` | a full FEN or its first four fields, at most 100 characters | the position; omitted means the starting position |
| `timeClass` | comma list of `bullet,blitz,rapid,classical` | games of these classes |
| `ratingMin`, `ratingMax` | whole numbers 0 to 4000 | on the average of the two ratings, inclusive |
| `analysed` | `true` or `false` | with, or without, engine analysis |

An unknown parameter, a parameter given twice, an invalid or illegal position, or
`ratingMin` above `ratingMax` is `422 validation`.

`fen` is the position key the report already defines: piece placement, side to move,
castling rights, en passant square.

En passant rule (confirmed: the importer and the backend both use it): the en passant
square is written **only when an en passant capture is actually legal**, otherwise `-`.
So after `1. e4` the key ends in `-`, not `e3`. The backend accepts either form and
normalises it. The frontend has one helper, `positionKey(chess)`,
that produces this form regardless of the chess.js version's own FEN output, and the
mock uses the same helper. The mock indexes every ply by position (the mockup stopped at 30 plies and
used a 3-field key; do not copy that).

```ts
interface ExplorerResponse {
  scopeGames: number;                 // games passing the filters, any position
  position: Tally;                    // games that reached this position, or end in it
  opening: null;                      // always null from the backend, see below
  moves: Array<Tally & { san: string; uci: string; quality: MoveQuality | null }>;  // sorted by games desc, then uci; san has no check marks
  topGames: GameSummary[];            // up to 8, highest average rating first
}

// What the move costs its mover on average in the engine-analysed games that played it from this position
interface MoveQuality {
  games: number;         // analysed games behind the average, at least 10
  avgLoss: number;       // win-chance points lost, 0 to 100, one decimal
  avgCpLoss: number;     // centipawns lost, one decimal
  inaccuracies: number;  // games in which the move lost 5 to under 10 points
  mistakes: number;      // 10 to under 15
  blunders: number;      // 15 or more
}
```

`quality` is `null` when fewer than 10 engine-analysed games played the move, and for every
move on a database where the `move_quality` collection has not been built. It comes from a
precomputed collection covering **all** engine-analysed games: `timeClass`, `ratingMin`,
`ratingMax` and `analysed` do not change it, and it is refreshed only when the builder is
rerun, so after an upload or delete it can lag behind the counts beside it.

Each game counts once per position and once per next move. `games` in a `Tally` includes
unfinished games (`*`), so it can exceed `white + draws + black`. % played is computed on the
frontend as `move.games / sum(moves.games)`.

`503 query_timeout` when a position outside the precomputed set cannot be counted live: over
50,000 games reach it, or the count takes over 3 s.

**Opening names are resolved on the frontend in both modes.** The Lichess
`chess-openings` table (CC0, about 3,900 rows of ECO, name, moves) ships as an app asset,
not as mock data. It labels the current line (longest named prefix of the moves played,
so a line keeps its last name after an unnamed move), each next-move row, the popular
first-move cards, and it powers opening suggestions in the search box. `opening` in
`ExplorerResponse` is therefore not needed: the backend always sends `null` and the
frontend does not read it.

### 6.4 Games

`GET /games` is public (`isMine` uses the session when there is one). Filters, all optional
and combined with AND:

| Parameter | Values | Meaning |
|---|---|---|
| `player` | up to 100 characters | username starts with this, ignoring case; `%` and `_` are literal |
| `side` | `either` (default), `white`, `black` | the colour `player` had; ignored without `player` |
| `opponent` | up to 100 characters | username prefix of the other player; without `player`, a player on either side |
| `exact` | `true`, `false` | `player` and `opponent` match the whole username, not a prefix; `422` without one of them |
| `opening` | up to 100 characters | opening name contains this, ignoring case |
| `ecoFrom`, `ecoTo` | a code or prefix: `C50`, `C5`, `C` (letters A to E) | a range; a prefix covers its block (`C5` is C50 to C59); `ecoFrom` alone is that code or block; `ecoTo` alone starts at A00 |
| `line` | space-separated SAN, 1 to 200 plies; move numbers and check marks allowed | the game starts with exactly these moves (transpositions excluded); an illegal line is `422` |
| `turn`, `turnColor`, `turnMove` | 1 to 512 (Black: 1 to 511); `white`, `black`; SAN | that move was played on that turn; all three or none; SAN with minimal disambiguation (`Nd2`, not `Nbd2`, when one knight can go there) |
| `fen` | a full FEN or its first four fields, at most 100 characters | games that reach the position at any point, in any move order, or end in it |
| `ratingMin`, `ratingMax` | whole numbers 0 to 4000 | inclusive, measured on `ratingOf` |
| `ratingOf` | `avg` (default), `white`, `black` | which rating the range applies to |
| `dateFrom`, `dateTo` | `YYYY-MM-DD` | UTC days, both inclusive |
| `timeClass` | comma list of `bullet,blitz,rapid,classical` | ultrabullet counts as bullet |
| `timeControl` | `base+increment` in seconds (`180+0`), or `-` | exact time control |
| `result` | comma list of `1-0,0-1,1/2-1/2,*` | |
| `endedBy` | comma list of `checkmate,resignation,time,draw,other` | the card label (6.1) |
| `movesMin`, `movesMax` | whole numbers 0 to 10000 | full moves, inclusive |
| `analysed`, `uploaded` | `true`, `false` | `false` means only games without |
| `text` | 2 to 100 characters | either player's username starts with it, or the opening name contains it |

Paging: `sort` is `newest` (default), `rating` (the higher of the two ratings, highest first),
`shortest` or `longest` (by plies; ties by game id). `limit` is 1 to 50, default 8. `cursor`
is the `nextCursor` of the previous page, sent with the same filters and `sort`; it is opaque
and a cursor from another `sort` is `422`. There is no offset.

Returns `200` `Page<GameSummary>`. `total` is the exact number of matches on the first page
and `null` on every page fetched with a `cursor`. `nextCursor` is `null` on the last page.
Games without a date (`newest`) or without any rating (`rating`) come last.

`GET /games/count` takes the same filters (not `sort`, `limit` or `cursor`) and returns
`{ total: number, capped: boolean }` for the live count. Counting stops above 10,000: then
`total` is `10000` and `capped` is `true`.

Both: a parameter is given at most once and an empty value counts as absent. An unknown
parameter, a repeated one, a value outside the table, or a minimum above its maximum is
`422 validation`. Move filters (`line`, `turn…`) never match a game that does not start
from the standard position. `503 query_timeout` when the search takes over 5 s, or when
`fen` is a position reached after move 10 by more than 20,000 games.

`GET /games/:id` returns `200` `GameDetail`. Public. `404 not_found` for an unknown or
malformed id; `500 data_inconsistent` when the game's moves are missing.

`GET /games/:id/pgn` returns `200` and the game's PGN text exactly as imported from Lichess
or as submitted on upload (later edits to an upload's players, result or date are not
reflected), with `Content-Type: application/x-chess-pgn; charset=utf-8` and
`Content-Disposition: attachment; filename="<id>.pgn"` (characters in the id other than letters, digits,
`-` and `_` become `_` in the file name, so `UPL:0A1F` downloads as `UPL_0A1F.pgn`). `404 not_found` for an
unknown or malformed id, or a game that is not ready.

`GET /games/:id/analysis` (public; added 19 November 2026) returns move judgements, accuracy
and time per move, computed by a MongoDB aggregation. `404 not_found` as for `GET /games/:id`.
A game with neither engine scores nor clocks returns `200` with both flags false and nulls.

```ts
interface GameAnalysis {
  gameId: string;
  hasEvaluations: boolean;         // at least one move could be judged
  hasClocks: boolean;              // at least one move has a time
  timeControl: { baseSeconds: number; incrementSeconds: number } | null;   // from the PGN header
  white: SideAnalysis;
  black: SideAnalysis;
  criticalMoments: Array<{         // up to 3 biggest win-chance swings, largest first, earlier ply on a tie
    ply: number; san: string; colour: 'white' | 'black';
    judgement: 'inaccuracy' | 'mistake' | 'blunder';
    winLoss: number;               // at least 5
    before: { cp: number } | { mate: number };   // engine score before the move ({ cp: 15 } before ply 1)
    after: { cp: number } | { mate: number };    // and after it, as in `evaluations` (6.1)
  }>;
  plies: Array<{                   // one per move, index ply - 1
    ply: number;
    colour: 'white' | 'black';
    judgement: 'inaccuracy' | 'mistake' | 'blunder' | null;
    winLoss: number | null;        // win-chance points lost by the mover, one decimal, never negative
    seconds: number | null;        // time spent on the move
  }>;
}
interface SideAnalysis {
  quality: {                       // null without engine scores
    accuracy: number;              // 0 to 100, mean over the judged moves
    acpl: number;                  // average centipawn loss
    inaccuracies: number; mistakes: number; blunders: number;
    judgedMoves: number;
  } | null;
  clock: {                         // null without clocks or a base+increment time control
    avgMoveSeconds: number;
    longestThink: { ply: number; san: string; seconds: number };
    timeTroubleMoves: number;      // moves made with under 10% of the base time left
    timedMoves: number;
  } | null;
}
```

Definitions (Lichess's): win chance `50 + 50 * (2 / (1 + exp(-0.00368208 * cp)) - 1)` with
centipawns clamped to ±1000, a forced mate as ±1000 and 100% or 0%, the start position as +15;
inaccuracy, mistake and blunder from a drop of 5, 10 and 15 points; move accuracy
`103.1668 * exp(-0.04354 * drop) - 3.1669`, averaged plainly (lichess.org weights it, so its
figures differ slightly). A ply is judged only when it and the ply before it both have a
score. Time spent = the player's previous clock + increment - the clock after the move; the
first move is measured from the base time. Full wording in `backend/README.md`.

`GET /games/:id/playlists` is in 6.7; `PATCH` and `DELETE /games/:id` are in 6.8.

`GET /endgames` (public; added 19 November 2026) returns
`{ total, unlabelled, families: [{ family, games, typeCount, types: [{ type, games }] }] }`:
the 15 endgame families in a fixed order, each with its 12 most common exact types.
`unlabelled` counts games not labelled yet (0 normally). Counts may lag a change by a minute.

`GET /endgames/games?family=&type=&limit=&cursor=` (public) returns `Page<GameSummary>` for
one family (`family` required, one of the 15 names) or one exact type in it, ordered by type
then game id, with `total` on the first page only. `limit` 1 to 50, default 8. It takes none
of the `GET /games` filters. `422 validation` for an unknown family, a malformed type, an
unknown parameter or a cursor from another list; `503 unavailable` when the game store
cannot be read.

### 6.5 Search suggestions

`GET /search/suggest?q=` returns `{ players: Array<{ username, games }> }`, up to 4, by
username prefix ignoring case, most games first. Public. Lichess players only (6.6). A `q`
shorter than 2 or longer than 30 characters, or no `q`, returns `{ players: [] }` with `200`;
any other parameter is `422`. Opening suggestions come from the bundled openings table (matched by
name or ECO prefix, shortest line first); in mock mode they are also ranked by game
count. Move-line suggestions call `/explorer`.

### 6.6 Players

All public. Players are Lichess players only: each uploaded game has its own player rows,
never merged by name, so uploaded names are found through game search (`player`, `text`)
and have no player page. In every record `games` counts unfinished games (`*`) too, while
`won`, `drew` and `lost` count finished ones, unless a comment says otherwise. An unknown
parameter, a repeated one or a value outside the ranges below is `422 validation`.

`GET /players?prefix=&limit=25` returns
`Array<{ username, games, won, drew, lost, avgRating: number | null }>`, most games first,
ties by name. `prefix` is at most 30 characters and ignores case; `limit` is 1 to 100. No
paging.

`GET /leaderboard` returns ranked players with at least 5 games in the chosen class and
period. Offset paging.

| Parameter | Values (default) | Meaning |
|---|---|---|
| `sort` | `games`, `rating`, `score`, `change`, `peak`, `avgRating`, `lastPlayed`, `username` (`games`) | players without a value come last either way |
| `order` | `desc`, `asc` (`desc`; `asc` for `username`) | |
| `timeClass` | `all`, `ultrabullet`, `bullet`, `blitz`, `rapid`, `classical` (`all`) | games of that class only |
| `period` | `all`, `14`, `7` (`all`) | the last 14 or 7 days, counted back from the newest game in the dataset |
| `minGames` | 5 to 500 (10) | |
| `prefix` | up to 30 characters | username prefix, ignoring case |
| `limit`, `offset` | 1 to 100 (25); 0 to 10000 (0) | |

```ts
interface Leaderboard {
  total: number;                                   // players matching, all pages
  period: { from: string | null; to: string | null };
  items: Array<{
    rank: number;                                  // offset + position on the page
    username: string; title: string | null;
    games: number; won: number; drew: number; lost: number;
    score: number | null;                          // percent, one decimal; a draw is half
    avgRating: number | null;
    ratingClass: string | null;                    // the class the next three refer to: the chosen one, or the most played for 'all'
    rating: number | null; peak: number | null; change: number | null;
    mix: Array<{ timeClass: string; games: number }>;
    favouriteOpening: string | null;               // opening family
    lastPlayed: string | null;
    trend: number[];                               // ratings in ratingClass in playing order, at most 40 points
  }>;
}
```

`GET /players/:username` returns `PlayerStats`. The name is matched ignoring case.

```ts
interface PlayerStats {
  username: string;
  title: string | null;                                       // Lichess title, e.g. 'GM', 'BOT'
  rank: number;                                               // by number of games, 1 = most active
  games: number; won: number; drew: number; lost: number;
  firstPlayed: string | null; lastPlayed: string | null;
  peakRating: number | null; latestRating: number | null;
  byTimeClass: Array<{ timeClass: string; games: number }>;   // 'ultrabullet' separately; 'unknown' without a time control
  byColour: { white: Rec; black: Rec };                       // finished games only
  ratingHistory: Array<{
    timeClass: string; playedAt: string; rating: number; opponent: string; gameId: string;
    outcome: 'won' | 'drew' | 'lost'; opponentRating: number | null; ratingDiff: number | null;
  }>;                                                         // rated finished games, oldest first, the newest 2000 at most
  summary: {
    avgOpponent: number | null;
    vsHigher: { games: number; won: number };                 // against higher rated opponents
    longestWinStreak: { games: number; from: string; to: string } | null;
    avgMoves: { all: number | null; won: number | null; lost: number | null };
    bestWin: { opponent: string; rating: number; timeClass: string | null; gameId: string; playedAt: string | null } | null;
    busiestDay: { day: string; games: number } | null;        // day is YYYY-MM-DD (UTC)
    activeDays: number;
    endings: { won: Endings; lost: Endings };
  };
  openings: Array<Rec & { opening: string; colour: 'white' | 'black' }>;   // top 8, opening family name, finished games only
  recentGames: GameSummary[];                                 // up to 8, newest first
}
interface Rec { games: number; won: number; drew: number; lost: number; }
interface Endings { checkmate: number; resignation: number; time: number; other: number; }
```

`404` with code `not_found` for an unknown player (also for the two calls below).

`GET /players/:username/games` returns the player's games as table rows, newest first.
Offset paging. Parameters: `outcome` (`won|drew|lost`), `colour` (`white|black`),
`timeClass` (one of the five classes of the leaderboard), `limit` (1 to 100, default 20),
`offset` (0 to 10000).

```ts
interface PlayerGames {
  total: number;                    // games matching the filters, all pages
  summary: Rec & {                  // over every matching game, not only the page
    score: number | null; avgOpponent: number | null; avgMoves: number | null;
    checkmatesGiven: number; checkmatesTaken: number; upsets: number;
  };
  items: Array<{
    id: string; playedAt: string | null; colour: 'white' | 'black';
    opponent: string; opponentRating: number | null;
    rating: number | null; ratingDiff: number | null;      // the Lichess rating change of that game
    outcome: 'won' | 'drew' | 'lost' | null;               // null for an unfinished game
    result: Result; eco: string | null; opening: string | null;
    timeControl: string | null; timeClass: string | null;  // 'ultrabullet' separately
    moves: number | null;                                  // full moves
    endedBy: EndedBy; hasAnalysis: boolean;
  }>;
}
```

`GET /players/:username/breakdown?by=opening|opponent|timeControl|day` (`by` is required)
returns the player's games grouped one way, at most 1,000 groups, most games first (`day`:
newest first). No paging.

```ts
interface Breakdown {
  by: string;
  items: Array<Rec & {
    key: string;                    // opening family, opponent, time control ('-' when none) or YYYY-MM-DD (UTC)
    score: number | null; avgOpponent: number | null; avgMoves: number | null;
    ratingChange: number | null;    // summed over the group
    lastPlayed: string | null;
    asWhite: number | null; asBlack: number | null;         // by=opening only
    opponentRating: number | null;                          // by=opponent only: at the latest meeting
    timeClass: string | null; latestRating: number | null;
    peak: number | null; lossesOnTime: number | null;       // by=timeControl only
    timeClasses: string[] | null;                           // by=day only, most played first
  }>;
}
```

The fields marked for one grouping are `null` in the others.

`GET /players/:username/analysis` (added 19 November 2026) returns move quality over the
player's games that have engine analysis, computed by one MongoDB aggregation over the newest
`gamesLimit` (1,000) of them. No parameters. `404 not_found` for an unknown player; a player
without analysed games gets zero games and `null` averages.

```ts
interface PlayerAnalysis {
  username: string;
  totalGames: number;
  analysedGames: number;            // games with engine analysis
  gamesLimit: number;
  limited: boolean;                 // more analysed games than gamesLimit: the newest are used
  overall: QualityGroup;
  byColour: { white: QualityGroup; black: QualityGroup };
  byTimeClass: Array<QualityGroup & { timeClass: string | null }>;   // most games first
  quality: Array<{                  // the player's judged moves by win-chance points lost
    label: 'best' | 'good' | 'inaccuracy' | 'mistake' | 'blunder';
    from: number;                   // lower bound: 0, 2, 5, 10, 15
    moves: number;
  }>;
  byPhase: Array<{                  // opening: plies 1 to 20, middlegame: 21 to 60, endgame: 61 onward
    phase: 'opening' | 'middlegame' | 'endgame';
    moves: number; accuracy: number | null; acpl: number | null; blunders: number;
  }>;
  best: AnalysedGame | null;        // by accuracy, among games with at least 10 judged moves
  worst: AnalysedGame | null;
  series: AnalysedGame[];           // oldest first
}
interface QualityGroup {
  games: number;
  moves: number;                    // judged moves of the player
  accuracy: number | null;          // mean over games, each game counting once
  acpl: number | null;
  inaccuracies: number | null; mistakes: number | null; blunders: number | null;   // per game
}
interface AnalysedGame {
  gameId: string; playedAt: string | null; colour: 'white' | 'black'; timeClass: string | null;
  result: Result; outcome: 'won' | 'drew' | 'lost' | null;
  opponent: string; opponentRating: number | null;
  accuracy: number; acpl: number; moves: number;
  inaccuracies: number; mistakes: number; blunders: number;
}
```

### 6.7 Playlists (signed-in only)

| Call | Body | Returns |
|---|---|---|
| `GET /playlists` | | `200` `Playlist[]`: the user's own playlists, newest created first |
| `POST /playlists` | `{ name, description?, gameId? }` | `201` `PlaylistInfo`; `409 playlist_name_taken`; `404` for an unknown `gameId` (nothing is created) |
| `GET /playlists/:id` | | `200` `PlaylistDetail`, items newest added first |
| `PATCH /playlists/:id` | `{ name?, description? }`, at least one | `200` `PlaylistInfo`; `409 playlist_name_taken` |
| `DELETE /playlists/:id` | | `204`; entries and notes go, games stay |
| `PUT /playlists/:id/games/:gameId` | `{ note? }` or no body | `200` `PlaylistItem` (adds, or updates the note); `404` for an unknown game |
| `DELETE /playlists/:id/games/:gameId` | | `204`; `404` when the game is not in the playlist |
| `GET /games/:id/playlists` | | `200` `string[]` of the user's playlist ids containing the game; `404` for an unknown game |
| `GET /playlists/containing?gameIds=a,b,c` | | `200` `Record<gameId, playlistId[]>` for 1 to 100 game ids; a game in none of the user's playlists has no key; `422` otherwise |

```ts
interface PlaylistInfo {
  id: string;                 // digits
  name: string;
  description: string;        // empty string when none
  createdAt: string;
  updatedAt: string;          // moves on a rename, a new description, and when a game is added, removed or its note changed
}
interface Playlist extends PlaylistInfo {
  gameCount: number; noteCount: number;
  results: { white: number; draws: number; black: number };   // over the saved games
  openings: Array<{ name: string; games: number }>;           // up to 3 most saved opening families
  preview: GameSummary[];                                     // up to 3, latest added first
}
interface PlaylistItem { game: GameSummary; note: string; addedAt: string; }   // note is '' when none
interface PlaylistDetail extends PlaylistInfo { items: PlaylistItem[]; }
```

Every call is `401 unauthenticated` when signed out. Calls with a playlist id allow the
owner or a superuser; for anyone else, and for an unknown or malformed id, they are
`404 not_found`, so other users' playlists are not revealed. `name` is trimmed, 1 to 100
characters, unique per owner ignoring case. `description` is trimmed, at most 500
characters; blank or `null` clears it. `note` is at most 2,000 characters; an omitted note
keeps the stored one, a blank or `null` note clears it. A value over its limit, an unknown
body field or an empty `PATCH` is `422 validation`. Entries have no position.

### 6.8 Uploads (signed-in only)

| Call | Body | Returns |
|---|---|---|
| `POST /uploads` | `{ pgn: string, dryRun?: boolean }` (1 to 100 games) | `200` `{ results: Array<{ index, status: 'added' \| 'ok' \| 'duplicate' \| 'invalid', message?, game? }> }` |
| `GET /uploads` | | `200` `GameSummary[]` uploaded by the user, newest first, at most 1,000 |
| `PATCH /games/:id` | `{ white?, black?, result?, playedAt? }`, at least one | `200` `GameSummary`; `403 forbidden` unless uploader or superuser, and for any game that is not an upload |
| `DELETE /games/:id` | | `204`; `403 forbidden` unless uploader or superuser. Also removes it from playlists, with the notes |

Every call is `401 unauthenticated` when signed out; `404 not_found` for an unknown or
malformed game id.

"Check games" calls `POST /uploads` with `dryRun: true` (nothing is stored; valid games
come back as `ok`), which is how the table learns about duplicates before anything is
added. "Add N games" then sends the valid games without `dryRun`.

`POST /uploads`: one result per game in input order; `index` starts at 0. `status` is
`added` (stored), `ok` (dry run: would be added), `duplicate` (a stored Lichess game, the
user's own earlier upload, or a repeat inside the request) or `invalid`. `message` comes
with `duplicate` and `invalid`. `game` is the stored `GameSummary`, sent with `added` and
with a `duplicate` of a stored game. One invalid game does not stop the others. Limits: 100
games and 2 MB of PGN per request (the frontend sends larger files in batches); a game over
2,000 plies is `invalid`. Over a request limit, no game found, or PGN that cannot be read at
all is `422 validation` for the whole request; a body over 4 MB is `413 payload_too_large`.
`503 upload_ids_exhausted` when no upload id is left (there are 65,536). Uploaded games
are public and get an id of the form `UPL:0A1F`.

`PATCH /games/:id` corrects the stored record; the PGN stays as submitted (6.4). `white` and
`black` are 1 to 50 printable characters, not `?` or `-`. `result` is a `Result`; a game
that ends in checkmate must keep the mating side's win. `playedAt` is an ISO date-time with
a time zone, between the year 1000 and today, or `null` to remove the date. A bad value, an
unknown field or an empty body is `422 validation`.

`DELETE /games/:id`: a superuser can delete any game, imported ones included. `PATCH` with
`result` and `DELETE` are `503 unavailable` when MongoDB cannot be read; nothing is changed
and the call can be repeated.

## 7. Mock mode (the part that makes "clone and see it work" true)

- `src/api/` exposes one interface, `Api`, with a method per call in section 6.
- Two implementations: `httpApi` (fetch against `VITE_API_URL`) and `mockApi`
  (in-browser, over bundled sample data).
- The mock is selected **per area** with one env var, e.g.
  `VITE_MOCK=auth,explorer,games,search,players,playlists,uploads` (default: all).
  Removing `explorer` from the list sends explorer calls to the real backend while the
  rest stay mocked. This is how teammates wire in one piece at a time.
- **Supported combinations.** Areas are meant to go live in a sensible order,
  not in any arbitrary subset:
  - `auth` must be live before `playlists` or `uploads` can be live (they need the real
    session). The app checks this at startup and shows a blocking configuration error
    instead of looping on 401.
  - `games` should go live before or together with `explorer`, `players` and
    `playlists`, because those return game ids that the viewer then fetches.
  - Mock areas never reach into sample data for another area's objects. A mocked
    playlist stores game ids and fetches summaries through whichever `games`
    implementation is active, so mock playlists work over real games.
  - Mocked `uploads` only affect mocked `games`/`explorer`; with those live, the upload
    page says uploads are sample-only.
- When any area is mocked, the top bar shows a small "Sample data: <areas>" badge, so
  nobody mistakes mock results for real ones.
- Sample data: 1,359 real games (the 1,000-game January 2025 sample plus 359 games from
  six active players, so the player page has data) and the Lichess openings table,
  shipped as static JSON under `public/sample/` and loaded lazily. The generator script
  is `frontend/tools/sample-data/gen.py`.
- The mock keeps accounts, playlists and uploads in memory and `sessionStorage`, so they
  survive a reload in the same tab but are obviously not a database. Mock passwords are
  never real credentials.
- The mock adds a small artificial delay (100–300 ms) so loading states are exercised.
- The mock's logic is ported from the mockup's script (position index, filters, player
  statistics, PGN checking). It is the reference behaviour for the backend.

## 8. Code shape

```
frontend/
  README.md            how to run, how to switch areas to the real API, the API contract link
  .env.example
  public/sample/       games.json, openings.json, pieces/
  src/
    api/               types.ts, Api interface, httpApi, mockApi/, client selection
    chess/             parseLine, formatLine, position key helpers (pure, unit-tested)
    components/        Board, ResultBar, RecordBar, GameCard, GameViewer, dithered chart helpers, ...
    features/          home/ (search box, explorer, games grid), games/, players/, playlists/, upload/
    styles/            tokens.css, motion.css
    App.tsx, routes
```

Rules for the builder:

- Pages never call `fetch` directly; they use TanStack Query hooks over `Api`.
- Pure chess and parsing logic has no React in it and is unit-tested.
- Every list has a loading state, an empty state and an error state with a retry.
- Usernames, opening names and PGN text are rendered as text, never as HTML.

## 9. Testing

Unit tests (Vitest) for: move-text parsing (all accepted forms, illegal token handling),
the mock API's explorer counts on known positions (after `1. e4 e5 2. Nf3 Nc6` in the
1,000-game sample: 118 games continue, `Bc4` 49, `Bb5` 44; transposed move order gives
the same numbers), game filters (the `2… Nf6` turn search returns 109 in the 1,000-game
sample), player record arithmetic, and PGN checking (valid, illegal move, duplicate).
A handful of component tests for the search box keyboard behaviour and the auth form
errors. The mockup's own check script (`frontend/docs/mockup/mockup-checks.js`) lists the
behaviours worth covering.

## 10. Left to the builder

File and component boundaries inside each feature folder, CSS modules versus a global
sheet, the chart implementation (hand-drawn SVG as in the mockup is fine), debounce
timings, exact responsive breakpoints, and query cache settings.

## 11. Decisions for the team to confirm

1. React + Vite + TypeScript, not Next.js.
2. Session cookie auth (httpOnly), not tokens in the browser. (Built this way in the backend, 6.2.)
3. Lichess cburnett piece images (GPL, with attribution).
4. `frontend/` folder at the repo root.
5. Explorer state in the URL so positions are shareable.
6. Mock data switchable per area, with a visible "Sample data" badge.
7. The extra 359 games in the sample data.
8. En passant written in the position key only when a capture is legal (6.3). (The importer
   and the backend use this rule.)
9. Opening names resolved on the frontend from the bundled Lichess table, in both modes.
   (The backend sends `opening: null` in the explorer, 6.3.)
10. `dryRun` on `POST /uploads` so duplicates show at the "Check games" step. (Built in the
    backend, 6.8.)
11. Areas go live in a supported order (auth before playlists/uploads; games early),
    with a startup check, not in any arbitrary mix.

From the contract check of 19 November 2026 (section 6, `api-contract-changes.md`):

12. `GET /games` gives `total` on the first page only (`null` after), and `GET /games/count`
    stops at 10,000 with `capped: true` (6.4).
13. Uploaded players have no player page and are not in `/players`, `/leaderboard` or
    `/search/suggest`; they are found through game search (6.6).
14. Only uploaded games can be edited, by a superuser too; a superuser can delete any game,
    imported ones included (6.8).
15. Another user's playlist answers `404`, not `403`; a superuser can open and change any
    playlist by id (6.7).
16. Upload limits: 100 games and 2 MB of PGN per request, 2,000 plies per game; 4 MB for any
    request body (6.8).
17. `GET /games/:id/pgn` gives the PGN as imported or submitted; edits to an upload are not
    shown in it (6.4).
18. Keep `opening` in `ExplorerResponse` although it is always `null`, or remove it (6.3).
