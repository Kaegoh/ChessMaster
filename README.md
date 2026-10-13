# ChessMaster

INF2003 Database Systems group project, Group 38.
The submitted progress report uses the name MasterChess.

ChessMaster supports searching historical chess games, reviewing player statistics,
studying openings and saving games with personal notes. PostgreSQL holds structured
metadata and application records. MongoDB holds move sequences and analysis, joined
through shared game identifiers.

## Requirements

- PostgreSQL **18.6**
- MongoDB Community Server **8.0.32**

The group uses native installations on Windows and macOS. Docker is not required.
Coordinate version upgrades. Each teammate sets up local databases; Git does not transfer their contents.

## PostgreSQL 18.6

Commands below assume port 5432. Substitute the installation port if it differs.

### Windows

#### 1. Install PostgreSQL

Download **PostgreSQL 18.6 for Windows x86-64** for a 64-bit Intel or AMD machine from the
[EDB PostgreSQL downloads page](https://www.enterprisedb.com/downloads/postgres-postgresql-downloads).
Install the PostgreSQL server and command-line tools. Include pgAdmin if graphical access is preferred.
Keep the administrator password chosen during installation private and note the selected port.

#### 2. Access PostgreSQL

Open the Windows Start menu and search for **SQL Shell (psql)**.
Enter the following to access the administrative database:

| Prompt | Value |
|---|---|
| Server | localhost |
| Database | postgres |
| Port | 5432 |
| Username | postgres |
| Password | The administrator password chosen during installation |

Password characters may not appear while typing. At the `postgres=#` prompt, run:

```sql
SHOW server_version;
```

Confirm the running server reports 18.6 before continuing.

#### 3. Set up the project database

Run this once in the administrative SQL Shell session:

```sql
CREATE ROLE chessmaster_app LOGIN;
```

Set a separate project-role password at the interactive prompt:

```text
\password chessmaster_app
```

Then create the project database:

```sql
CREATE DATABASE chessmaster OWNER chessmaster_app;
```

Do not rerun these creation commands for each connection. The role is a database login,
separate from application user accounts. No password is stored in the repository.
Enter `\q` to leave SQL Shell.

#### 4. Connect to the project database

Open **SQL Shell (psql)** again and use the project connection details:

| Prompt | Value |
|---|---|
| Server | localhost |
| Database | chessmaster |
| Port | 5432 |
| Username | chessmaster_app |
| Password | The project-role password set in step 3 |

Verify the connection:

```sql
SELECT current_database(), current_user;
```

The result should identify chessmaster and chessmaster_app. Enter `\q` to exit.

For PowerShell, if psql is available on PATH:

```powershell
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W
```

If psql is not recognised, use the full executable path. For the default EDB installation:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W
```

Replace the path if a different installation directory was selected. The `&` runs the quoted
executable in PowerShell. Enter the project password when prompted.

For pgAdmin:

1. Open **pgAdmin 4**. Any pgAdmin unlock prompt is separate from the database-role password.
2. Right-click **Servers**, choose **Register > Server**, and name the connection **ChessMaster Local**.
3. In **Connection**, enter host `localhost`, port `5432`, maintenance database `chessmaster`
   and username `chessmaster_app`.
4. Enter the project-role password and save the connection without enabling password saving.
5. Expand the connection and **Databases**, select **chessmaster**, and open **Query Tool**.
6. Run `SELECT current_database(), current_user;` to verify the connection.

If connection is refused, open **Services** from the Start menu and check that the installed
PostgreSQL 18 service is running. Confirm the port matches the installation settings.

### Mac

#### 1. Install PostgreSQL

Download **PostgreSQL 18.6 for macOS**, choosing the package matching Apple silicon or Intel,
from the [EDB PostgreSQL downloads page](https://www.enterprisedb.com/downloads/postgres-postgresql-downloads).
Install the server and command-line tools; pgAdmin is available for graphical access.
Keep the administrator password and selected port private.

Alternatively, with Homebrew installed, run these commands from any directory:

```bash
brew install postgresql@18
brew services start postgresql@18
```

Choose one installation method. The Homebrew formula selects major version 18 and currently
supplies 18.6; it does not permanently pin the minor release. If it supplies a newer minor release,
coordinate the version with the group before proceeding.

#### 2. Access PostgreSQL

For Homebrew, open Terminal and connect to the administrative database:

```bash
"$(brew --prefix postgresql@18)/bin/psql" postgres
```

Homebrew normally uses the current macOS username for this initial administrative connection.
The EDB installer uses the postgres administrator instead. For its default installation path:

```bash
/Library/PostgreSQL/18/bin/psql -h localhost -p 5432 -U postgres -d postgres -W
```

Enter the administrator password chosen during installation. Adjust the executable path or port
if the installation settings differ. In either psql session, verify the running server:

```sql
SHOW server_version;
SELECT version();
```

The server version should be 18.6. Processor, operating system and compiler text may differ.
The confirmed Homebrew installation returned:

```text
PostgreSQL 18.6 (Homebrew) on aarch64-apple-darwin25.6.0, compiled by Apple clang version 21.0.0 (clang-2100.3.34.2), 64-bit
```

#### 3. Set up the project database

Run this once in the administrative psql session:

```sql
CREATE ROLE chessmaster_app LOGIN;
```

Set a separate project-role password interactively:

```text
\password chessmaster_app
```

Then create the project database:

```sql
CREATE DATABASE chessmaster OWNER chessmaster_app;
```

Do not rerun these creation commands for each connection. The role is a database login,
separate from application user accounts. No password is stored in the repository.
Enter `\q` to leave the administrative session.

#### 4. Connect to the project database

For Homebrew, use:

```bash
"$(brew --prefix postgresql@18)/bin/psql" -h localhost -p 5432 -U chessmaster_app -d chessmaster -W
```

For the default EDB installation, use:

```bash
/Library/PostgreSQL/18/bin/psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W
```

Enter the project-role password from step 3. Verify the connection:

```sql
SELECT current_database(), current_user;
```

The result should identify chessmaster and chessmaster_app. Enter `\q` to exit.

If the Homebrew service is stopped, start it before connecting:

```bash
brew services start postgresql@18
```

References: [psql documentation](https://www.postgresql.org/docs/18/app-psql.html)
and [pgAdmin connections](https://www.pgadmin.org/docs/pgadmin4/latest/connecting.html).

## MongoDB Community Server 8.0.32

Use server version **8.0.32**. The MongoDB Shell, mongosh, has its own version number;
verify the server through `db.version()` rather than `mongosh --version`.
These instructions use a localhost development server on port 27017 without database
authentication configured. Keep it bound to localhost; cloud credentials are configured separately.

### Windows

#### 1. Install MongoDB

Download **8.0.32**, platform **Windows x64**, package **msi**, from the
[MongoDB Community Server download page](https://www.mongodb.com/try/download/community).
MongoDB 8.0 supports Windows 11 and Windows Server 2022 on x86-64.

Choose **Complete** setup and **Install MongoD as a Service**. Keep the default service name
**MongoDB**. Compass is an optional graphical viewer.

The server installer does not include mongosh. Install it separately using the
[MongoDB Shell installation guide](https://www.mongodb.com/docs/mongodb-shell/install/)
and add the folder containing mongosh.exe to PATH.

#### 2. Access MongoDB

Open a new PowerShell window:

```powershell
mongosh "mongodb://localhost:27017"
```

If mongosh is not recognised, check its installation and PATH, then reopen PowerShell.
If connection is refused, open **Services**, find **MongoDB**, and start it.

Inside mongosh, run:

```javascript
db.version()
db.runCommand({ ping: 1 })
```

Expect version **8.0.32** and `ok: 1`.

#### 3. Set up the project database

Inside mongosh, select the project database:

```javascript
use chessmaster
db.getName()
```

Expect `chessmaster`. MongoDB persists the database when its first collection is created
or data is written. Selecting it alone does not create a stored database.
Collection definitions and indexes will be supplied with the agreed database model.

Exit the shell:

```javascript
exit
```

#### 4. Connect to the project database

For subsequent sessions, open PowerShell and run:

```powershell
mongosh "mongodb://localhost:27017/chessmaster"
```

Inside the shell, verify:

```javascript
db.getName()
db.runCommand({ ping: 1 })
```

Expect `chessmaster` and `ok: 1`. Exiting the shell leaves the server running.
For Compass, connect with `mongodb://localhost:27017/chessmaster`.
The database appears in the database list after a collection is created or data is written.

### Mac

#### 1. Install MongoDB

With Homebrew installed, run these commands from any directory:

```bash
brew tap mongodb/brew
brew trust mongodb/brew
brew update
brew install mongodb-community@8.0
```

The formula selects the 8.0 series and currently supplies 8.0.32. It does not permanently
pin the patch version; coordinate with the group if a later patch is supplied.
The Homebrew installation includes mongosh and the MongoDB Database Tools.

#### 2. Access MongoDB

Start the service and open the shell:

```bash
brew services start mongodb-community@8.0
mongosh "mongodb://localhost:27017"
```

Inside mongosh, run:

```javascript
db.version()
db.runCommand({ ping: 1 })
```

Expect version **8.0.32** and `ok: 1`.

#### 3. Set up the project database

Inside mongosh, select the project database:

```javascript
use chessmaster
db.getName()
```

Expect `chessmaster`. MongoDB persists the database when its first collection is created
or data is written. Selecting it alone does not create a stored database.
Collection definitions and indexes will be supplied with the agreed database model.

Exit the shell:

```javascript
exit
```

#### 4. Connect to the project database

Open Terminal and run:

```bash
mongosh "mongodb://localhost:27017/chessmaster"
```

Inside the shell, verify:

```javascript
db.getName()
db.runCommand({ ping: 1 })
```

Expect `chessmaster` and `ok: 1`. Exiting the shell leaves the server running.
If connection is refused, check the service with `brew services list` and start it if stopped.
To stop the server when needed:

```bash
brew services stop mongodb-community@8.0
```

References: [MongoDB Windows installation](https://www.mongodb.com/docs/v8.0/tutorial/install-mongodb-on-windows/)
and [MongoDB Mac installation](https://www.mongodb.com/docs/v8.0/tutorial/install-mongodb-on-os-x/).

## Setup status

The GitHub repository is connected. There is no runnable application or project schema yet.
PostgreSQL 18.6 has been installed and verified through Homebrew on one member's Mac.
That member reports completing the PostgreSQL role, database and project-login commands above.
MongoDB Community Server 8.0.32 is also installed locally; its version was reported by that member.

## First implementation milestone

1. Install native PostgreSQL 18.6 using the requirements above and verify the running server.
2. Configure persistent database storage, localhost access and credentials outside Git.
3. Inspect at most 20 complete games with an additional byte limit using streaming decompression.
4. Translate the submitted ERD into schema migrations and agree on keys, constraints and searchable fields.
5. Stream a 1,000-game trial import in bounded batches and retain source identifiers.
6. Validate relationships, duplicate handling, missing fields and representative game searches.
7. Integrate MongoDB move retrieval through the shared identifier, then increase the import size.

Application runtime commands and remaining dependency versions will be documented when implementation begins.

## Data and credentials

Keep monthly Lichess archives outside the repository. Set their paths through configuration;
do not hardcode a member's local path. Never read a complete archive into memory or commit it.
Keep database volumes, dumps, credentials and generated logs outside Git.
The checked-in .gitignore excludes common versions of these files.

Data source: https://database.lichess.org/
