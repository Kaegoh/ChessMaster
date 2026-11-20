# endedBy filter timings and completeness on the local 1M demo set, real tables (migration 009)
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/ended_by_bench.py
# One search = live count, exact total, first page and second page, in one transaction as the API runs them.
import json
import os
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

OUT = Path(__file__).resolve().parent / 'results' / 'ended-by.json'
CASES = [f'endedBy={label}' for label in sorted(search.ENDED_BY)] + [
    'endedBy=checkmate,draw', 'endedBy=checkmate,resignation', 'endedBy=resignation,time',
    'endedBy=checkmate,resignation,time,other',
    'endedBy=checkmate&sort=rating', 'endedBy=other&sort=rating', 'endedBy=other&sort=shortest',
    'endedBy=other&sort=longest', 'endedBy=checkmate&timeClass=classical&ratingMin=2500&sort=rating',
    'endedBy=other&timeClass=classical&ratingMin=2400&sort=longest', 'endedBy=checkmate&line=e4%20c5&sort=shortest',
    'endedBy=resignation&player=maia1', 'endedBy=time&movesMax=10&sort=rating',
    'endedBy=checkmate&' + 'fen=rnb1kbnr%2Fpppp1ppp%2F8%2F4p3%2F6Pq%2F5P2%2FPPPPP2P%2FRNBQKBNR%20w%20KQkq%20-',
]


def one(conn, q):
    with conn.transaction():
        search.set_timeout(conn)
        req = search.parse_page_request(QueryParams(q + '&limit=8'))
        if req.filters.position is not None:
            req.filters.position_late = []  # the fool's mate position is never reached after ply 20
        w = search.build_where(conn, req.filters)
        t1 = time.perf_counter(); search.count_games(conn, w, True)
        t2 = time.perf_counter(); total = search.count_games(conn, w, False)
        t3 = time.perf_counter(); ids, cur = search.page_ids(conn, w, req, total)
        t4 = time.perf_counter()
        if cur:
            search.page_ids(conn, w, search.parse_page_request(QueryParams(q + '&limit=8&cursor=' + cur)))
        t5 = time.perf_counter()
    ms = [round((b - a) * 1000, 1) for a, b in ((t1, t2), (t2, t3), (t3, t4), (t4, t5))]
    return dict(zip(('live', 'exact', 'page', 'page2'), ms)), total


def main():
    results = {}
    with psycopg.connect(os.environ['CHESSMASTER_PG_DSN'], autocommit=True, row_factory=dict_row, prepare_threshold=None) as conn:
        for q in CASES:
            first, total = one(conn, q)
            one(conn, q)
            warm, _ = one(conn, q)  # third run
            results[q] = {'total': total, 'first_ms': first, 'warm_ms': warm}
            print(f'{q:75s} {total:>8} first {first} warm {warm}', flush=True)
        singles = {label: results[f'endedBy={label}']['total'] for label in sorted(search.ENDED_BY)}
        ready = conn.execute("SELECT count(*) AS n FROM games WHERE import_state = 'ready'").fetchone()['n']
        check = {'single_value_totals': singles, 'sum': sum(singles.values()), 'ready_games': ready,
                 'ready_games_without_row': conn.execute(
                     "SELECT count(*) AS n FROM games g WHERE g.import_state = 'ready' AND NOT EXISTS"
                     ' (SELECT 1 FROM game_endings e WHERE e.game_id = g.game_id)').fetchone()['n']}
        print(check)
    OUT.write_text(json.dumps({'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                               'dataset': '1M demo dataset (local chessmaster)', 'partition_check': check,
                               'cases': results}, indent=1))
    print('saved')


if __name__ == '__main__':
    main()
