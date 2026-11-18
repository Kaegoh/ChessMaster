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

- Puzzles, live play, engine analysis display, searching by pasted FEN.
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
| `/` | Home: hero search, popular first moves, opening explorer, games grid |
| `/players` | Most active players, with a find box |
| `/players/:username` | Player statistics |
| `/playlists` | The signed-in user's playlists |
| `/playlists/:id` | One playlist with per-game notes |
| `/upload` | PGN upload and "your uploads" |

The game viewer and the sign-in form are modal dialogs over the current page. Explorer
state lives in the URL query (`/?line=e4+e5+Nf3`) so a position can be shared and the
back button works. Search filters likewise (`/?q=...` style query on the games grid).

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
  result bar), top 12 rows with a "+N rarer moves" line. Clicking a row plays it.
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

Games are matched **by position**, not move order, and each game counts once per
position. That is the backend's job (section 6.3); the frontend sends the position.

### 5.3 Advanced game search

Fields (all optional, combined with AND):

| Field | Control |
|---|---|
| Player | username prefix, plus Either / White / Black |
| Opponent | username prefix |
| Opening name | contains text |
| ECO | one code or prefix (`C5`), or a from–to range |
| Game starts with these moves | move text |
| A specific move on a specific turn | turn number, White/Black, move (e.g. 2… Nf6) |
| Rating | min, max, measured on Average / White / Black |
| Date played | from, to |
| Time control | checkboxes for the four classes, plus exact text like `180+0` |
| Result | checkboxes: White wins, Draw, Black wins |
| Ended by | checkboxes: Checkmate, Resignation, Time |
| Game length | min and max moves |
| Extras | "Has engine analysis", "Uploaded games only" |

A live "N of M games match" count updates as fields change (debounced). "Show games"
runs the search and scrolls to the games grid. "Reset" clears the form.

### 5.4 Games grid

Two modes. *Suggested* (default): top-rated games for the explorer's current position;
at the starting position, top-rated games that ended in checkmate. *Search*: results of
a search, with the active filters shown as chips and a "Clear search" link.

Each card shows the **final position** as a thumbnail (last move highlighted, mated king
glowing), both players with ratings (winner bold), ECO and opening, and pills for result,
how it ended, move count, time control, and "Uploaded" where relevant. Sort: highest
rated, newest, shortest, longest. 8 cards, then "Show more".

### 5.5 Game viewer (modal)

Board at the final position, move list with the current move highlighted, step controls
and arrow keys, flip, game details. Player names link to their player page. Buttons:
"Open in explorer" (sends the moves up to the current point) and "Save to playlist"
(5.8).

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

- List page: create (name), open, delete (inline confirm). Each card shows name, game
  count, created date and up to three final-position thumbnails.
- Detail page: rename by editing the title; delete playlist (inline confirm); per game a
  thumbnail, details, a note textarea that saves ~500 ms after typing stops with a
  "Saving… / Saved" indicator, Open, and Remove.
- From the game viewer: a panel listing the user's playlists as toggles (tick = game is
  in it), plus "new playlist" which creates one containing this game.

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

All paths are under `/api`. JSON in and out. Errors are
`{ "error": { "code": string, "message": string } }` with a sensible HTTP status; the
frontend shows `message`. `401` anywhere means "signed out": clear the cached user and,
for a user-initiated action, open sign-in.

This contract is the frontend's proposal. The backend owner may change shapes, but the
frontend keeps one typed client (`src/api/`) so a change is made in one place.

### 6.1 Shared types

