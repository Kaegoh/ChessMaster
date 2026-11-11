"""Load PGN headers into a separate PostgreSQL database for query benchmarks.

This deliberately omits MongoDB and chess move replay. It must not be used as the
application importer: ready rows here mean ready for SQL benchmark queries only.
"""

import argparse
import getpass
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

from import_lichess import event_identity, number, optional, played_at, supplied_headers


GAME_SITE = re.compile(r"https://lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?")
PLAYER = re.compile(r"[A-Za-z0-9_-]{2,30}")
MOVE = re.compile(r"(?<!\S)\d+\.(?:\.\.)?\s*[A-Za-z][A-Za-z0-9+#=!?-]*")
CONTROL = re.compile(r"([0-9]+)\+([0-9]+)")
ECO = re.compile(r"[A-E][0-9]{2}")

STAGE_COLUMNS = (
    "game_id", "source_url", "result", "termination", "played_at", "rated",
    "content_hash", "analysis_available", "white_name", "black_name",
    "white_rating", "black_rating", "white_diff", "black_diff",
    "white_title", "black_title", "white_country", "black_country",
    "eco", "opening_name", "control", "base", "increment",
    "event_kind", "tournament_id",
)


def records(path):
    """Yield one bounded PGN record at a time from this Lichess archive format."""
    lines = []
    with path.open(encoding="utf-8-sig", newline=None) as stream:
        for line in stream:
            if line.startswith('[Event "') and lines:
                yield "".join(lines)
                lines = []
            lines.append(line)
        if lines:
            yield "".join(lines)


def parse_record(raw):
    headers = supplied_headers(raw)
    site = headers.get("Site", "")
    match = GAME_SITE.fullmatch(site)
    if not match:
        raise ValueError("unrecognised Lichess Site ID")
    if headers.get("Variant", "Standard") not in ("Standard", "Chess"):
        raise ValueError("nonstandard variant")
    if headers.get("SetUp") not in (None, "0", "1") or (headers.get("SetUp") == "1") != ("FEN" in headers):
        raise ValueError("invalid SetUp/FEN headers")
    white, black = headers.get("White", ""), headers.get("Black", "")
    if not PLAYER.fullmatch(white) or not PLAYER.fullmatch(black) or white.lower() == black.lower():
        raise ValueError("invalid players")
    result = headers.get("Result")
    if result not in ("1-0", "0-1", "1/2-1/2", "*"):
        raise ValueError("invalid result")
    parts = re.split(r"\n\s*\n", raw, maxsplit=1)
    if len(parts) != 2 or not MOVE.search(parts[1]):
        raise ValueError("no moves")
    if "\x00" in raw:
        raise ValueError("NUL character")

    control = optional(headers, "TimeControl")
    numeric = CONTROL.fullmatch(control or "")
    base, increment = (int(numeric[1]), int(numeric[2])) if numeric else (None, None)
    if numeric and max(base, increment) > 2147483647:
        raise ValueError("time control outside SQL integer range")
    eco = optional(headers, "ECO")
    if eco is not None and not ECO.fullmatch(eco):
        raise ValueError("invalid ECO")
    event = optional(headers, "Event")
    tournament = event_identity(event)
    rated = True if event and event.startswith("Rated ") else False if event and event.startswith("Casual ") else None
    canonical = raw.replace("\r\n", "\n").replace("\r", "\n").strip("\n") + "\n"
    return (
        match[1], site, result, optional(headers, "Termination"), played_at(headers),
        rated, hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        False, white, black,  # no MongoDB analysis documents are loaded
        number(headers, "WhiteElo", True), number(headers, "BlackElo", True),
        number(headers, "WhiteRatingDiff"), number(headers, "BlackRatingDiff"),
        optional(headers, "WhiteTitle"), optional(headers, "BlackTitle"),
        optional(headers, "WhiteCountry"), optional(headers, "BlackCountry"),
        eco, optional(headers, "Opening"), control, base, increment,
        tournament[0] if tournament else None, tournament[1] if tournament else None,
    )


def prepare_stage(conn):
    conn.execute("""
        CREATE TEMP TABLE bench_stage (
            game_id text COLLATE "C" PRIMARY KEY, source_url text, result text,
            termination text, played_at timestamptz, rated boolean,
            content_hash text, analysis_available boolean,
            white_name text, black_name text, white_rating integer,
            black_rating integer, white_diff integer, black_diff integer,
            white_title text, black_title text, white_country text,
            black_country text, eco text, opening_name text,
            control text, base integer, increment integer,
            event_kind text, tournament_id text
        ) ON COMMIT DELETE ROWS
    """)


