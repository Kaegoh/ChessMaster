# ChessMaster user manual

INF2003 Database Systems, Group 38.

ChessMaster is a web application for searching and studying real chess games from the Lichess Open Database.
PostgreSQL holds the structured records (games, players, openings, accounts, playlists). MongoDB holds each
game's moves, clock times, engine evaluations and original PGN, and the opening explorer's counts. A FastAPI
backend serves both through one REST API, and a React frontend calls it.

This manual starts from a computer with none of the required software installed and ends with the site
running on your machine with 10,000 games loaded. It covers macOS and Windows. Expect about 30 minutes, most of
it downloading and installing; the import itself takes about 20 seconds. An internet connection is needed for
the installs only. Everything runs locally; nothing is sent elsewhere.

| Step | What happens |
|---|---|
| 1 | Install the software (section 1A for Mac, 1B for Windows) |
| 2 | Create the database login and database |
| 3 | Install the project's own packages |
| 4 | Create the schema |
| 5 | Load the games |
| 6 | Start the site |

Commands are shown for Mac (Terminal) and Windows (PowerShell). Run every command from the project's root
folder, the one that contains this file, unless the command itself changes folder. Text in angle brackets,
such as `<password>`, is a value you choose.

## 1A. Install the software on a Mac

Everything on the Mac is installed with Homebrew, the standard package manager for macOS.

