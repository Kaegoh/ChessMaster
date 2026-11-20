# Game length sorts (shortest, longest) and length filter timings on the local 1M demo set, real tables (migrations 006, 008)
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/length_filter_bench.py [sorts]
# One search = live count, exact total, first page and second page (reported as live/page/exact/page2), in one transaction as the API runs them.
import json
from datetime import datetime, timezone
from pathlib import Path
import os, statistics, sys, time
sys.path.insert(0, '.')
from dotenv import load_dotenv; load_dotenv('.env')
import psycopg
from psycopg.rows import dict_row
from starlette.datastructures import QueryParams
from app import search
FILTER_CASES = ['movesMin=150', 'movesMin=100', 'movesMax=1', 'movesMax=5', 'movesMin=30&movesMax=30', 'movesMin=40',
                'movesMin=100&sort=rating', 'movesMax=5&sort=rating', 'movesMin=60&timeClass=blitz&ratingMin=2000&sort=rating',
                'movesMax=10&player=maia1', 'movesMin=40&line=e4%20c5', 'movesMax=15&timeClass=classical&result=1/2-1/2',
                'movesMin=120&timeClass=bullet', 'movesMax=3&ratingMin=2500&sort=rating']
SORT_CASES = [s + q for s in ('sort=shortest', 'sort=longest') for q in (
    '', '&player=maia1', '&timeClass=classical&ratingMin=2500', '&result=1/2-1/2&timeClass=bullet',
    '&line=e4%20c5', '&turn=11&turnColor=white&turnMove=O-O', '&analysed=true&timeClass=rapid', '&movesMin=40',
    '&movesMax=20', '&dateFrom=2025-01-15&dateTo=2025-01-15', '&opening=Englund', '&ecoFrom=A00&ecoTo=A00&ratingMin=2400',
    '&uploaded=true')]
SORTS = len(sys.argv) > 1 and sys.argv[1] == 'sorts'
CASES = SORT_CASES if SORTS else FILTER_CASES
def one(conn, q):
    t = time.perf_counter()
    with conn.transaction():
        search.set_timeout(conn)
        req = search.parse_page_request(QueryParams(q + '&limit=8'))
        req.filters.position_late = None
        w = search.build_where(conn, req.filters)
        # Same order as the API: exact total first, then the page (length sorts use the total)
        t1 = time.perf_counter(); live = search.count_games(conn, w, True)
        t2 = time.perf_counter(); total = search.count_games(conn, w, False)
        t3 = time.perf_counter(); ids, cur = search.page_ids(conn, w, req, total)
        t4 = time.perf_counter()
        if cur:
            req2 = search.parse_page_request(QueryParams(q + '&limit=8&cursor=' + cur)); search.page_ids(conn, w, req2)
        t5 = time.perf_counter()
    return [round((b - a) * 1000, 1) for a, b in ((t1, t2), (t3, t4), (t2, t3), (t4, t5))], total
OUT = Path(__file__).resolve().parent / 'results' / ('length-sorts.json' if SORTS else 'length-filter.json')
results = {}
with psycopg.connect(os.environ['CHESSMASTER_PG_DSN'], autocommit=True, row_factory=dict_row, prepare_threshold=None) as conn:
    for q in CASES:
        try:
            first = one(conn, q); warm = [one(conn, q) for _ in range(2)]
            results[q] = {'total': first[1], 'first_ms': dict(zip(('live', 'page', 'exact', 'page2'), first[0])),
                          'warm_ms': dict(zip(('live', 'page', 'exact', 'page2'), warm[-1][0]))}
            print(f'{q:60s} total {first[1]:>7}  first live/page/exact/page2 {first[0]}  warm {warm[-1][0]}', flush=True)
        except Exception as e:
            print(q, 'ERROR', type(e).__name__, str(e)[:80], flush=True)
OUT.write_text(json.dumps({'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                           'dataset': '1M demo dataset (local chessmaster)', 'cases': results}, indent=1))
print('saved')
