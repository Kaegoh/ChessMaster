# Position explorer: precomputed buckets against live counting, on the local chessmaster 1M demo set
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/explorer_compare_bench.py [smoke]
# Read only: runs the GET /api/explorer route logic in process; no table, collection or index is changed.
# Method A (adopted): head document lookup, bucket aggregation, late games added live, top games in SQL.
# Method B (live only): explorer.tally(live=True), every count from game_moves and SQL as for rare positions.
# Each case: one discarded run, then the median of three; both methods must give identical tallies and top games.
import json
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
import chess  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import explorer  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.db import Databases  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.games import CARD_PROJECTION, build_summary, move_docs, summary_rows  # noqa: E402
from app.moves import position_key  # noqa: E402
from app.timing import start_request  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'explorer-compare.json'
RUNS = 3

# Precomputed positions spanning the game counts of the 840 head documents (1,000,000 down to 1,000)
LINES = {
    'start': '',
    '1. e4': 'e4',
    '1. d4 d5': 'd4 d5',
    'Caro-Kann 1. e4 c6': 'e4 c6',
    'London 1. d4 d5 2. Bf4': 'd4 d5 Bf4',
    'Slav 1. d4 d5 2. c4 c6': 'd4 d5 c4 c6',
}
FILTERS = {
    'none': {},
    'blitz, average 2000 to 2400 (whole bands)': {'timeClass': 'blitz', 'ratingMin': '2000', 'ratingMax': '2399'},
    'blitz, average 2050 to 2350 (edge bands by cell)': {'timeClass': 'blitz', 'ratingMin': '2050', 'ratingMax': '2350'},
    'classical, analysed': {'timeClass': 'classical', 'analysed': 'true'},
}
LATE_PLIES = (8, 16, 30, 45)


def fen_of(line: str) -> str:
    board = chess.Board()
    for san in line.split():
        board.push_san(san)
    return board.fen()


def run(db, params: dict, live: bool):
    # Same steps as routers/explorer.py; returns (ms, pg ms, mongo ms, result or error)
    durations = start_request()
    started = time.perf_counter()
    try:
        q = explorer.parse(QueryParams(params))
        with db.transaction() as conn:
            result = explorer.tally(db, conn, q, live=live)
            rows = summary_rows(conn, result['top'])
        docs = move_docs(db, list(rows), CARD_PROJECTION)
        cards = {g: build_summary(row, docs.get(g), None) for g, row in rows.items()}
        body = explorer.response(q, result, cards)
        out = {'tallies': {str(k): v for k, v in result['tallies'].items()}, 'top': result['top'],
               'scope': result['scope'], 'precomputed': result['precomputed'], 'moves': len(body['moves'])}
    except ApiError as e:
        out = {'error': f'{e.status} {e.code}'}
    ms = (time.perf_counter() - started) * 1000
    return ms, durations['pg'], durations['mongo'], out


def measure(db, params: dict, live: bool, runs: int) -> dict:
    run(db, params, live)
    samples = [run(db, params, live) for _ in range(runs)]
    # Near the live limits a run can succeed or time out; successful runs must agree
    ok = [s[3] for s in samples if 'error' not in s[3]]
    assert all(r == ok[0] for r in ok), 'results differ between runs'
    pick = sorted(samples, key=lambda s: s[0])[len(samples) // 2]
    return {'ms': round(statistics.median(s[0] for s in samples), 1), 'pg_ms': round(pick[1], 1),
            'mongo_ms': round(pick[2], 1), 'runs_ms': [round(s[0], 1) for s in samples],
            'errors': [s[3]['error'] for s in samples if 'error' in s[3]],
            'result': ok[0] if ok else samples[0][3]}


def late_game(conn):
    # Fixed long game: lowest ready dataset id with at least 90 plies
    return conn.execute("""
        SELECT g.game_id FROM games g JOIN game_move_tokens t ON t.game_id = g.game_id
        WHERE g.import_state = 'ready' AND g.game_id NOT LIKE 'UPL:%%' AND t.ply_count >= 90
        ORDER BY g.game_id LIMIT 1""").fetchone()['game_id']


def main():
    smoke = 'smoke' in sys.argv[1:]
    runs = 1 if smoke else RUNS
    db = Databases(load_settings())
    db.open()
    heads = {d['_id']['p']: d['games'] for d in db.mongo.explorer_buckets.find({'_id.b': 'head'}, {'games': 1})}
    with db.transaction() as conn:
        game_id = late_game(conn)
        pending = conn.execute('SELECT count(*) AS n FROM explorer_pending').fetchone()['n']
    doc = db.mongo.game_moves.find_one({'_id': game_id}, {'moves.position_before': 1, 'moves.ply': 1})
    by_ply = {m['ply']: m['position_before'] for m in doc['moves']}

    cases = []
    for label, line in LINES.items():
        for fname, f in FILTERS.items():
            cases.append((f'{label} | {fname}', dict(f, fen=fen_of(line)), line))
    for ply in LATE_PLIES:
        key = by_ply[ply]
        cases.append((f'{game_id} before ply {ply} | none', {'fen': key + ' 0 1'}, None))
    if smoke:
        cases = cases[:2] + cases[-1:]

    out_cases = []
    for label, params, line in cases:
        key = position_key(chess.Board(params['fen'])) if line is not None else params['fen'][:-4]
        a = measure(db, params, live=False, runs=runs)
        b = measure(db, params, live=True, runs=runs)
        ra, rb = a['result'], b['result']
        same = 'error' not in ra and 'error' not in rb and ra['tallies'] == rb['tallies'] and ra['top'] == rb['top'] \
            and ra['scope'] == rb['scope']
        row = {'case': label, 'precomputed_games': heads.get(key), 'adopted': a, 'live_only': b,
               'identical': same if 'error' not in rb else None}
        print(f"{label:70} A {a['ms']:8.1f} ms  B {b['ms'] if 'error' not in rb else rb['error']!s:>10}"
              f"  games {ra.get('tallies', {}).get('None', ['-'])[0]}  same {row['identical']}", flush=True)
        out_cases.append(row)

    stats = db.mongo.command('collStats', 'explorer_buckets')
    report = {
        'measured_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dataset': 'local chessmaster, 1M demo set',
        'machine': f'{platform.machine()} {platform.mac_ver()[0]}',
        'method': f'route logic in process, one discarded run then median of {runs}; A = adopted, B = live only',
        'smoke': smoke,
        'explorer_pending_rows': pending,
        'head_documents': len(heads),
        'explorer_buckets': {'documents': stats['count'], 'data_bytes': stats['size'],
                             'storage_bytes': stats['storageSize'], 'index_bytes': stats['totalIndexSize']},
        'live_limits': {'ms': explorer.LIVE_MS, 'games': explorer.LIVE_MAX},
        'cases': out_cases,
    }
    if not smoke:
        OUT.write_text(json.dumps(report, indent=1, default=str))
        print('wrote', OUT)
    db.close()


if __name__ == '__main__':
    main()
