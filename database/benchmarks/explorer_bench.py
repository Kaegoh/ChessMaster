# Position explorer speed on the 1M set: GET /api/explorer on the precomputed (explorer_buckets) path and
# on the live path, with and without filters, plus the same counts with the buckets bypassed.
# Run from backend/ with backend/.venv, with the backend running (see backend/README.md):
#   .venv/bin/python ../database/benchmarks/explorer_bench.py [smoke] [--base-url URL] [--runs N] [--warmups N]
#                                                             [--skip-direct] [--skip-checks]
# smoke: a few cases, 3 runs, nothing saved. Connection settings come from backend/.env (never printed).
# Reads only: HTTP GET requests, SELECT and find/aggregate. No table, collection or index is created or changed.
# Sections of the saved JSON:
#   http     every position x filter case through the running backend (end-to-end and Server-Timing)
#   direct   explorer.tally called in this process: buckets as served, position counted live with the
#            all-games scope still from the buckets, and no buckets at all (tally(live=True))
#   checks   API counts against a count written here from MongoDB game_moves and PostgreSQL
import argparse
import http.client
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
import chess  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import explorer, timing  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.db import Databases  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.moves import position_hash, position_key  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'explorer.json'
RUNS = 20
WARMUPS = 2
RETRY_SECONDS = 120  # a refused connection (backend restarting) is retried for this long