**1. Install Homebrew.** Open **Terminal** (Applications, Utilities) and run the command from
[brew.sh](https://brew.sh):

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

It asks for your Mac login password, may install Apple's Command Line Tools, and takes a few minutes. When it
finishes it prints **Next steps** with two or three commands that add `brew` to your PATH; run them as shown.
Check with `brew --version`. If Homebrew is already installed, skip this step.

**2. Install the tools and the two databases.**

```bash
brew install python@3.12 node zstd postgresql@18
brew tap mongodb/brew
brew trust mongodb/brew
brew update
brew install mongodb-community@8.0
```

`brew trust` lets Homebrew load MongoDB's own formula, which is not part of Homebrew itself. On an older
Homebrew that does not know the command, skip it.

**3. Start both databases.** They then start automatically whenever you log in.

```bash
brew services start postgresql@18
brew services start mongodb-community@8.0
```

**4. Put the PostgreSQL commands on your PATH.** Homebrew installs `psql` outside the PATH so that versions
do not clash. Add it for this and every future Terminal window:

```bash
echo 'export PATH="$(brew --prefix postgresql@18)/bin:$PATH"' >> ~/.zshrc
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
```

**5. Check.** Each command should print a version:

```bash
python3.12 --version     # Python 3.12.x
node --version           # v20 or later
psql --version           # psql (PostgreSQL) 18.x
mongosh --version        # 2.x
zstd --version           # v1.5 or later
```

Use `python3.12`, not `python3`, in this manual: on a Mac, `python3` is Apple's older Python 3.9, which is too
old for the backend. The project was developed and tested on Python 3.12.

Continue with section 2.

## 1B. Install the software on Windows

These steps were written for Windows 11 on a 64-bit Intel or AMD machine.

**1. PostgreSQL 18.** Download the **PostgreSQL 18 Windows x86-64** installer from the
[EDB download page](https://www.enterprisedb.com/downloads/postgres-postgresql-downloads) and run it.

- Keep the default components (PostgreSQL Server, pgAdmin 4, Command Line Tools). Stack Builder is not needed.
- Keep the default folder and port **5432**.
- It asks for a password for the database superuser **postgres**. Choose one and keep it; it is needed once,
  in section 2.
- Untick "Launch Stack Builder" at the end.

PostgreSQL then runs as a Windows service that starts with the computer.

**2. MongoDB 8.0.** Download MongoDB Community Server **8.0**, platform **Windows x64**, package **msi**, from
the [MongoDB download page](https://www.mongodb.com/try/download/community) and run it. Choose **Complete**,
keep **Install MongoD as a Service** ticked with the default settings, and untick MongoDB Compass (optional).
MongoDB then runs as a Windows service.

**3. Python, Node.js, the MongoDB shell and zstd.** Open **PowerShell** (Start menu, type PowerShell) and run:

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id MongoDB.Shell
winget install -e --id Meta.Zstandard
```

Accept the prompts. **Close PowerShell and open a new window** so that the new commands are found.

If `winget` is not available, install the same four from their websites instead:
[Python 3.12.10](https://www.python.org/downloads/release/python-31210/) ("Windows installer (64-bit)"; tick **Add python.exe to PATH**),
[Node.js LTS](https://nodejs.org), [mongosh](https://www.mongodb.com/try/download/shell) (msi), and zstd from
[its releases page](https://github.com/facebook/zstd/releases) (`zstd-v1.5.7-win64.zip`; unzip it and copy
`zstd.exe` into the project's root folder).

**4. Put the PostgreSQL commands on your PATH** for the current PowerShell window. Run this in every new
PowerShell window you use for sections 2 to 5:

```powershell
$env:Path += ";C:\Program Files\PostgreSQL\18\bin"
```

To make it permanent instead, add `C:\Program Files\PostgreSQL\18\bin` to the **Path** user variable under
Settings, System, About, Advanced system settings, Environment Variables, then open a new PowerShell window.

**5. Check.** Each command should print a version:

```powershell
py -3.12 --version       # Python 3.12.x
node --version           # v20 or later
psql --version           # psql (PostgreSQL) 18.x
mongosh --version        # 2.x
zstd --version           # v1.5 or later  (skip if you copied zstd.exe into the project folder)
```

In PowerShell, type `npm.cmd` rather than `npm`. Windows blocks the `npm` script by default, and `npm.cmd` is
the same program without that restriction.

These steps were tested on macOS and on Windows 11 (64-bit). If the importer fails on Windows, section 9 lists
what to check.

## 2. Create the database login and database

The application connects to PostgreSQL as its own login, `chessmaster_app`, which owns a database called
`chessmaster`. Choose a password for this login now; it goes into the project's settings file in section 3.

**Open an administrator session.**

Mac:

```bash
psql postgres
```

Windows (enter the **postgres** password chosen during installation):

```powershell
psql -h localhost -U postgres -d postgres
```

At the `postgres=#` prompt, run these three lines one at a time. The second asks for the new password twice;
the characters do not appear while typing.

```sql
CREATE ROLE chessmaster_app LOGIN;
\password chessmaster_app
CREATE DATABASE chessmaster OWNER chessmaster_app;
```

Type `\q` to leave.

**Check MongoDB is running.** MongoDB needs no login or database setup; the `chessmaster` database is created
in section 4.

```bash
mongosh "mongodb://localhost:27017" --quiet --eval "db.runCommand({ping: 1})"
```

It should print `{ ok: 1 }`. If it cannot connect, start the service (section 9, first row).

## 3. Install the project's packages

Unzip the project, open a terminal in its root folder, and create the backend's Python environment, the
settings file and the frontend's packages. `pip` and `npm` download the exact versions the project was built
with (about 2 minutes).

On Windows, unzip to a short path such as `C:\ChessMaster`, and not inside OneDrive, Desktop or Documents if
those are synced. Long paths and synced folders can make the package installs fail.

Mac (in Terminal, `cd` to the folder; dragging the folder onto the Terminal window types its path):

```bash
cd <path to the project folder>
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
(cd frontend && npm ci)
```

Windows (in PowerShell):

```powershell
cd "<path to the project folder>"
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
cd frontend; npm.cmd ci; cd ..
```

`npm` may warn that install scripts for `esbuild` and `fsevents` were not run. This is expected and needs
no action: the frontend builds and runs without them.

**Put the password in the settings file.** Open `backend/.env` in a text editor (Mac: `open -e backend/.env`;
Windows: `notepad backend\.env`). In the line that starts with `CHESSMASTER_PG_DSN`, replace `CHANGE_ME` with
the `chessmaster_app` password from section 2, and save. Nothing else needs changing.

## 4. Create the schema

Two files create the whole schema, one for each database. Run them as `chessmaster_app`. Setting
`PGPASSWORD` lets `psql` and the importer log in without asking; it lasts until the terminal window is
closed, so keep the same window open through section 5.

Mac:

```bash
export PGPASSWORD='<chessmaster_app password>'
psql -h localhost -U chessmaster_app -d chessmaster -v ON_ERROR_STOP=1 -q -f database/setup/postgres_setup.sql
mongosh "mongodb://localhost:27017/chessmaster" --quiet --file database/setup/mongo_setup.js
```

Windows:

```powershell
$env:PGPASSWORD = '<chessmaster_app password>'
psql -h localhost -U chessmaster_app -d chessmaster -v ON_ERROR_STOP=1 -q -f database\setup\postgres_setup.sql
mongosh "mongodb://localhost:27017/chessmaster" --quiet --file database\setup\mongo_setup.js
```

The first command prints nothing when it succeeds. The second prints `Created 4 collections.`

Both files are for empty databases. The PostgreSQL file runs in one transaction and changes nothing if any
object already exists; the MongoDB file stops before creating anything if a collection exists.

The two files are generated from the migrations in `database/postgres/migrations/` (001 to 015) and
`database/mongodb/migrations/` (001 to 006), which record how the schema was built step by step. Applying the
migrations in number order gives the same schema; `database/setup/build_setup.py` regenerates the files and
checks that both routes give identical tables, columns, constraints, indexes, triggers, functions and
collections.

## 5. Load the games

The submission folder includes a 10,000-game dataset, `data/lichess-2025-01-demo-10k.pgn.zst`, so nothing needs
downloading. (A copy taken from GitHub holds no datasets; use the `data/` folder of the submission.) In the
same terminal window as section 4:

Mac:

```bash
backend/.venv/bin/python database/importer/bulk_import.py data/lichess-2025-01-demo-10k.pgn.zst --limit 10000
backend/.venv/bin/python database/importer/build_explorer.py
backend/.venv/bin/python database/importer/build_move_quality.py --min-games 10
```

Windows:

```powershell
backend\.venv\Scripts\python database\importer\bulk_import.py data\lichess-2025-01-demo-10k.pgn.zst --limit 10000
backend\.venv\Scripts\python database\importer\build_explorer.py
backend\.venv\Scripts\python database\importer\build_move_quality.py --min-games 10
```

The first command reads each game, checks that every move is legal, and writes the game to both databases
(about 20 seconds). It ends with a line containing `"imported": 10000`. It is safe to stop and run again.
The second precomputes the opening explorer's counts for the most common positions (a few seconds).
The third computes, inside MongoDB, what each opening move loses on average in the games with engine analysis,
for the explorer's "Cost" column (a few seconds). `--min-games 10` keeps a move when at least 10 analysed games
played it, which suits the two small datasets; the default of 30 is meant for the 1M set and would leave the
column mostly empty here (132 moves instead of 453). Rerun the second and third commands after importing more
games.

**If `zstd` is not on the PATH** (Windows, if you copied `zstd.exe` into the project folder instead of using
winget), decompress the file first and import the `.pgn`:

```powershell
.\zstd.exe -d data\lichess-2025-01-demo-10k.pgn.zst -o data\lichess-2025-01-demo-10k.pgn
backend\.venv\Scripts\python database\importer\bulk_import.py data\lichess-2025-01-demo-10k.pgn --limit 10000
```

then run the other two commands as above.

### Check it worked

Mac:

```bash
psql -h localhost -U chessmaster_app -d chessmaster -f checks/check_postgres.sql
mongosh "mongodb://localhost:27017/chessmaster" --quiet --file checks/check_mongo.js
```

Windows:

```powershell
psql -h localhost -U chessmaster_app -d chessmaster -f checks\check_postgres.sql
mongosh "mongodb://localhost:27017/chessmaster" --quiet --file checks\check_mongo.js
```

For the 10,000-game dataset these should report:

| Check | Expected |
|---|---|
| PostgreSQL migrations | 001 to 015 all `applied` (the setup file creates every object these rows look for) |
| Games | `ready`, `lichess`, `10000` |
| `id_fingerprint` | `274e0b5cf6c3185ad8604b3aae57dfedeee1820e221fd43b5fed5d37e7dd21b4` |
| Missing search rows | 0 for all four tables |
| MongoDB migrations | 001 to 006 all `applied` (likewise) |
| `game_moves` / `game_analysis` documents | 10000 / 5057 |
| `game_moves schema` | 0 on version 1, 10000 on version 2 (3937 with an endgame) |
| `endgame backfill` | `complete` |
| `explorer_buckets` | 7 precomputed positions |
| `move_quality` | 453 (position, move) documents |

The importer labels each game with the endgame it finished in, so a fresh install needs no endgame backfill.
`database/importer/backfill_endgames.py` exists only for databases imported before that label was added.

## 6. Start the site

The site needs two programs running at once, each in its own terminal window. Both start in the project's
root folder, and both keep running until you close the window or press Ctrl+C. Neither needs `PGPASSWORD`:
the backend reads the password from `backend/.env`.

**Window 1, the backend** on http://127.0.0.1:8000.

Mac:

```bash
cd backend
.venv/bin/uvicorn app.main:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
```

Windows:

```powershell
cd backend
.venv\Scripts\uvicorn app.main:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
```

It is ready when it prints `Uvicorn running on http://127.0.0.1:8000`.

**Window 2, the frontend** on http://localhost:5173.

Mac:

```bash
cd frontend
npm run dev
```

Windows:

```powershell
cd frontend
npm.cmd run dev
```

It is ready when it prints a line with `http://localhost:5173/`.

**Open the site.** First open http://127.0.0.1:8000/api/health in a browser: it should show
`{"postgres":"ok","mongo":"ok"}`. Then open **http://localhost:5173**.

**Next time**, the databases start by themselves with the computer, so only the two windows of this section
are needed.

## 7. Accounts

No accounts are created by the setup. On the site, choose **Sign in**, then **Create account**, and pick a
username (3 to 20 letters, digits, `_` or `-`) and a password (8 to 128 characters). That gives an ordinary
user, who can keep playlists and upload games.

A superuser can also edit or delete any uploaded game and delete imported games. Create one from a terminal in
the project's root folder; it asks for a username and a password:

Mac:

```bash
cd backend
.venv/bin/python scripts/create_superuser.py
```

Windows:

```powershell
cd backend
.venv\Scripts\python scripts\create_superuser.py
```

Then sign in on the site with that username and password.

## 8. What to try

| Page | What it does | Try |
|---|---|---|
| **Explorer** (home) | Play moves on the board, or type a line, and see every next move that was played with its White, draw and Black percentages | Type `e4 e5 Nf3`. Turn on "Only with engine analysis". Follow "See all games on this line" |
| **Games** | Search every game with filters: players, opening, ECO range, ratings, time class, result, dates, length, how it ended, a move on a given turn, a position | Player `Ediz_Gurel` with opponent `chess-art-us`. Switch between table and board view. Page with Previous and Next |
| **Game viewer** (click any game) | Replay the game. For analysed games: evaluation bar and graph, and marked inaccuracies, mistakes and blunders with each player's accuracy. Time spent per move. PGN copy and download | Open a game marked as analysed and click on the evaluation graph |
| **Endgames** (link on the Games page) | Games grouped by the material left in their final position, such as "Rook endgame" or exactly `KRPP v KRP`, counted and listed from MongoDB | Open "Browse by endgame type", pick Rook endgame, then one of its types. Click the endgame label on any game card |
| **Players** | Leaderboard by games, rating, score or rating change, with time class, period and minimum-games filters | Sort by "Biggest climb". Open `maia1` |
| **Player page** | Rating chart, record, streaks, and tabs for games, openings, opponents, time controls, days and analysis | Switch the chart between Rating, Score and Net wins |
| **Playlists** (signed in) | Save games into named lists with a note on each | Bookmark a game from the Games table, then open the playlist |
| **Upload PGN** (signed in) | Paste or choose a PGN file. A check step lists valid, invalid and duplicate games before anything is added | Use the sample on the page, then edit and delete your upload from the game viewer |
| **API log** (top right) | Shows every request the page made, with the time spent in PostgreSQL and in MongoDB | Open it after a search |

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| A database shows `unavailable` on the health page, or `mongosh` / `psql` cannot connect | Start the service. Mac: `brew services start postgresql@18` and `brew services start mongodb-community@8.0`. Windows: open **Services** from the Start menu and start **postgresql-x64-18** and **MongoDB**. Then check the password in `backend/.env` |
| `brew: command not found` (Mac) | Run the **Next steps** commands Homebrew printed at the end of its installation, or open a new Terminal window |
| `psql: command not found` / `psql is not recognized` | Run step 4 of section 1A or 1B again in this terminal window |
| `mongosh`, `zstd`, `py` or `node` is not recognized (Windows) | Close PowerShell and open a new window after installing. If still missing, reinstall it from the website listed in section 1B |
| `npm.ps1 cannot be loaded because running scripts is disabled` (Windows) | Type `npm.cmd` instead of `npm` |
| `python3.12: command not found` (Mac) | `brew install python@3.12`, then open a new Terminal window |
| `pip install` fails building a package | The environment was made with an unsupported Python. Delete the `backend/.venv` folder and repeat section 3 with Python 3.12, the tested version (3.13 and 3.14 have the same ready-made packages but were not tested) |
| `password authentication failed for user "chessmaster_app"` | The password in `backend/.env` or `PGPASSWORD` is not the one set in section 2. To set a new one, open an administrator session (section 2) and run `\password chessmaster_app` |
| `database "chessmaster" does not exist` | Section 2 was not completed. Run its `CREATE DATABASE` line |
| `... already exists` when running a setup file | The schema was already created. Skip section 4, or start again (below) |
| `must be owner of ...` | The schema was created as a different login. Start again (below) and run section 4 as `chessmaster_app` |
| `Apply MongoDB schemas before importing` | The MongoDB setup file in section 4 was not run on this database |
| `zstd is required on PATH for compressed input` | Install zstd (section 1A or 1B), or decompress the file first and import the `.pgn` (section 5) |
| The importer fails on Windows | Decompress the dataset first and import the `.pgn`; add `--workers 1`; run it from the project's root folder with the environment's `python` as shown |
| The site loads but shows network errors | The backend window (section 6) is not running, or it stopped with an error. Check that window |
| The explorer is slow on the first position | `build_explorer.py` was not run after the import |
| The explorer's "Cost" column is empty | `build_move_quality.py` was not run after the import, or with a `--min-games` too high for the dataset |
| Port 8000 or 5173 is in use | Stop the other program, or change `--port` and set `VITE_API_URL` in `frontend/.env` to match |

**Start again.** This deletes the project's data. Open an administrator session (section 2) and run
`DROP DATABASE chessmaster;` then `CREATE DATABASE chessmaster OWNER chessmaster_app;`. Then run
`mongosh "mongodb://localhost:27017/chessmaster" --eval "db.dropDatabase()"`. Then repeat sections 4 and 5.

**Stop the databases** when finished. Mac: `brew services stop postgresql@18` and
`brew services stop mongodb-community@8.0`. Windows: stop **postgresql-x64-18** and **MongoDB** in Services,
or leave them; they use little memory when idle.

## 10. The three datasets

All three are Lichess rated games from January 2025.

| Dataset | File | Size | Import | Disk used | Players with 10+ games | With engine analysis |
|---|---|---|---|---|---|---|
| **10,000 games** (default) | `data/lichess-2025-01-demo-10k.pgn.zst` | 4 MB | about 20 s | 0.15 GB | 184 | 5,057 (51%) |
| 100,000 games | `data/lichess-2025-01-demo-100k.pgn.zst` | 35 MB | about 3 min 15 s | 1.5 GB | 3,421 | 18,373 (18%) |
| 1,000,000 games | `lichess-2025-01-1m.pgn.zst`, downloaded separately (below) | 452 MB | about 1 hour | about 14 GB | 25,225 | 95,002 (9.5%) |

Times are from a 10-core Mac with 16 GB of memory. To load a larger set, start from empty databases (section
9, "Start again") and change the file name and `--limit` in section 5 to match. For the 1M set, also leave
`--min-games 10` off the third command so that it uses the default of 30.

**Getting the 1M set.** The 10,000 and 100,000-game files are in `data/`. The 1M file is too large for the
submission folder, so it is on Google Drive:

- Link: <https://drive.google.com/file/d/1lF71TgyYrZshej2-esnkKa-JLl6jDUbB/view?usp=sharing> (also in `DATASET-1M-LINK.txt` in the root folder)
- File: `lichess-2025-01-1m.pgn.zst`, 452,223,732 bytes. Save it into `data/`.
- SHA-256: `daf3ddb649a10e2c2532fac800bb4d32f9ca6e147637f28c34f8bdbcf3049098`

To check the download, run `shasum -a 256 data/lichess-2025-01-1m.pgn.zst` on a Mac or
`Get-FileHash data\lichess-2025-01-1m.pgn.zst -Algorithm SHA256` in PowerShell, and compare with the value
above (PowerShell prints it in capitals).

**How the small sets were chosen.** The 1M set is an even 1-in-100 sample of the month. Sampling it again would
leave almost every player with a single game, so the leaderboard, rating charts and player pages would look
empty. The small sets instead take whole players: the most active players of each time class and the most
active titled players, with every game they played, then games with engine analysis, then an even spread over
the month. The 10,000-game set is also weighted so that about half its games have engine analysis, which the
analysis features need. `scripts/make_demo_set.py` is the script that built them from the 1M database.

The performance figures in the report and in `database/benchmarks/` were all measured on the 1M set. Expected
check values for the other two:

| Dataset | `id_fingerprint` | `game_moves` / `game_analysis` | `explorer_buckets` | `move_quality` |
|---|---|---|---|---|
| 100,000 | `592db25c30a4883e9dee14deb91cddabac1f5c498ec18fc8717ed767fbfafb9c` | 100,000 / 18,373 | 67 | 1,790 with `--min-games 10` (487 with the default 30) |
| 1,000,000 | `6ccbf2d83aafcb6c39a9ff370efcc17ee9d2f452eaa0df4a6e7eb75da8919777` | 1,000,000 / 95,002 | about 840 | 2,875 with the default 30 (about 40 s) |

## 11. Tests (optional)

The frontend tests and the backend tests that need no database run straight away:

Mac:

```bash
(cd backend && .venv/bin/python -m pytest -q)
(cd frontend && npm test && npm run build)
```

Windows:

```powershell
cd backend; .venv\Scripts\python -m pytest -q; cd ..
cd frontend; npm.cmd test; npm.cmd run build; cd ..
```

Most backend tests use a separate, empty test database and are skipped without one. To run them all, create
it once in an administrator session (section 2):

```sql
CREATE DATABASE chessmaster_backend_test OWNER chessmaster_app;
```

then, with `PGPASSWORD` set as in section 4, create its schema and point the tests at it.

Mac:

```bash
psql -h localhost -U chessmaster_app -d chessmaster_backend_test -v ON_ERROR_STOP=1 -q -f database/setup/postgres_setup.sql
mongosh "mongodb://localhost:27017/chessmaster_backend_test" --quiet --file database/setup/mongo_setup.js
export CHESSMASTER_TEST_PG_DSN="host=localhost port=5432 dbname=chessmaster_backend_test user=chessmaster_app password=$PGPASSWORD"
(cd backend && .venv/bin/python -m pytest -q)
```

Windows:

```powershell
psql -h localhost -U chessmaster_app -d chessmaster_backend_test -v ON_ERROR_STOP=1 -q -f database\setup\postgres_setup.sql
mongosh "mongodb://localhost:27017/chessmaster_backend_test" --quiet --file database\setup\mongo_setup.js
$env:CHESSMASTER_TEST_PG_DSN = "host=localhost port=5432 dbname=chessmaster_backend_test user=chessmaster_app password=$env:PGPASSWORD"
cd backend; .venv\Scripts\python -m pytest -q; cd ..
```

The tests create and remove their own rows and leave the main `chessmaster` database untouched.

The importer's validation tests need no database. They check, on the first games of any dataset, that invalid
records are rejected and that stored documents match their source. Any of the datasets can be given.

Mac:

```bash
backend/.venv/bin/python database/importer/test_import_lichess.py data/lichess-2025-01-demo-10k.pgn.zst
```

Windows:

```powershell
backend\.venv\Scripts\python database\importer\test_import_lichess.py data\lichess-2025-01-demo-10k.pgn.zst
```

## 12. Where things are

| Path | Contents |
|---|---|
| `backend/` | FastAPI application, its tests, and `README.md` listing every endpoint |
| `frontend/` | React application. `docs/design.md` has the design and the API contract |
| `database/setup/` | The schema in two files (section 4) and the script that generates them from the migrations |
| `database/postgres/migrations/` | The relational schema, step by step |
| `database/mongodb/migrations/` | Collection validators and indexes, step by step |
| `database/README.md` | What each migration does and why |
| `database/constraints.md` | Every constraint and the reason for it |
| `database/diagrams/` | ER diagram and architecture diagram |
| `database/importer/` | Bulk importer and the explorer and move cost builders |
| `database/benchmarks/` | Benchmark scripts, raw results and summaries |
| `queries/` | Standalone SQL and MongoDB queries |
| `checks/` | Read-only scripts that report the schema and the data loaded (section 5) |
| `data/` | The 10,000 and 100,000-game datasets |
| `DATASET-1M-LINK.txt` | Download link and checksum for the 1,000,000-game dataset |
| `README.md` | Detailed database installation notes, including pgAdmin and Compass |
