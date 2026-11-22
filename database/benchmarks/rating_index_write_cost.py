# Write cost of game_player (rating, game_id) on the full 1M demo dataset
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/rating_index_write_cost.py
# Reads chessmaster; writes only a scratch table bench_gp in the test database, dropped at the end.
# The scratch table has the three existing game_player indexes but no foreign keys or triggers,
# identical in every variant, so differences isolate the index.
import json
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv('.env')
import psycopg  # noqa: E402

SRC = os.environ['CHESSMASTER_PG_DSN']
DST = os.environ['CHESSMASTER_TEST_PG_DSN']
OUT = Path(__file__).resolve().parent / 'results' / 'rating-index-write-cost.json'
BATCH_GAMES = 2000  # bulk importer batch size limit
UPLOAD_GAMES = 2000  # newest games removed and re-added one game per transaction
REPEATS = 3
COLS = 'game_id, color, player_id, rating, rating_diff, title_at_game'


def load_rows():
    # Whole 1M demo dataset in import order
    with psycopg.connect(SRC) as src:
        return src.execute(
            'SELECT gp.game_id, gp.color, gp.player_id, gp.rating, gp.rating_diff, gp.title_at_game'
            ' FROM game_player gp JOIN games g USING (game_id) ORDER BY g.played_at, gp.game_id, gp.color'
        ).fetchall()


def create_table(conn, rating_index: bool):
    conn.execute('DROP TABLE IF EXISTS bench_gp')
    conn.execute('CREATE TABLE bench_gp (game_id text NOT NULL, color text NOT NULL, player_id bigint NOT NULL,'
                 ' rating integer, rating_diff integer, title_at_game text,'
                 ' PRIMARY KEY (game_id, color), UNIQUE (game_id, player_id))')
    conn.execute('CREATE INDEX bench_gp_history ON bench_gp (player_id, game_id)')
    if rating_index:
        conn.execute('CREATE INDEX bench_gp_rating ON bench_gp (rating, game_id)')


def bulk_load(conn, rows):
    step = BATCH_GAMES * 2
    started = time.perf_counter()
    for i in range(0, len(rows), step):
        with conn.transaction():
            with conn.cursor().copy(f'COPY bench_gp ({COLS}) FROM STDIN') as cp:
                for row in rows[i:i + step]:
                    cp.write_row(row)
    return time.perf_counter() - started


def index_bytes(conn):
    row = conn.execute("SELECT pg_relation_size(oid) FROM pg_class WHERE relname = 'bench_gp_rating'").fetchone()
    return row[0] if row else None


def upload_cycle(conn, rows):
    # Remove the newest games, then add them back one game per transaction
    newest = rows[-UPLOAD_GAMES * 2:]
    ids = sorted({r[0] for r in newest})
    conn.execute('DELETE FROM bench_gp WHERE game_id = ANY(%s)', (ids,))
    conn.execute('VACUUM ANALYZE bench_gp')
    started = time.perf_counter()
    for i in range(0, len(newest), 2):
        with conn.transaction():
            for row in newest[i:i + 2]:
                conn.execute(f'INSERT INTO bench_gp ({COLS}) VALUES (%s, %s, %s, %s, %s, %s)', row)
    return (time.perf_counter() - started) * 1000 / UPLOAD_GAMES


def run(rows, variant):
    with psycopg.connect(DST, autocommit=True) as conn:
        create_table(conn, rating_index=(variant == 'maintained'))
        load_s = bulk_load(conn, rows)
        build_s = None
        if variant == 'rebuilt':
            started = time.perf_counter()
            conn.execute('CREATE INDEX bench_gp_rating ON bench_gp (rating, game_id)')
            build_s = time.perf_counter() - started
        size_after_load = index_bytes(conn)
        conn.execute('VACUUM ANALYZE bench_gp')
        upload_ms = upload_cycle(conn, rows)
        size_after_uploads = index_bytes(conn)
        total = conn.execute('SELECT count(*) FROM bench_gp').fetchone()[0]
    return {'load_s': round(load_s, 2), 'build_s': round(build_s, 2) if build_s is not None else None,
            'upload_ms_per_game': round(upload_ms, 3), 'index_bytes_after_load': size_after_load,
            'index_bytes_after_uploads': size_after_uploads, 'rows_at_end': total}


def main():
    rows = load_rows()
    print(f'{len(rows)} participant rows', flush=True)
    variants = ['none', 'maintained', 'rebuilt']
    raw = {v: [] for v in variants}
    for rep in range(REPEATS):
        for v in variants:
            result = run(rows, v)
            raw[v].append(result)
            print(rep + 1, v, result, flush=True)
    with psycopg.connect(DST, autocommit=True) as conn:
        conn.execute('DROP TABLE IF EXISTS bench_gp')

    def med(v, key):
        values = [r[key] for r in raw[v] if r[key] is not None]
        return round(statistics.median(values), 3) if values else None

    summary = {v: {k: med(v, k) for k in ('load_s', 'build_s', 'upload_ms_per_game')} for v in variants}
    for v in variants:
        summary[v]['index_bytes_after_load'] = raw[v][-1]['index_bytes_after_load']
        summary[v]['index_bytes_after_uploads'] = raw[v][-1]['index_bytes_after_uploads']
    OUT.write_text(json.dumps({
        'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dataset': f'1M demo dataset (local chessmaster): {len(rows)} participant rows, 1,000,000 games',
        'method': ('Scratch table in chessmaster_backend_test with the existing three game_player indexes, no foreign '
                   'keys or triggers. Bulk load: all participant rows of the 1M dataset from an empty table, COPY in '
                   f'batches of {BATCH_GAMES} games per transaction, in import order. Variants: none (no rating index), '
                   'maintained (rating index present during the load), rebuilt (loaded without it, then built). '
                   f'Uploads: the newest {UPLOAD_GAMES} games deleted, then re-inserted one game per transaction, '
                   f'ending at the full dataset. {REPEATS} alternating repeats, medians.'),
        'summary': summary,
        'raw': raw,
    }, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
