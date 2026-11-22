# Move filter checks on the real game_move_tokens table (migration 006), local 1M demo set
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/move_filter_checks.py first|warm|concurrent|pending
# first: first search after a PostgreSQL restart (run straight after the restart; the OS file cache is not cleared)
# pending: deletes and reinserts the token rows of the newest 2,000 games one per transaction (rows are restored
# unchanged; backfill_search_tables.py restores any row left missing by an interruption)
import json
import statistics
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
import os  # noqa: E402

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'move-filter-checks.json'
CASES = [
    'line=e4',
    'line=e4%20c5&timeClass=blitz&ratingMin=2000&sort=rating',
    'line=d4%20d5%20Nc3&timeClass=bullet&sort=rating',
    'turn=3&turnColor=black&turnMove=Nf6&timeClass=classical',
    'turn=11&turnColor=white&turnMove=O-O',
    'turn=11&turnColor=white&turnMove=O-O&ratingMin=2500&sort=rating',
    'turn=2&turnColor=black&turnMove=Ke7',
    'line=e4%20c5&turn=15&turnColor=white&turnMove=h3',
]
THREADS = 8
ROUNDS = 5
UPLOADS = 2000


def one_search(conn, query):
    # One API search: live count, first page and exact total, in one transaction as the API runs it
    started = time.perf_counter()
    with conn.transaction():
        search.set_timeout(conn)
        req = search.parse_page_request(QueryParams(query + '&limit=8'))
        w = search.build_where(conn, req.filters)
        live = search.count_games(conn, w, True)
        ids, _ = search.page_ids(conn, w, req)
        total = search.count_games(conn, w, False)
    return (time.perf_counter() - started) * 1000, live, len(ids), total


def connect():
    return psycopg.connect(os.environ['CHESSMASTER_PG_DSN'], autocommit=True, row_factory=dict_row)


def run_first():
    out = {}
    with connect() as conn:
        for q in CASES:
            first = one_search(conn, q)
            second = one_search(conn, q)
            out[q] = {'first_ms': round(first[0], 1), 'second_ms': round(second[0], 1), 'total': first[3]}
            print(q, out[q], flush=True)
    return out


def run_warm():
    out = {}
    with connect() as conn:
        for q in CASES:
            one_search(conn, q)
            times = [one_search(conn, q) for _ in range(3)]
            out[q] = {'ms': round(statistics.median(t[0] for t in times), 1), 'total': times[0][3]}
            print(q, out[q], flush=True)
    return out


def run_concurrent():
    out = {}
    with connect() as conn:
        single = [one_search(conn, q)[0] for _ in range(2) for q in CASES]
    results, errors = [], []

    def worker(offset):
        try:
            with connect() as conn:
                for r in range(ROUNDS):
                    for i in range(len(CASES)):
                        results.append(one_search(conn, CASES[(i + offset + r) % len(CASES)])[0])
        except Exception as error:  # recorded, not hidden
            errors.append(repr(error))

    started = time.perf_counter()
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - started

    def pct(values, p):
        values = sorted(values)
        return round(values[min(len(values) - 1, int(p * len(values)))], 1)

    out = {'threads': THREADS, 'searches': len(results), 'errors': errors, 'wall_s': round(wall, 1),
           'searches_per_s': round(len(results) / wall, 1),
           'single_p50_ms': pct(single, 0.5), 'single_p95_ms': pct(single, 0.95),
           'concurrent_p50_ms': pct(results, 0.5), 'concurrent_p95_ms': pct(results, 0.95),
           'concurrent_max_ms': pct(results, 1.0)}
    print(out, flush=True)
    return out


def run_pending():
    out = {}
    with connect() as conn:
        newest = [r['game_id'] for r in conn.execute(
            "SELECT game_id FROM games WHERE import_state = 'ready' AND played_at IS NOT NULL"
            ' ORDER BY played_at DESC, game_id DESC LIMIT %s', (UPLOADS,)).fetchall()]
        rows = conn.execute('SELECT game_id, ply_count, tokens FROM game_move_tokens WHERE game_id = ANY(%s)',
                            (newest,)).fetchall()
        assert len(rows) == UPLOADS
        out['before'] = {q: one_search(conn, q)[0] for q in CASES[:4]}
        try:
            conn.execute('DELETE FROM game_move_tokens WHERE game_id = ANY(%s)', (newest,))
            conn.execute("SELECT gin_clean_pending_list('game_move_tokens_search')")
            started = time.perf_counter()
            for r in rows:
                conn.execute('INSERT INTO game_move_tokens (game_id, ply_count, tokens) VALUES (%s, %s, %s)',
                             (r['game_id'], r['ply_count'], r['tokens']))
            out['upload_ms_per_game'] = round((time.perf_counter() - started) * 1000 / UPLOADS, 3)
        finally:
            restored = conn.execute('SELECT count(*) AS n FROM game_move_tokens WHERE game_id = ANY(%s)',
                                    (newest,)).fetchone()['n']
            out['restored_rows'] = restored
        out['with_pending_list'] = {}
        for q in CASES[:4]:
            one_search(conn, q)
            out['with_pending_list'][q] = round(statistics.median(one_search(conn, q)[0] for _ in range(3)), 1)
        t = time.perf_counter()
        out['pages_cleaned'] = conn.execute("SELECT gin_clean_pending_list('game_move_tokens_search') AS n").fetchone()['n']
        out['clean_ms'] = round((time.perf_counter() - t) * 1000, 1)
        out['after_clean'] = {}
        for q in CASES[:4]:
            one_search(conn, q)
            out['after_clean'][q] = round(statistics.median(one_search(conn, q)[0] for _ in range(3)), 1)
    print(json.dumps(out, indent=1), flush=True)
    return out


def main():
    section = sys.argv[1]
    data = {'first': run_first, 'warm': run_warm, 'concurrent': run_concurrent, 'pending': run_pending}[section]()
    results = json.loads(OUT.read_text()) if OUT.exists() else {}
    results[section] = {'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'data': data}
    results['method'] = ('Local 1M demo set, real game_move_tokens table. One search = live count (capped), first page '
                         'and exact total in one transaction, as the API runs them. Times in ms.')
    OUT.write_text(json.dumps(results, indent=1, default=str))
    print('saved', section)


if __name__ == '__main__':
    main()