```ts
type Result = '1-0' | '0-1' | '1/2-1/2' | '*';
type TimeClass = 'bullet' | 'blitz' | 'rapid' | 'classical'; // ultrabullet counts as bullet in filters
type EndedBy = 'checkmate' | 'resignation' | 'time' | 'draw' | 'other';

interface GameSummary {
  id: string;                 // the shared game_id
  white: string; black: string;
  whiteRating: number | null; blackRating: number | null;
  result: Result;
  eco: string | null; opening: string | null;
  timeControl: string;        // "180+0"
  timeClass: TimeClass;
  playedAt: string;           // ISO date or datetime
  endedBy: EndedBy;
  moveCount: number;          // full moves
  finalFen: string;           // board part is enough; used for the thumbnail
  lastMove: string | null;    // UCI, e.g. "h3h7"
  hasAnalysis: boolean;
  uploadedBy: string | null;  // username of the uploader; null for imported games
  isMine: boolean;            // true if the signed-in user uploaded it
}

interface GameDetail extends GameSummary {
  moves: string[];            // SAN, in order
  initialFen: string | null;  // null means the standard start
}

interface Tally { games: number; white: number; draws: number; black: number; }
interface Page<T> { items: T[]; total: number; nextCursor: string | null; }
```

### 6.2 Accounts

| Call | Body | Returns |
|---|---|---|
| `POST /auth/register` | `{ username, password }` | `{ user }`, and signs in |
| `POST /auth/login` | `{ username, password }` | `{ user }` |
| `POST /auth/logout` | none | `204` |
| `GET /auth/me` | none | `{ user }` or `401` |

`user` is `{ id, username, role: 'user' | 'superuser' }`. The session is an **httpOnly
cookie** set by the server; the frontend sends `credentials: 'include'` and holds no
token. Error codes used by the UI: `username_taken`, `invalid_credentials`, `validation`.

Schema note for the relational owner: this uses the existing `users` table as it is
(`username`, `password_hash`, and the unique index on `lower(username)`). No schema
change is needed.

### 6.3 Explorer

`GET /explorer?fen=<4-field FEN>&timeClass=blitz,rapid&ratingMin=&ratingMax=&analysed=true`

`fen` is the position key the report already defines: piece placement, side to move,
castling rights, en passant square. Omitted means the starting position.

En passant rule (to be confirmed with the data pipeline owner): the en passant
square is written **only when an en passant capture is actually legal**, otherwise `-`.
That is python-chess's default, which the Python importer most likely uses. So after
`1. e4` the key ends in `-`, not `e3`. The frontend has one helper, `positionKey(chess)`,
that produces this form regardless of the chess.js version's own FEN output, and the
mock uses the same helper. If the importer stores it differently, only that helper
changes. The mock indexes every ply by position (the mockup stopped at 30 plies and
used a 3-field key; do not copy that).

```ts
interface ExplorerResponse {
  scopeGames: number;                 // games passing the filters, any position
  position: Tally;                    // games that reached this position
  opening: { eco: string; name: string } | null;
  moves: Array<Tally & { san: string; uci: string }>;  // sorted by games desc
  topGames: GameSummary[];            // up to 8, highest average rating first
}
```

Each game counts once per position and once per next move. % played is computed on the
frontend as `move.games / sum(moves.games)`.

**Opening names are resolved on the frontend in both modes.** The Lichess
`chess-openings` table (CC0, about 3,900 rows of ECO, name, moves) ships as an app asset,
not as mock data. It labels the current line (longest named prefix of the moves played,
so a line keeps its last name after an unnamed move), each next-move row, the popular
first-move cards, and it powers opening suggestions in the search box. `opening` in
`ExplorerResponse` is therefore optional; when present it is used only if the frontend
has no move path (not a case in the current screens).

### 6.4 Games

`GET /games` with any of: `player, side, opponent, opening, ecoFrom, ecoTo, line`
(space-separated SAN), `turn, turnColor, turnMove, ratingMin, ratingMax, ratingOf`
(`avg|white|black`), `dateFrom, dateTo, timeClass` (comma list), `timeControl, result`
(comma list), `endedBy` (comma list), `movesMin, movesMax, analysed, uploaded, fen`
(games that reached a position), `text` (free text over player and opening names),
`sort` (`rating|newest|shortest|longest`), `limit`, `cursor`.
Returns `Page<GameSummary>`. Cursor paging, to match the keyset query already written.

