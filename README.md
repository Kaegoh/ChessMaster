# ChessMaster

INF2003 Database Systems group project, Group 38.
The submitted progress report uses the name MasterChess.

ChessMaster supports searching historical chess games, reviewing player statistics,
studying openings and saving games with personal notes. PostgreSQL holds structured
metadata and application records. MongoDB holds move sequences and analysis, joined
through shared game identifiers.

## Setup status

This is a documentation scaffold. There is no runnable application or database configuration yet.
No GitHub remote has been configured. After the group repository is created and published,
teammates can clone it into their own workspace and follow these instructions.

## First implementation milestone

1. Agree on the local PostgreSQL version and Docker Compose setup.
2. Configure persistent database storage, localhost access and credentials outside Git.
3. Inspect at most 20 complete games with an additional byte limit using streaming decompression.
4. Translate the submitted ERD into schema migrations and agree on keys, constraints and searchable fields.
5. Stream a 1,000-game trial import in bounded batches and retain source identifiers.
6. Validate relationships, duplicate handling, missing fields and representative game searches.
7. Integrate MongoDB move retrieval through the shared identifier, then increase the import size.

Runtime commands and pinned dependencies will be documented when implementation begins.

## Data and credentials

Keep monthly Lichess archives outside the repository. Set their paths through configuration;
do not hardcode a member's local path. Never read a complete archive into memory or commit it.
Keep database volumes, dumps, credentials and generated logs outside Git.
The checked-in .gitignore excludes common versions of these files.

Data source: https://database.lichess.org/