# (label, moves from the start). Game counts in the comments are from the 1M set on 19 Nov 2026; the script
# reads the path (bucket or live) and the counts again on every run.
BUCKET_POSITIONS = [
    ('start position', ''),                                                        # 1,000,000
    ('after 1. e4', 'e4'),                                                         # 582,218
    ('after 1. d4', 'd4'),                                                         # 251,096
    ('1. e4 e5', 'e4 e5'),                                                         # 229,698
    ('1. e4 e5 2. Nf3 Nc6', 'e4 e5 Nf3 Nc6'),                                      # 89,981
    ('after 1. Nf3', 'Nf3'),                                                       # 36,313
    ('QGD 3. Nc3 Nf6 (6 plies)', 'd4 d5 c4 e6 Nc3 Nf6'),                           # 7,270
    ('Open Sicilian 5. Nc3 (9 plies)', 'e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3'),       # 4,343
    ('1. e4 e5 2. Qf3 (3 plies, low rated)', 'e4 e5 Qf3'),                         # 2,757
    ('Najdorf 5... a6 (10 plies)', 'e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6'),        # 2,684
    ('Accelerated Dragon 6. Be3 (11 plies, deepest bucket)', 'e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 g6 Nc3 Bg7 Be3'),  # 1,123
    ('QGD 4. Bg5 Be7 (8 plies)', 'd4 d5 c4 e6 Nc3 Nf6 Bg5 Be7'),                   # 1,114
]
LIVE_POSITIONS = [
    ('1. Nf3 b6 (just under the threshold)', 'Nf3 b6'),                            # 994
    ('Giuoco Piano 7. Nc3 (13 plies)', 'e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+ Nc3'),  # 390
    ('Ruy Lopez 5... Be7 (10 plies)', 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7'),      # 313
    ('Ruy Lopez closed 8... O-O (16 plies)', 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O'),  # 103
    ('1. e4 e5 2. Ke2 (3 plies)', 'e4 e5 Ke2'),                                    # 38
    ('Ruy Lopez Chigorin 11... Qc7 (22 plies)',
     'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Na5 Bc2 c5 d4 Qc7'),  # 20
    ("King's Indian Mar del Plata 12... g5 (24 plies)",
     'd4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5 O-O Nc6 d5 Ne7 Ne1 Nd7 Be3 f5 f3 f4 Bf2 g5'),  # 3
    ('1. e4 e5 2. Ke2 Ke7 (4 plies)', 'e4 e5 Ke2 Ke7'),                            # 1
    ('never reached (1. h4 a5 ... 4. hxg7 axb2)', 'h4 a5 h5 a4 h6 a3 hxg7 axb2'),  # 0
]
FILTERS = [
    ('none', ''),
    ('rating 2000-2500', 'ratingMin=2000&ratingMax=2500'),
    ('bullet', 'timeClass=bullet'),
    ('classical', 'timeClass=classical'),
    ('analysed', 'analysed=true'),
    ('classical + analysed', 'timeClass=classical&analysed=true'),
    ('blitz + 2000-2500 + analysed', 'timeClass=blitz&ratingMin=2000&ratingMax=2500&analysed=true'),
]
# direct section: bucket positions, each with these filters
DIRECT_POSITIONS = ['start position', 'after 1. e4', '1. e4 e5 2. Nf3 Nc6', 'after 1. Nf3',
                    'QGD 3. Nc3 Nf6 (6 plies)', 'Open Sicilian 5. Nc3 (9 plies)', 'Najdorf 5... a6 (10 plies)',
                    'Accelerated Dragon 6. Be3 (11 plies, deepest bucket)']
DIRECT_FILTERS = ['none', 'rating 2000-2500', 'classical + analysed']
# checks section
CHECK_POSITIONS = ['start position', 'after 1. e4', '1. e4 e5 2. Nf3 Nc6', 'Najdorf 5... a6 (10 plies)',
                   'QGD 4. Bg5 Be7 (8 plies)', '1. e4 e5 2. Qf3 (3 plies, low rated)',
                   '1. Nf3 b6 (just under the threshold)', 'Ruy Lopez Chigorin 11... Qc7 (22 plies)']
CHECK_FILTERS = ['none', 'rating 2000-2500', 'classical + analysed', 'blitz + 2000-2500 + analysed']


def key_after(line):
    board = chess.Board()
    for san in line.split():
        board.push_san(san)
    return position_key(board)


def stats(values):
    # p95 by nearest rank: with 20 runs it is the 19th fastest
    ordered = sorted(values)
    return {'min': round(ordered[0], 1), 'median': round(statistics.median(ordered), 1),
            'p95': round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 1), 'max': round(ordered[-1], 1)}


def tally_counts(status_list):
    return {str(s): status_list.count(s) for s in sorted(set(status_list))}


# HTTP section

class Client:
    # One keep-alive connection, as a browser holds; a refused or dropped connection is retried
    def __init__(self, base_url):
        parts = urlsplit(base_url)
        self.host, self.port = parts.hostname, parts.port or 80
        self.conn = None
        self.reconnects = 0

    def get(self, path):
        deadline = time.monotonic() + RETRY_SECONDS
        while True:
            try:
                if self.conn is None:
                    self.conn = http.client.HTTPConnection(self.host, self.port, timeout=60)
                    self.conn.connect()
                started = time.perf_counter()
                self.conn.request('GET', path)
                response = self.conn.getresponse()
                body = response.read()
                ms = (time.perf_counter() - started) * 1000
                return response.status, body, ms, parse_server_timing(response.getheader('server-timing'))
            except (OSError, http.client.HTTPException):
                self.conn = None
                self.reconnects += 1
                if time.monotonic() > deadline:
                    raise
                time.sleep(2)


def parse_server_timing(header):
    out = {}
    for part in (header or '').split(','):
        name, _, dur = part.strip().partition(';dur=')
        if dur:
            out[name] = float(dur)
    return out


def http_case(client, heads, label, line, filter_label, query, runs, warmups):
    key = key_after(line)
    path = '/api/explorer?fen=' + quote(key) + ('&' + query if query else '')
    while True:
        # A reconnect means the backend was restarted: start the case again so the timed runs are all warm
        before = client.reconnects
        warm = [client.get(path) for _ in range(warmups)]
        timed = [client.get(path) for _ in range(runs)]
        if client.reconnects == before:
            break
        print('  backend connection lost, case repeated', flush=True)
    statuses = [t[0] for t in timed]
    status, body = timed[-1][0], json.loads(timed[-1][1])
    row = {'position': label, 'line': line, 'plies': len(line.split()), 'key': key, 'filter': filter_label,
           'query': query, 'path': 'bucket' if key in heads else 'live', 'status': status,
           'statuses': tally_counts(statuses), 'runs': runs, 'warmups': warmups,
           'first_request_ms': round(warm[0][2], 1) if warm else None}
    if status == 200:
        row.update(games=body['position']['games'], scope_games=body['scopeGames'], moves=len(body['moves']),
                   top_games=len(body['topGames']), response_bytes=len(timed[-1][1]))
    else:
        row['error'] = body.get('error', {}).get('code')
    row['end_to_end_ms'] = stats([t[2] for t in timed])
    for name in ('pg', 'mongo', 'app'):
        row[f'server_{name}_ms'] = stats([t[3].get(name, 0.0) for t in timed])
    row['end_to_end_runs_ms'] = [round(t[2], 1) for t in timed]
    print(f"{row['path']:6} {label} | {filter_label}: games {row.get('games')}, status {row['statuses']},"
          f" end-to-end {row['end_to_end_ms']}, pg {row['server_pg_ms']['median']},"
          f" mongo {row['server_mongo_ms']['median']}", flush=True)
    return row


# Direct section: explorer.tally in this process, the three ways

def only_scope_head(original):
    # The position is treated as not precomputed; the all-games scope count still comes from the buckets,
    # which is what a rare position gets from the endpoint
    return lambda mongo, keys: original(mongo, [k for k in keys if k == explorer.cells.SCOPE])


def direct_once(db, q, mode):
    durations = timing.start_request()
    original = explorer._heads
    if mode == 'live_position':
        explorer._heads = only_scope_head(original)
    started = time.perf_counter()
    try:
        with db.transaction() as conn:
            result = explorer.tally(db, conn, q, live=(mode == 'no_buckets'))
        status = 200
    except ApiError as error:
        result, status = None, error.status
    finally:
        explorer._heads = original
    ms = (time.perf_counter() - started) * 1000
    return status, result, ms, dict(durations)


def comparable(result):
    # The rule of backend/tests/test_explorer_db.py assert_agree
    return result['scope'], {m: v for m, v in result['tallies'].items() if v[0]}, result['top']


def direct_case(db, label, line, filter_label, query, runs, warmups):
    key = key_after(line)
    q = explorer.parse(QueryParams((query + '&' if query else '') + 'fen=' + quote(key)))
    row = {'position': label, 'line': line, 'key': key, 'filter': filter_label, 'query': query, 'runs': runs}
    results = {}
    for mode in ('buckets', 'live_position', 'no_buckets'):
        for _ in range(warmups):
            direct_once(db, q, mode)
        timed = [direct_once(db, q, mode) for _ in range(runs)]
        status, results[mode] = timed[-1][0], timed[-1][1]
        row[mode] = {'status': status, 'statuses': tally_counts([t[0] for t in timed]),
                     'games': results[mode]['tallies'].get(None, [0])[0] if results[mode] else None,
                     'tally_ms': stats([t[2] for t in timed]),
                     'pg_ms': stats([t[3]['pg'] for t in timed]), 'mongo_ms': stats([t[3]['mongo'] for t in timed])}
    row['agree'] = {mode: (comparable(results[mode]) == comparable(results['buckets'])) if results[mode] else None
                    for mode in ('live_position', 'no_buckets')}
    print('direct', label, '|', filter_label, {m: (row[m]['statuses'], row[m]['tally_ms']['median'])
                                                for m in ('buckets', 'live_position', 'no_buckets')},
          row['agree'], flush=True)
    return row


# Checks section: a count that shares no code with the explorer

CLASS_SQL = ("CASE WHEN tc.base_seconds IS NULL THEN NULL"
             " WHEN tc.base_seconds + 40 * tc.increment_seconds < 180 THEN 'bullet'"
             " WHEN tc.base_seconds + 40 * tc.increment_seconds < 480 THEN 'blitz'"
             " WHEN tc.base_seconds + 40 * tc.increment_seconds < 1500 THEN 'rapid' ELSE 'classical' END")


def reference_where(query):
    params = dict(p.split('=') for p in query.split('&')) if query else {}
    conds, values = ["g.import_state = 'ready'"], {}
    if 'timeClass' in params:
        conds.append(f'{CLASS_SQL} = %(tc)s')
        values['tc'] = params['timeClass']
    if 'ratingMin' in params or 'ratingMax' in params:
        conds.append('w.rating + b.rating BETWEEN %(lo)s AND %(hi)s')
        values.update(lo=2 * int(params.get('ratingMin', 0)), hi=2 * int(params.get('ratingMax', 4000)))
    if 'analysed' in params:
        conds.append('g.analysis_available = %(an)s')
        values['an'] = params['analysed'] == 'true'
    return ' AND '.join(conds), values


REF_FROM = ('games g LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id'
            " LEFT JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'"
            " LEFT JOIN game_player b ON b.game_id = g.game_id AND b.color = 'black'")
REF_COUNTS = ("count(*) AS games, count(*) FILTER (WHERE g.result = '1-0') AS white,"
              " count(*) FILTER (WHERE g.result = '1/2-1/2') AS draws,"
              " count(*) FILTER (WHERE g.result = '0-1') AS black")


def reference_games(mongo, conn, key):
    # Every game that plays a move from the position (MongoDB, any ply, no time limit) or holds it among
    # its first 21 positions or as its final position (PostgreSQL game_positions)
    played = {}
    pipeline = [{'$match': {'moves.position_before': key}},
                {'$project': {'u': {'$map': {'input': {'$filter': {
                    'input': '$moves', 'as': 'm', 'cond': {'$eq': ['$$m.position_before', key]}}},
                    'as': 'm', 'in': '$$m.uci'}}}}]
    for doc in mongo.game_moves.aggregate(pipeline, maxTimeMS=1_800_000, batchSize=20000):
        played[doc['_id']] = set(doc['u'])
    stored = {r['game_id'] for r in conn.execute(
        'SELECT game_id FROM game_positions WHERE hashes @> ARRAY[%s]::int8[]', (position_hash(key),))}
    return played, sorted(set(played) | stored)


def check_position(client, mongo, conn, label, line, filters):
    key = key_after(line)
    started = time.perf_counter()
    played, ids = reference_games(mongo, conn, key)
    pair_games = [g for g, ucis in played.items() for _ in ucis]
    pair_ucis = [u for ucis in played.values() for u in ucis]
    print(f'check {label}: reference of {len(ids)} games collected in {time.perf_counter() - started:.1f} s',
          flush=True)
    rows = []
    for filter_label, query in filters:
        where, values = reference_where(query)
        scope = conn.execute(f'SELECT count(*) AS n FROM {REF_FROM} WHERE {where}', values).fetchone()['n']
        ref = conn.execute(f'SELECT {REF_COUNTS} FROM unnest(%(ids)s::text[]) AS r(game_id)'
                           f' JOIN {REF_FROM} ON g.game_id = r.game_id WHERE {where}',
                           dict(values, ids=ids)).fetchone()
        ref_moves = {r['uci']: r['games'] for r in conn.execute(
            f'SELECT r.uci, count(*) AS games FROM unnest(%(pg)s::text[], %(pu)s::text[]) AS r(game_id, uci)'
            f' JOIN {REF_FROM} ON g.game_id = r.game_id WHERE {where} GROUP BY r.uci',
            dict(values, pg=pair_games, pu=pair_ucis))}
        status, body, _, _ = client.get('/api/explorer?fen=' + quote(key) + ('&' + query if query else ''))
        api = json.loads(body) if status == 200 else None
        row = {'position': label, 'filter': filter_label, 'status': status, 'reference': dict(ref),
               'reference_scope_games': scope, 'reference_moves': len(ref_moves)}
        if api:
            row['api'] = dict(api['position'], scope_games=api['scopeGames'], moves=len(api['moves']))
            row['agree'] = {'position': api['position'] == dict(ref), 'scope': api['scopeGames'] == scope,
                            'moves': {m['uci']: m['games'] for m in api['moves']} == ref_moves}
        print('  ', filter_label, row.get('agree'), row['reference'], flush=True)
        rows.append(row)
    return rows


# Environment

def shell(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def environment(mongo, conn, base_url):
    if platform.system() == 'Darwin':
        cpu, cores = shell('sysctl', '-n', 'machdep.cpu.brand_string'), shell('sysctl', '-n', 'hw.ncpu')
        ram = int(shell('sysctl', '-n', 'hw.memsize') or 0)
    else:
        cpu, cores = platform.processor() or None, os.cpu_count()
        ram = (os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')) if hasattr(os, 'sysconf') else 0
    counts = conn.execute(
        "SELECT (SELECT count(*) FROM games) AS games, (SELECT count(*) FROM games WHERE import_state = 'ready')"
        ' AS ready_games, (SELECT count(*) FROM game_positions) AS game_positions,'
        ' (SELECT count(*) FROM game_rating_sums) AS game_rating_sums,'
        ' (SELECT count(*) FROM explorer_pending) AS explorer_pending').fetchone()
    sizes = mongo.command('collStats', 'game_moves')
    buckets = mongo.command('collStats', 'explorer_buckets')
    return {
        'machine': {'cpu': cpu, 'logical_cores': int(cores) if cores else None,
                    'ram_gb': round(ram / 2 ** 30, 1) if ram else None,
                    'os': f'{platform.system()} {platform.release()} {platform.machine()}'
                          + (f" (macOS {platform.mac_ver()[0]})" if platform.system() == 'Darwin' else '')},
        'software': {'postgresql': conn.execute('SHOW server_version').fetchone()['server_version'],
                     'mongodb': mongo.client.server_info()['version'], 'python': platform.python_version(),
                     'backend': f'{base_url} (uvicorn, one process), client on the same machine'},
        'dataset': {
            'postgres': dict(counts),
            'mongo': {'game_moves': mongo.game_moves.estimated_document_count(),
                      'game_moves_data_bytes': sizes.get('size'),
                      'game_moves_position_ply_lookup_bytes': sizes.get('indexSizes', {}).get('position_ply_lookup'),
                      'explorer_buckets': mongo.explorer_buckets.estimated_document_count(),
                      'explorer_buckets_data_bytes': buckets.get('size'),
                      'explorer_buckets_precomputed_positions':
                          mongo.explorer_buckets.count_documents({'_id.b': 'head', '_id.p': {'$ne': '*'}})}},
        'limits': {'bucket_threshold_games': 1000, 'early_plies': explorer.cells.EARLY_PLIES,
                   'live_limit_ms': explorer.LIVE_MS, 'live_max_games': explorer.LIVE_MAX},
    }


def main():
    parser = argparse.ArgumentParser(description='Explorer speed benchmark (reads only)')
    parser.add_argument('smoke', nargs='?', choices=['smoke'], help='a few cases, 3 runs, nothing saved')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--runs', type=int, default=RUNS)
    parser.add_argument('--warmups', type=int, default=WARMUPS)
    parser.add_argument('--skip-direct', action='store_true')
    parser.add_argument('--skip-checks', action='store_true')
    args = parser.parse_args()
    smoke = args.smoke is not None
    runs = 3 if smoke else args.runs
    lines = dict(BUCKET_POSITIONS + LIVE_POSITIONS)
    filters = dict(FILTERS)

    settings = load_settings()
    mongo = MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=5000)[settings.mongo_db]
    client = Client(args.base_url)
    heads = {d['_id']['p'] for d in mongo.explorer_buckets.find({'_id.b': 'head'}, {'_id': 1})}
    started = time.perf_counter()
    with psycopg.connect(settings.pg_dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute('SET default_transaction_read_only = on')
        results = {
            'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            **environment(mongo, conn, args.base_url),
            'method': f'{args.warmups} warm-up requests then {runs} timed requests per case, one after another on one'
                      ' keep-alive connection. end_to_end_ms is measured in this script from sending the request to'
                      ' reading the whole response body. server_pg_ms, server_mongo_ms and server_app_ms come from'
                      ' the Server-Timing header of each response (time inside PostgreSQL calls, MongoDB calls and'
                      ' the whole request handler). p95 is the nearest-rank value. path is bucket when'
                      ' explorer_buckets holds a head document for the position, otherwise live.',
        }
        positions = BUCKET_POSITIONS + LIVE_POSITIONS
        if smoke:
            positions, filter_list = [positions[1], positions[9], positions[-6], positions[-1]], FILTERS[:2]
        else:
            filter_list = FILTERS
        results['http'] = [http_case(client, heads, label, line, f, query, runs, args.warmups)
                           for label, line in positions for f, query in filter_list]
        if not smoke:
            OUT.write_text(json.dumps(results, indent=1, default=str))

        if not args.skip_direct:
            db = Databases(settings)
            db.open()
            try:
                todo = DIRECT_POSITIONS[5:6] if smoke else DIRECT_POSITIONS
                results['direct'] = {
                    'method': 'explorer.tally called in this process (no HTTP, no game cards), same warm-ups and'
                              ' runs. buckets: as the endpoint serves it. live_position: the position counted live'
                              ' while the all-games scope count still comes from the buckets (explorer._heads'
                              ' replaced in this process only). no_buckets: tally(live=True), as before the buckets'
                              ' are built, so scopeGames is counted in SQL too. Status 503 is query_timeout: over'
                              f' {explorer.LIVE_MAX:,} games or {explorer.LIVE_MS} ms in the MongoDB step.'
                              ' agree compares scope, counts per move and top games with the buckets result.',
                    'cases': [direct_case(db, label, lines[label], f, filters[f], runs, args.warmups)
                              for label in todo for f in (DIRECT_FILTERS[:1] if smoke else DIRECT_FILTERS)]}
            finally:
                db.close()
            if not smoke:
                OUT.write_text(json.dumps(results, indent=1, default=str))

        if not args.skip_checks:
            todo = CHECK_POSITIONS[3:4] if smoke else CHECK_POSITIONS
            check_filters = [(f, filters[f]) for f in (CHECK_FILTERS[:2] if smoke else CHECK_FILTERS)]
            results['checks'] = {
                'method': 'Reference written in this script: games playing a move from the position at any ply'
                          ' (MongoDB game_moves, no time limit) plus games holding it in game_positions, counted'
                          ' in PostgreSQL with the filter written out again here. Compared with the API response:'
                          ' position counts by result, scopeGames, and games per next move.',
                'cases': [row for label in todo
                          for row in check_position(client, mongo, conn, label, lines[label], check_filters)]}
    results['duration_s'] = round(time.perf_counter() - started, 1)
    results['backend_reconnects'] = client.reconnects
    if smoke:
        print('smoke ok')
    else:
        OUT.write_text(json.dumps(results, indent=1, default=str))
        print('saved', OUT)


if __name__ == '__main__':
    main()