def load_batch(conn, rows):
    # DDL and writes share one transaction: an error rolls back both, including
    # trigger changes. This is safe only in the dedicated benchmark database.
    with conn.transaction():
        conn.execute("ALTER TABLE games DISABLE TRIGGER USER")
        conn.execute("ALTER TABLE game_player DISABLE TRIGGER USER")
        with conn.cursor().copy("COPY bench_stage (" + ",".join(STAGE_COLUMNS) + ") FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
        conflict = conn.execute("""
            SELECT s.game_id FROM bench_stage s JOIN games g USING (game_id)
            WHERE s.content_hash <> g.content_hash LIMIT 1
        """).fetchone()
        if conflict:
            raise ValueError(f"existing game has different source content: {conflict[0]}")
        conn.execute("""
            INSERT INTO players (source, lichess_id, username, country_code)
            SELECT DISTINCT ON (lower(x.name)) 'lichess', lower(x.name), x.name, x.country
            FROM bench_stage s CROSS JOIN LATERAL
                 (VALUES (s.white_name, s.white_country), (s.black_name, s.black_country)) x(name, country)
            ORDER BY lower(x.name), x.name
            ON CONFLICT (lichess_id) DO NOTHING
        """)
        conn.execute("""
            INSERT INTO opening (eco, name)
            SELECT DISTINCT eco, opening_name FROM bench_stage
            WHERE opening_name IS NOT NULL
            ON CONFLICT (eco, name) DO NOTHING
        """)
        conn.execute("""
            INSERT INTO time_control (notation, base_seconds, increment_seconds)
            SELECT DISTINCT control, base, increment FROM bench_stage
            WHERE control IS NOT NULL
            ON CONFLICT (notation) DO NOTHING
        """)
        conn.execute("""
            INSERT INTO tournament (source, event_kind, source_tournament_id)
            SELECT DISTINCT 'lichess', event_kind, tournament_id FROM bench_stage
            WHERE event_kind IS NOT NULL
            ON CONFLICT (source, event_kind, source_tournament_id) DO NOTHING
        """)
        inserted = conn.execute("""
            INSERT INTO games (
                game_id, source, source_url, result, termination, played_at,
                rated, opening_id, tournament_id, time_control_id,
                import_state, content_hash, analysis_available
            )
            SELECT s.game_id, 'lichess', s.source_url, s.result, s.termination,
                   s.played_at, s.rated, o.opening_id, t.tournament_id,
                   tc.time_control_id, 'ready', s.content_hash, s.analysis_available
            FROM bench_stage s
            LEFT JOIN opening o ON o.eco IS NOT DISTINCT FROM s.eco AND o.name = s.opening_name
            LEFT JOIN tournament t ON t.source = 'lichess' AND t.event_kind = s.event_kind
                                  AND t.source_tournament_id = s.tournament_id
            LEFT JOIN time_control tc ON tc.notation = s.control
            ON CONFLICT (game_id) DO NOTHING
        """)
        conn.execute("""
            INSERT INTO game_player (game_id, color, player_id, rating, rating_diff, title_at_game)
            SELECT s.game_id, x.color, p.player_id, x.rating, x.rating_diff, x.title
            FROM bench_stage s CROSS JOIN LATERAL
                 (VALUES ('white', s.white_name, s.white_rating, s.white_diff, s.white_title),
                         ('black', s.black_name, s.black_rating, s.black_diff, s.black_title))
                 x(color, name, rating, rating_diff, title)
            JOIN players p ON p.lichess_id = lower(x.name)
            ON CONFLICT (game_id, color) DO NOTHING
        """)
        incomplete = conn.execute("""
            SELECT s.game_id FROM bench_stage s
            LEFT JOIN game_player w ON w.game_id = s.game_id AND w.color = 'white'
            LEFT JOIN game_player b ON b.game_id = s.game_id AND b.color = 'black'
            WHERE w.game_id IS NULL OR b.game_id IS NULL LIMIT 1
        """).fetchone()
        if incomplete:
            raise ValueError(f"game lacks a participant: {incomplete[0]}")
        conn.execute("ALTER TABLE game_player ENABLE TRIGGER USER")
        conn.execute("ALTER TABLE games ENABLE TRIGGER USER")
        return inserted.rowcount


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pgn", type=Path)
    parser.add_argument("--limit", type=int, default=10000, help="PGN records to inspect; default 10000")
    parser.add_argument("--batch-size", type=int, default=10000)
    parser.add_argument("--load", action="store_true", help="write to chessmaster_bench; otherwise parse only")
    parser.add_argument("--password-prompt", action="store_true")
    parser.add_argument("--pg-dsn", default="host=localhost port=5432 dbname=chessmaster_bench user=chessmaster_app")
    args = parser.parse_args()
    if args.limit < 1 or args.batch_size < 1 or not args.pgn.is_file():
        parser.error("provide an existing PGN file and positive limit/batch size")
    options = conninfo_to_dict(args.pg_dsn)
    if "password" in options:
        parser.error("do not put a password in command arguments")
    if args.password_prompt and not args.load:
        parser.error("--password-prompt is only needed with --load")

    conn = None
    if args.load:
        if args.password_prompt:
            options["password"] = getpass.getpass("PostgreSQL password: ")
        options["connect_timeout"] = 10
        conn = psycopg.connect(**options, autocommit=True)
        if conn.execute("SELECT current_database()").fetchone()[0] != "chessmaster_bench":
            conn.close()
            parser.error("loads are allowed only in the separate chessmaster_bench database")
        conn.execute("SET search_path = public, pg_catalog")
        required = conn.execute("""
            SELECT to_regclass('public.games'), to_regclass('public.game_player'),
                   to_regclass('public.players'), to_regclass('public.opening'),
                   to_regclass('public.time_control'), to_regclass('public.tournament')
        """).fetchone()
        if any(item is None for item in required):
            conn.close()
            parser.error("apply PostgreSQL migrations 001 and 002 to chessmaster_bench first")
        prepare_stage(conn)

    counts = Counter()
    rows = []
    try:
        for raw in records(args.pgn):
            if counts["processed"] >= args.limit:
                break
            counts["processed"] += 1
            try:
                rows.append(parse_record(raw))
                counts["accepted"] += 1
            except ValueError as error:
                counts["skipped: " + str(error)] += 1
            if len(rows) >= args.batch_size:
                if conn:
                    counts["inserted"] += load_batch(conn, rows)
                rows.clear()
                print(json.dumps(counts, sort_keys=True), flush=True)
        if rows and conn:
            counts["inserted"] += load_batch(conn, rows)
        if conn:
            conn.execute("ANALYZE players")
            conn.execute("ANALYZE opening")
            conn.execute("ANALYZE time_control")
            conn.execute("ANALYZE games")
            conn.execute("ANALYZE game_player")
        print(json.dumps(counts, sort_keys=True), flush=True)
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