`GET /games/count` with the same filters returns `{ total }` (for the live count).

`GET /games/:id` returns `GameDetail`.

### 6.5 Search suggestions

`GET /search/suggest?q=` returns `{ players: Array<{ username, games }> }`, up to 4, by
username prefix. Opening suggestions come from the bundled openings table (matched by
name or ECO prefix, shortest line first); in mock mode they are also ranked by game
count. Move-line suggestions call `/explorer`.

### 6.6 Players

`GET /players?prefix=&limit=25` returns
`Array<{ username, games, won, drew, lost, avgRating }>`, most games first.

`GET /players/:username` returns

```ts
interface PlayerStats {
  username: string;
  games: number; won: number; drew: number; lost: number;
  firstPlayed: string; lastPlayed: string;
  peakRating: number | null; latestRating: number | null;
  byTimeClass: Array<{ timeClass: string; games: number }>;   // includes 'ultrabullet' separately
  byColour: { white: Rec; black: Rec };
  ratingHistory: Array<{ timeClass: string; playedAt: string; rating: number; opponent: string; gameId: string }>;
  openings: Array<Rec & { opening: string; colour: 'white' | 'black' }>;   // top 8, opening family name
  recentGames: GameSummary[];                                 // up to 8
}
interface Rec { games: number; won: number; drew: number; lost: number; }
```

`404` with code `not_found` for an unknown player.

### 6.7 Playlists (signed-in only)

| Call | Body | Returns |
|---|---|---|
| `GET /playlists` | | `Array<{ id, name, createdAt, gameCount, preview: GameSummary[] }>` (preview up to 3) |
| `POST /playlists` | `{ name, gameId? }` | the playlist |
| `GET /playlists/:id` | | `{ id, name, createdAt, items: Array<{ game: GameSummary, note: string, addedAt }> }` |
| `PATCH /playlists/:id` | `{ name }` | the playlist |
| `DELETE /playlists/:id` | | `204` |
| `PUT /playlists/:id/games/:gameId` | `{ note? }` | the item (adds, or updates the note) |
| `DELETE /playlists/:id/games/:gameId` | | `204` |
| `GET /games/:id/playlists` | | `string[]` of the user's playlist ids containing the game |

### 6.8 Uploads (signed-in only)

| Call | Body | Returns |
|---|---|---|
| `POST /uploads` | `{ pgn: string, dryRun?: boolean }` (one or more games) | `{ results: Array<{ index, status: 'added' \| 'ok' \| 'duplicate' \| 'invalid', message?, game? }> }` |
| `GET /uploads` | | `GameSummary[]` uploaded by the user |
| `PATCH /games/:id` | `{ white?, black?, result?, playedAt? }` | `GameSummary`; `403` unless uploader or superuser |
| `DELETE /games/:id` | | `204`; same rule. Must also remove it from playlists |

"Check games" calls `POST /uploads` with `dryRun: true` (nothing is stored; valid games
come back as `ok`), which is how the table learns about duplicates before anything is
added. "Add N games" then sends the valid games without `dryRun`.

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
    components/        Board, ResultBar, RecordBar, GameCard, GameViewer, SearchBox, ...
    features/          explorer/, search/, players/, playlists/, upload/, auth/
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
2. Session cookie auth (httpOnly), not tokens in the browser.
3. Lichess cburnett piece images (GPL, with attribution).
4. `frontend/` folder at the repo root.
5. Explorer state in the URL so positions are shareable.
6. Mock data switchable per area, with a visible "Sample data" badge.
7. The extra 359 games in the sample data.
8. En passant written in the position key only when a capture is legal (6.3).
9. Opening names resolved on the frontend from the bundled Lichess table, in both modes.
10. `dryRun` on `POST /uploads` so duplicates show at the "Check games" step.
11. Areas go live in a supported order (auth before playlists/uploads; games early),
    with a startup check, not in any arbitrary mix.
