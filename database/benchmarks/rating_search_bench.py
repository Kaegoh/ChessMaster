# Read side benchmark for game search by rating (migration 005 and the walk or collect choice)
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/rating_search_bench.py
# Reads chessmaster only; the no index variant drops the index inside a transaction that is rolled back
import json
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'rating-search-read.json'
RUNS = 4  # first run is cold and discarded
QUERIES = [
    '', 'sort=rating', 'opening=Sicilian&sort=rating', 'ratingMin=2500', 'ratingMin=2500&sort=rating',
    'ratingMin=2700&sort=rating', 'timeClass=blitz&ratingMin=2400&opening=Sicilian&sort=rating',
    'ratingMin=2000&ratingMax=2100&sort=rating', 'ratingMin=1500&ratingMax=1600',
    'ratingMin=1500&ratingMax=1600&sort=rating', 'ratingMin=1500&ratingMax=1600&timeClass=rapid&sort=rating',
    'ratingMin=1500&ratingMax=1600&ratingOf=white', 'ratingMin=1500&ratingMax=1600&ratingOf=white&sort=rating',
    'ratingMin=800&ratingMax=900&sort=rating', 'ratingMin=800&ratingMax=900&ratingOf=white&sort=rating',
    'ratingMax=1600&sort=rating', 'ratingMax=1600&ratingOf=white&sort=rating', 'ratingMax=800&sort=rating',
    'ratingMax=2500&sort=rating', 'ratingMin=1500&ratingMax=1600&opening=Sicilian',
]
DEEP_PAGES = [2500, 1600, 1200]  # top rated list continued from these ratings
# Average filter as first written: a per game aggregate subquery
OLD_AVG = ('(SELECT avg(r.rating) FROM game_player r WHERE r.game_id = g.game_id'
           ' HAVING count(r.rating) = 2) BETWEEN %(lo)s AND %(hi)s')


def median_ms(fn):
    times, result = [], None
    for _ in range(RUNS):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - started) * 1000)
    return round(statistics.median(times[1:]), 1), result


def page_with(conn, req, w, method):
    # chosen: the backend's own choice including the walk budget; walk and collect are forced,
    # with no budget, to show what each method costs on its own
    if method == 'chosen':
        return search.page_ids(conn, w, req)
    saved = search.rating_method, search.WALK_BUDGET
    search.rating_method = lambda *_: (method, None)
    search.WALK_BUDGET = '1h'
    try:
        return search.page_ids(conn, w, req)
    finally:
        search.rating_method, search.WALK_BUDGET = saved


def measure(conn, label):
    rows = []
    for query in QUERIES:
        req = search.parse_page_request(QueryParams(query))
        w = search.build_where(conn, req.filters)
        row = {'query': query or '(none)', 'variant': label}
        if req.sort == 'rating':
            row['method_chosen'], row['walk_ceiling'] = search.rating_method(conn, req.filters)
            row['page_walk_ms'], walked = median_ms(lambda: page_with(conn, req, w, 'walk'))
            row['page_collect_ms'], collected = median_ms(lambda: page_with(conn, req, w, 'collect'))
            row['walk_equals_collect'] = walked[0] == collected[0]
        row['page_ms'], _ = median_ms(lambda: page_with(conn, req, w, 'chosen'))
        row['exact_count_ms'], n = median_ms(lambda: search.count_games(conn, w, capped=False))
        row['capped_count_ms'], _ = median_ms(lambda: search.count_games(conn, w, capped=True))
        row['matches'] = n
        rows.append(row)
        print(row, flush=True)
    for key in DEEP_PAGES:
        req = search.parse_page_request(QueryParams('sort=rating'))
        req.cursor = {'phase': 1, 'key': key, 'id': '~'}
        w = search.build_where(conn, req.filters)
        ms, _ = median_ms(lambda: search.page_ids(conn, w, req))
        rows.append({'query': f'sort=rating, next page from rating {key}', 'variant': label, 'page_ms': ms})
        print(rows[-1], flush=True)
    for lo, hi in ((1500, 1600), (2500, 4000)):
        sql = f"SELECT count(*) AS n FROM games g WHERE g.import_state = 'ready' AND {OLD_AVG}"
        ms, _ = median_ms(lambda: conn.execute(sql, {'lo': lo, 'hi': hi}).fetchone())
        rows.append({'query': f'average {lo} to {hi}, first formulation, exact count', 'variant': label,
                     'exact_count_ms': ms})
        print(rows[-1], flush=True)
    return rows


def main():
    with psycopg.connect(os.environ['CHESSMASTER_PG_DSN'], row_factory=dict_row) as conn:
        exists = conn.execute("SELECT to_regclass('game_player_rating_order') AS i").fetchone()['i']
        if not exists:
            sys.exit('Apply migration 005 first')
        meta = conn.execute(
            "SELECT (SELECT count(*) FROM games WHERE import_state = 'ready') AS games,"
            " (SELECT count(*) FROM game_player) AS participants,"
            " pg_relation_size('game_player_rating_order') AS index_bytes,"
            ' percentile_cont(ARRAY[0.25, 0.5, 0.75]) WITHIN GROUP (ORDER BY rating) AS rating_quartiles'
            ' FROM game_player').fetchone()
        conn.commit()
        results = measure(conn, 'with_index')
        conn.execute('DROP INDEX game_player_rating_order')
        results += measure(conn, 'without_index')
        conn.rollback()
    OUT.write_text(json.dumps({
        'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'machine': f'{platform.system()} {platform.machine()}, PostgreSQL 18.6 local',
        'dataset': {k: (float(v) if k == 'index_bytes' else v) for k, v in meta.items()},
        'walk_skip_limit': search.WALK_SKIP_LIMIT,
        'walk_budget': search.WALK_BUDGET,
        'method': f'Median of {RUNS - 1} warm runs after one cold run, milliseconds, backend search functions on one '
                  'connection. without_index drops game_player_rating_order inside a transaction that is rolled back.',
        'results': results,
    }, indent=1, default=str))
    print('saved', OUT)


if __name__ == '__main__':
    main()
