# Free text filter (text) timings on the local 1M demo set, real tables
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/text_filter_bench.py
# One search = build (id lookups and method choice), live count, exact total, first page and second page.
import json
from datetime import datetime, timezone
from pathlib import Path
import os, sys, time
sys.path.insert(0, '.')
from dotenv import load_dotenv; load_dotenv('.env')
import psycopg
from psycopg.rows import dict_row
from starlette.datastructures import QueryParams
from app import search
CASES = ['text=magnus', 'text=ma', 'text=drnykterstein', 'text=sicilian', 'text=caro', 'text=english', 'text=zz',
         'text=xyzq', 'text=ma&sort=rating', 'text=sicilian&sort=rating', 'text=sicilian&timeClass=classical&ratingMin=2400&sort=rating',
         'text=ma&sort=longest', 'text=de', 'text=de&sort=rating', 'text=defense', 'text=maia&timeClass=blitz',
         'text=ma&movesMax=5&sort=rating', 'text=al&line=e4%20e5%20Nf3%20Nc6%20Bb5', 'text=al&movesMax=5',
         'text=th&movesMax=5&sort=shortest', 'text=de&ratingMin=2700&sort=shortest',
         'text=ma&line=e4%20e5%20Nf3%20Nc6%20Bb5&sort=longest', 'text=an&line=e4%20e5%20Nf3%20Nc6%20Bb5&sort=rating',
         'text=ma&player=nobody_here_xyz']
def one(conn, q):
    with conn.transaction():
        search.set_timeout(conn)
        req = search.parse_page_request(QueryParams(q + '&limit=8'))
        t0 = time.perf_counter(); w = search.build_where(conn, req.filters)
        if w is None: return {'none': True}, 0
        t1 = time.perf_counter(); search.count_games(conn, w, True)
        t2 = time.perf_counter(); total = search.count_games(conn, w, False)
        t3 = time.perf_counter(); ids, cur = search.page_ids(conn, w, req, total)
        t4 = time.perf_counter()
        if cur: search.page_ids(conn, w, search.parse_page_request(QueryParams(q + '&limit=8&cursor=' + cur)))
        t5 = time.perf_counter()
    return dict(zip(('build', 'live', 'exact', 'page', 'page2'), [round((b - a) * 1000, 1) for a, b in ((t0, t1), (t1, t2), (t2, t3), (t3, t4), (t4, t5))])), total
OUT = Path(__file__).resolve().parent / 'results' / 'text-filter.json'
results = {}
with psycopg.connect(os.environ['CHESSMASTER_PG_DSN'], autocommit=True, row_factory=dict_row, prepare_threshold=None) as conn:
    for q in CASES:
        f, total = one(conn, q); one(conn, q); w, _ = one(conn, q)
        results[q] = {'total': total, 'first_ms': f, 'warm_ms': w}
        print(f'{q:65s} {total:>7} first {f} warm {w}', flush=True)
OUT.write_text(json.dumps({'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                           'dataset': '1M demo dataset (local chessmaster)', 'cases': results}, indent=1))
print('saved')
