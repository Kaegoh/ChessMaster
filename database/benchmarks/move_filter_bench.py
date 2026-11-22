# Move filter benchmark: turn move, opening line and position, by several query methods
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/move_filter_bench.py turn|line|sanindex|derived
# Reads the local chessmaster databases. The sanindex section builds a temporary MongoDB index and
# drops it afterwards; the derived section builds TEMP tables in PostgreSQL and a scratch MongoDB
# collection (bench_line_prefix) that it drops afterwards. No project data is changed.
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
import psycopg  # noqa: E402
from pymongo import MongoClient  # noqa: E402

from app.moves import parse_line, uci_candidates  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'move-filters.json'
MAX_MS = 180_000
ID_CAP = 20_001
CHUNK = 500
CHUNKS = 20
FAST_RUNS = 4  # first run discarded
SLOW_MS = 5_000  # a first run slower than this is repeated once only

TURNS = [  # (label, move number, colour, SAN)
    ('3... Nf6', 3, 'black', 'Nf6'),
    ('1. e4', 1, 'white', 'e4'),
    ('5. O-O', 5, 'white', 'O-O'),
    ('6. Bb5', 6, 'white', 'Bb5'),
    ('2... Ke7', 2, 'black', 'Ke7'),
    ('20. Rxe8', 20, 'white', 'Rxe8'),
]
LINES = [
    'e4',
    'e4 c5',
    'd4 d5 Nc3',
    'f3 e5 g4 Qh4',
    'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7',
    'e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4 Nc3',
]
PREFIX_PLIES = (12, 20, 30)


def ply_of(move_number: int, color: str) -> int:
    return 2 * (move_number - 1) + (1 if color == 'white' else 2)


def timed(fn):
    started = time.perf_counter()
    result = fn()
    return (time.perf_counter() - started) * 1000, result


def measure(fn):
    # Median of warm runs; slow operations are run twice and the second run kept
    first, result = timed(fn)
    if first > SLOW_MS:
        second, result = timed(fn)
        return {'ms': round(second, 1), 'cold_ms': round(first, 1), 'runs': 1}, result
    warm = [timed(fn) for _ in range(FAST_RUNS - 1)]
    return {'ms': round(statistics.median(t for t, _ in warm), 1), 'cold_ms': round(first, 1),
            'runs': FAST_RUNS - 1}, warm[-1][1]


def mongo_profile(coll, flt, hint=None):
    out = {}
    m, ids = measure(lambda: [d['_id'] for d in coll.find(flt, {'_id': 1}, hint=hint, max_time_ms=MAX_MS).limit(9)])
    out['first9'] = m
    m, ids = measure(lambda: [d['_id'] for d in coll.find(flt, {'_id': 1}, hint=hint, max_time_ms=MAX_MS,
                                                         batch_size=5000).limit(ID_CAP)])
    out['ids_capped'] = dict(m, returned=len(ids))
    kwargs = {'maxTimeMS': MAX_MS}
    if hint:
        kwargs['hint'] = hint
    m, n = measure(lambda: coll.count_documents(flt, **kwargs))
    out['count'] = dict(m, n=n)
    cmd = {'count': coll.name, 'query': flt}
    if hint:
        cmd['hint'] = hint
    stats = coll.database.command('explain', cmd, verbosity='executionStats')['executionStats']
    out['count_explain'] = {k: stats.get(k) for k in ('totalKeysExamined', 'totalDocsExamined', 'executionTimeMillis')}
    winning = coll.database.command('explain', cmd, verbosity='queryPlanner')['queryPlanner']['winningPlan']
    out['count_plan'] = plan_summary(winning)
    return out


def plan_summary(plan):
    stages = []
    while plan:
        name = plan.get('stage')
        if plan.get('indexName'):
            name += f"({plan['indexName']})"
        stages.append(name)
        plan = plan.get('inputStage') or (plan.get('inputStages') or [None])[0]
    return ' > '.join(stages)


def chunk_profile(coll, flt, newest_ids, hint=None):
    # PostgreSQL first: check candidate ids in chunks, as the page driver would
    times, found = [], 0
    for i in range(CHUNKS):
        chunk = newest_ids[i * CHUNK:(i + 1) * CHUNK]
        t, docs = timed(lambda: list(coll.find(dict(flt, _id={'$in': chunk}), {'_id': 1}, hint=hint)))
        times.append(t)
        found += len(docs)
    return {'ms_per_chunk_median': round(statistics.median(times[1:]), 1), 'chunks': CHUNKS,
            'chunk_size': CHUNK, 'matches_in_10000_newest': found}


def newest_ids(pg_dsn):
    with psycopg.connect(pg_dsn) as conn:
        rows = conn.execute(
            "SELECT game_id FROM games WHERE import_state = 'ready' AND played_at IS NOT NULL"
            ' ORDER BY played_at DESC, game_id DESC LIMIT %s', (CHUNK * CHUNKS,)).fetchall()
    return [r[0] for r in rows]


def turn_filters(n, color, san):
    cands = uci_candidates(san, color)
    return {
        'san_elemmatch': {'moves': {'$elemMatch': {'move_number': n, 'color': color, 'san': san}}},
        'uci_candidates': {'moves': {'$elemMatch': {'move_number': n, 'color': color,
                                                    'uci': {'$in': cands}, 'san': san}}},
        'positional_path': {f'moves.{ply_of(n, color) - 1}.san': san},
    }, cands


def line_filters(text):
    line = parse_line(text)
    positional_san = {f'moves.{i}.san': s for i, s in enumerate(line.sans)}
    positional_uci = {f'moves.{i}.uci': u for i, u in enumerate(line.ucis)}
    position = dict(positional_uci)
    position['moves'] = {'$elemMatch': {'position_before': line.last_position, 'ply': line.plies,
                                        'uci': line.ucis[-1]}}
    return {'positional_san': positional_san, 'position_key': position}, line


def run_turn(db, ids):
    out = []
    for label, n, color, san in TURNS:
        filters, cands = turn_filters(n, color, san)
        row = {'case': label, 'candidates': len(cands), 'methods': {}}
        for name, flt in filters.items():
            prof = mongo_profile(db.game_moves, flt)
            prof['chunks'] = chunk_profile(db.game_moves, flt, ids)
            prof['chunks_id_hint'] = chunk_profile(db.game_moves, flt, ids, hint='_id_')
            row['methods'][name] = prof
            print(label, name, prof['first9']['ms'], prof['count']['ms'], prof['count'].get('n'), prof['count_plan'],
                  flush=True)
        counts = {m['count']['n'] for m in row['methods'].values()}
        row['methods_agree'] = len(counts) == 1
        out.append(row)
    return out


def run_line(db, ids):
    out = []
    for text in LINES:
        filters, line = line_filters(text)
        row = {'case': text, 'plies': line.plies, 'methods': {}}
        for name, flt in filters.items():
            prof = mongo_profile(db.game_moves, flt)
            prof['chunks'] = chunk_profile(db.game_moves, flt, ids)
            prof['chunks_id_hint'] = chunk_profile(db.game_moves, flt, ids, hint='_id_')
            row['methods'][name] = prof
            print(text, name, prof['first9']['ms'], prof['count']['ms'], prof['count'].get('n'), prof['count_plan'],
                  flush=True)
        counts = {m['count']['n'] for m in row['methods'].values()}
        row['methods_agree'] = len(counts) == 1
        out.append(row)
    return out


def run_sanindex(db, ids):
    name = 'bench_turn_san'
    coll = db.game_moves
    if name in coll.index_information():
        coll.drop_index(name)
    t, _ = timed(lambda: coll.create_index([('moves.move_number', 1), ('moves.color', 1), ('moves.san', 1)], name=name))
    size = db.command('collStats', 'game_moves')['indexSizes'][name]
    out = {'build_ms': round(t, 1), 'index_bytes': size, 'cases': []}
    print('built', name, t, size, flush=True)
    try:
        for label, n, color, san in TURNS:
            flt = {'moves': {'$elemMatch': {'move_number': n, 'color': color, 'san': san}}}
            prof = mongo_profile(coll, flt, hint=name)
            prof['chunks_id_hint'] = chunk_profile(coll, flt, ids, hint='_id_')
            out['cases'].append({'case': label, 'san_index': prof})
            print(label, prof['first9']['ms'], prof['count']['ms'], prof['count']['n'], prof['count_plan'], flush=True)
    finally:
        coll.drop_index(name)
    return out


def run_derived(db, pg_dsn):
    # First K plies copied out of game_moves: PostgreSQL TEMP table and a scratch MongoDB collection
    k_max = max(PREFIX_PLIES)
    t, docs = timed(lambda: list(db.game_moves.aggregate([
        {'$project': {'u': {'$slice': ['$moves.uci', k_max]}, 's': {'$slice': ['$moves.san', k_max]}}}
    ], allowDiskUse=True)))
    out = {'extract_ms': round(t, 1), 'games': len(docs), 'pg': {}, 'mongo': {}}
    print('extracted', len(docs), t, flush=True)
    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        for k in PREFIX_PLIES:
            table = f'tmp_line_{k}'
            conn.execute(f'CREATE TEMP TABLE {table} (game_id text PRIMARY KEY, line text COLLATE "C" NOT NULL,'
                         ' sans text[] NOT NULL)')
            t0 = time.perf_counter()
            with conn.cursor().copy(f'COPY {table} (game_id, line, sans) FROM STDIN') as cp:
                for d in docs:
                    # Trailing space so a prefix never matches inside a longer move
                    cp.write_row((d['_id'], ''.join(u + ' ' for u in d['u'][:k]), d['s'][:k]))
            load = time.perf_counter() - t0
            t, _ = timed(lambda: conn.execute(f'CREATE INDEX ON {table} (line)'))
            conn.execute(f'VACUUM ANALYZE {table}')
            sizes = conn.execute(
                f"SELECT pg_relation_size('{table}') AS heap, pg_indexes_size('{table}') AS idx").fetchone()
            out['pg'][k] = {'load_s': round(load, 2), 'index_build_ms': round(t, 1),
                            'heap_bytes': sizes[0], 'indexes_bytes': sizes[1], 'cases': {}}
            print('pg', k, out['pg'][k], flush=True)
        for text in LINES:
            line = parse_line(text)
            prefix = ''.join(u + ' ' for u in line.ucis)
            for k in PREFIX_PLIES:
                if line.plies > k:
                    continue
                table = f'tmp_line_{k}'
                upper = prefix[:-1] + chr(ord(prefix[-1]) + 1)
                sql = f'SELECT count(*) FROM {table} WHERE line >= %s AND line < %s'
                m, n = measure(lambda: conn.execute(sql, (prefix, upper)).fetchone()[0])
                sql9 = (f'SELECT l.game_id FROM {table} l JOIN games g USING (game_id) WHERE l.line >= %s AND l.line < %s'
                        " AND g.import_state = 'ready' ORDER BY g.played_at DESC, g.game_id DESC LIMIT 9")
                m9, _ = measure(lambda: conn.execute(sql9, (prefix, upper)).fetchall())
                plan = conn.execute('EXPLAIN (COSTS OFF) ' + sql, (prefix, upper)).fetchall()
                out['pg'][k]['cases'][text] = {'count': dict(m, n=n), 'newest9_joined': m9,
                                               'count_plan': ' / '.join(r[0].strip() for r in plan)}
                print('pg', k, text, m, n, m9, flush=True)
        for label, n, color, san in TURNS:
            ply = ply_of(n, color)
            for k in PREFIX_PLIES:
                if ply > k:
                    continue
                sql = f'SELECT count(*) FROM tmp_line_{k} WHERE sans[%s] = %s'
                m, cnt = measure(lambda: conn.execute(sql, (ply, san)).fetchone()[0])
                out['pg'][k]['cases'][label] = {'count_seqscan': dict(m, n=cnt)}
                print('pg turn', k, label, m, cnt, flush=True)
    coll = db['bench_line_prefix']
    coll.drop()
    k = 20
    t, _ = timed(lambda: coll.insert_many(
        ({'_id': d['_id'], 'line': ''.join(u + ' ' for u in d['u'][:k])} for d in docs), ordered=False))
    t2, _ = timed(lambda: coll.create_index('line'))
    stats = db.command('collStats', 'bench_line_prefix')
    out['mongo'] = {'plies': k, 'load_ms': round(t, 1), 'index_build_ms': round(t2, 1),
                    'storage_bytes': stats['storageSize'], 'index_bytes': stats['indexSizes'].get('line_1'),
                    'cases': {}}
    try:
        for text in LINES:
            line = parse_line(text)
            if line.plies > k:
                continue
            prefix = ''.join(u + ' ' for u in line.ucis)
            upper = prefix[:-1] + chr(ord(prefix[-1]) + 1)
            flt = {'line': {'$gte': prefix, '$lt': upper}}
            m, n = measure(lambda: coll.count_documents(flt, hint='line_1'))
            stats = db.command('explain', {'count': coll.name, 'query': flt, 'hint': 'line_1'},
                               verbosity='executionStats')['executionStats']
            out['mongo']['cases'][text] = {'count': dict(m, n=n), 'docs_examined': stats.get('totalDocsExamined'),
                                           'keys_examined': stats.get('totalKeysExamined')}
            print('mongo prefix', text, m, n, flush=True)
    finally:
        coll.drop()
    return out


COMBOS = [  # (label, move filter kind, value, extra PostgreSQL filters, sort)
    ('line e4 c5 + blitz + rating 2000+, newest', 'line', 'e4 c5', 'timeClass=blitz&ratingMin=2000', 'newest'),
    ('line e4 c5 + blitz + rating 2000+, top rated', 'line', 'e4 c5', 'timeClass=blitz&ratingMin=2000', 'rating'),
    ('line d4 d5 Nc3 + bullet, top rated', 'line', 'd4 d5 Nc3', 'timeClass=bullet', 'rating'),
    ('line e4, no other filter, newest', 'line', 'e4', '', 'newest'),
    ('line Ruy 10 plies + date 2025-01-10, newest', 'line', 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7',
     'dateFrom=2025-01-10&dateTo=2025-01-10', 'newest'),
    ('turn 3... Nf6 + classical, newest', 'turn', ('3... Nf6', 3, 'black', 'Nf6'), 'timeClass=classical', 'newest'),
    ('turn 1. e4 + rating 2500+, top rated', 'turn', ('1. e4', 1, 'white', 'e4'), 'ratingMin=2500', 'rating'),
    ('turn 5. O-O + result 1-0 + date 2025-01-20, newest', 'turn', ('5. O-O', 5, 'white', 'O-O'),
     'result=1-0&dateFrom=2025-01-20&dateTo=2025-01-20', 'newest'),
    ('turn 2... Ke7, newest', 'turn', ('2... Ke7', 2, 'black', 'Ke7'), '', 'newest'),
]
PAGE = 8
PG_FIRST_CHUNK = 500
PG_FIRST_MAX_CHUNKS = 40


def run_combo(db, pg_dsn):
    from psycopg.rows import dict_row
    from starlette.datastructures import QueryParams
    from app import search

    k = max(PREFIX_PLIES)
    started = time.perf_counter()
    docs = list(db.game_moves.aggregate([
        {'$project': {'u': {'$slice': ['$moves.uci', k]}, 's': {'$slice': ['$moves.san', k]}}}
    ], allowDiskUse=True))
    out = {'extract_ms': round((time.perf_counter() - started) * 1000, 1), 'storage': {}, 'turn_gin': {}, 'cases': []}
    print('extracted', len(docs), flush=True)
    with psycopg.connect(pg_dsn, autocommit=True, row_factory=dict_row) as conn:
        for plies in PREFIX_PLIES:
            t = f'tmp_moves_{plies}'
            conn.execute(f'CREATE TEMP TABLE {t} (game_id text PRIMARY KEY, line text COLLATE "C" NOT NULL,'
                         ' tokens text[] NOT NULL)')
            with conn.cursor().copy(f'COPY {t} (game_id, line, tokens) FROM STDIN') as cp:
                for d in docs:
                    cp.write_row((d['_id'], ''.join(u + ' ' for u in d['u'][:plies]),
                                  [f'{i}:{s}' for i, s in enumerate(d['s'][:plies], start=1)]))
            t1, _ = timed(lambda: conn.execute(f'CREATE INDEX {t}_line ON {t} (line)'))
            t2, _ = timed(lambda: conn.execute(f'CREATE INDEX {t}_tokens ON {t} USING gin (tokens)'))
            conn.execute(f'VACUUM ANALYZE {t}')
            row = conn.execute(
                f"SELECT pg_relation_size('{t}') AS heap, pg_relation_size('{t}_pkey') AS pk,"
                f" pg_relation_size('{t}_line') AS line_idx, pg_relation_size('{t}_tokens') AS gin_idx,"
                f' avg(pg_column_size(line))::int AS avg_line, avg(pg_column_size(tokens))::int AS avg_tokens FROM {t}'
            ).fetchone()
            row.update(line_index_build_ms=round(t1, 1), gin_build_ms=round(t2, 1))
            out['storage'][plies] = row
            print('storage', plies, row, flush=True)
            # Tokens only: one column and one GIN index serve both line and turn filters
            tt = f'tmp_tokens_{plies}'
            conn.execute(f'CREATE TEMP TABLE {tt} (game_id text PRIMARY KEY, tokens text[] NOT NULL)')
            with conn.cursor().copy(f'COPY {tt} (game_id, tokens) FROM STDIN') as cp:
                for d in docs:
                    cp.write_row((d['_id'], [f'{i}:{s}' for i, s in enumerate(d['s'][:plies], start=1)]))
            t3, _ = timed(lambda: conn.execute(f'CREATE INDEX {tt}_tokens ON {tt} USING gin (tokens)'))
            conn.execute(f'VACUUM ANALYZE {tt}')
            trow = conn.execute(
                f"SELECT pg_relation_size('{tt}') AS heap, pg_relation_size('{tt}_pkey') AS pk,"
                f" pg_relation_size('{tt}_tokens') AS gin_idx FROM {tt} LIMIT 1").fetchone()
            trow['gin_build_ms'] = round(t3, 1)
            out['storage'][f'tokens_only_{plies}'] = trow
            print('tokens only', plies, trow, flush=True)
            for text in LINES:
                line = parse_line(text)
                if line.plies > plies:
                    continue
                toks = [f'{i}:{s}' for i, s in enumerate(line.sans, start=1)]
                m, cnt = measure(lambda: conn.execute(
                    f'SELECT count(*) AS n FROM {tt} WHERE tokens @> %s', (toks,)).fetchone()['n'])
                out.setdefault('line_gin', {}).setdefault(text, {})[plies] = dict(m, n=cnt)
                print('line gin', plies, text, m, cnt, flush=True)
            for label, n, color, san in TURNS:
                ply = ply_of(n, color)
                if ply > plies:
                    continue
                tok = [f'{ply}:{san}']
                m, cnt = measure(lambda: conn.execute(
                    f'SELECT count(*) AS n FROM {t} WHERE tokens @> %s', (tok,)).fetchone()['n'])
                out['turn_gin'].setdefault(label, {})[plies] = dict(m, n=cnt)
                print('gin', plies, label, m, cnt, flush=True)
        ids_newest = None
        for label, kind, value, extra, sort in COMBOS:
            req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
            base = search.build_where(conn, req.filters)
            if kind == 'line':
                line = parse_line(value)
                flt = line_filters(value)[0]['position_key']
                prefix = ''.join(u + ' ' for u in line.ucis)
                frag = ('EXISTS (SELECT 1 FROM tmp_moves_20 m WHERE m.game_id = g.game_id'
                        ' AND m.line >= %(mv_lo)s AND m.line < %(mv_hi)s)')
                fparams = {'mv_lo': prefix, 'mv_hi': prefix[:-1] + chr(ord(prefix[-1]) + 1)}
            else:
                _, n, color, san = value
                flt = turn_filters(n, color, san)[0]['uci_candidates']
                frag = 'EXISTS (SELECT 1 FROM tmp_moves_20 m WHERE m.game_id = g.game_id AND m.tokens @> %(mv_tok)s)'
                fparams = {'mv_tok': [f'{ply_of(n, color)}:{san}']}
            row = {'case': label, 'methods': {}}

            # A: one PostgreSQL query using the derived moves table
            w = search.Where(list(base.parts), dict(base.params))
            w.add(frag, **fparams)
            m, res = measure(lambda: search.page_ids(conn, w, req))
            mc, total = measure(lambda: search.count_games(conn, w, capped=False))
            row['methods']['pg_derived'] = {'page': m, 'count': dict(mc, n=total), 'ids': res[0]}

            # A2: same, tokens-only table (line as positional tokens)
            if kind == 'line':
                toks = [f'{i}:{s}' for i, s in enumerate(parse_line(value).sans, start=1)]
            else:
                toks = fparams['mv_tok']
            w = search.Where(list(base.parts), dict(base.params))
            w.add('EXISTS (SELECT 1 FROM tmp_tokens_20 m WHERE m.game_id = g.game_id AND m.tokens @> %(mv_toks)s)',
                  mv_toks=toks)
            m, res2 = measure(lambda: search.page_ids(conn, w, req))
            mc, total2 = measure(lambda: search.count_games(conn, w, capped=False))
            row['methods']['pg_tokens'] = {'page': m, 'count': dict(mc, n=total2), 'ids': res2[0]}

            # B: MongoDB first, all matching ids handed to PostgreSQL
            def mongo_first():
                ids = [d['_id'] for d in db.game_moves.find(flt, {'_id': 1}, batch_size=10000)]
                w2 = search.Where(list(base.parts), dict(base.params))
                w2.add('g.game_id = ANY(%(mv_ids)s)', mv_ids=ids)
                page = search.page_ids(conn, w2, req)
                n = search.count_games(conn, w2, capped=False)
                return len(ids), page, n
            m, (handed, page, n) = measure(mongo_first)
            row['methods']['mongo_first'] = {'page_and_count': m, 'ids_handed': handed, 'n': n, 'ids': page[0]}

            # C: PostgreSQL first, candidate ids in sort order checked against MongoDB in chunks
            def pg_first():
                found, chunks, cursor_req = [], 0, search.PageRequest(req.filters, req.sort, PG_FIRST_CHUNK, None)
                while len(found) < PAGE and chunks < PG_FIRST_MAX_CHUNKS:
                    ids, nxt = search.page_ids(conn, base, cursor_req)
                    chunks += 1
                    if not ids:
                        break
                    hits = {d['_id'] for d in db.game_moves.find(dict(flt, _id={'$in': ids}), {'_id': 1}, hint='_id_')}
                    found += [i for i in ids if i in hits]
                    if nxt is None:
                        break
                    cursor_req.cursor = search.decode_cursor(nxt, req.sort)
                return found[:PAGE], chunks
            m, (page, chunks) = measure(pg_first)
            row['methods']['pg_first'] = {'page': m, 'chunks': chunks, 'filled': len(page) == PAGE or None,
                                          'ids': page}
            pages = {tuple(v['ids']) for v in row['methods'].values() if v['ids'] and len(v['ids']) == len(res[0])}
            row['pages_agree'] = len(pages) == 1
            row['counts_agree'] = total == n == total2
            print(label, {k2: (v.get('page') or v.get('page_and_count'))['ms'] for k2, v in row['methods'].items()},
                  'total', total, 'pg_first chunks', chunks, 'agree', row['pages_agree'], row['counts_agree'],
                  flush=True)
            out['cases'].append(row)
    return out


def run_encoding(db, pg_dsn):
    # Integer tokens: ply * 8192 + id of the SAN in a dictionary table, versus text tokens
    from psycopg.rows import dict_row
    plies = 20
    docs = list(db.game_moves.aggregate([{'$project': {'s': {'$slice': ['$moves.san', plies]}}}], allowDiskUse=True))
    vocab = {}
    for d in docs:
        for san in d['s']:
            vocab.setdefault(san, len(vocab) + 1)
    out = {'plies': plies, 'distinct_san': len(vocab), 'max_san_id': len(vocab)}
    assert len(vocab) < 8192
    with psycopg.connect(pg_dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute('CREATE TEMP TABLE tmp_san (san_id smallint PRIMARY KEY, san text NOT NULL UNIQUE)')
        with conn.cursor().copy('COPY tmp_san (san_id, san) FROM STDIN') as cp:
            for san, i in vocab.items():
                cp.write_row((i, san))
        conn.execute('CREATE TEMP TABLE tmp_itok (game_id text PRIMARY KEY, tokens int4[] NOT NULL)')
        conn.execute('CREATE TEMP TABLE tmp_ttok (game_id text PRIMARY KEY, tokens text[] NOT NULL)')
        with conn.cursor().copy('COPY tmp_itok (game_id, tokens) FROM STDIN') as cp:
            for d in docs:
                cp.write_row((d['_id'], [i * 8192 + vocab[s] for i, s in enumerate(d['s'], start=1)]))
        with conn.cursor().copy('COPY tmp_ttok (game_id, tokens) FROM STDIN') as cp:
            for d in docs:
                cp.write_row((d['_id'], [f'{i}:{s}' for i, s in enumerate(d['s'], start=1)]))
        for t in ('tmp_itok', 'tmp_ttok'):
            ms, _ = timed(lambda: conn.execute(f'CREATE INDEX {t}_gin ON {t} USING gin (tokens)'))
            conn.execute(f'VACUUM ANALYZE {t}')
            row = conn.execute(f"SELECT pg_relation_size('{t}') AS heap, pg_relation_size('{t}_pkey') AS pk,"
                               f" pg_relation_size('{t}_gin') AS gin_idx, avg(pg_column_size(tokens))::int AS avg_tokens"
                               f' FROM {t}').fetchone()
            row['gin_build_ms'] = round(ms, 1)
            out[t] = row
            print(t, row, flush=True)
        out['dictionary_bytes'] = conn.execute("SELECT pg_total_relation_size('tmp_san') AS b").fetchone()['b']
        sizes = conn.execute("SELECT pg_relation_size('games') AS games_heap, pg_total_relation_size('games') AS games_total,"
                             " (SELECT avg(pg_column_size(g.*))::int FROM games g) AS games_avg_row").fetchone()
        out['games_table'] = sizes
        cases = {}
        for text in LINES:
            line = parse_line(text)
            if line.plies > plies:
                continue
            itoks = [i * 8192 + vocab[s] for i, s in enumerate(line.sans, start=1)]
            ttoks = [f'{i}:{s}' for i, s in enumerate(line.sans, start=1)]
            mi, ni = measure(lambda: conn.execute('SELECT count(*) AS n FROM tmp_itok WHERE tokens @> %s::int4[]',
                                                  (itoks,)).fetchone()['n'])
            mt, nt = measure(lambda: conn.execute('SELECT count(*) AS n FROM tmp_ttok WHERE tokens @> %s',
                                                  (ttoks,)).fetchone()['n'])
            cases[text] = {'int': dict(mi, n=ni), 'text': dict(mt, n=nt)}
            print(text, mi, ni, mt, nt, flush=True)
        for label, n, color, san in TURNS:
            ply = ply_of(n, color)
            if ply > plies:
                continue
            mi, ni = measure(lambda: conn.execute('SELECT count(*) AS n FROM tmp_itok WHERE tokens @> %s::int4[]',
                                                  ([ply * 8192 + vocab[san]],)).fetchone()['n'])
            mt, nt = measure(lambda: conn.execute('SELECT count(*) AS n FROM tmp_ttok WHERE tokens @> %s',
                                                  ([f'{ply}:{san}'],)).fetchone()['n'])
            cases[label] = {'int': dict(mi, n=ni), 'text': dict(mt, n=nt)}
            print(label, mi, ni, mt, nt, flush=True)
        out['cases'] = cases
    return out


HANDOFF = 20_000  # design A: largest MongoDB id set handed to PostgreSQL
BUDGET_S = 5.0  # both designs: one request may spend at most this long
DECIDE_MS = 1000  # design A: time allowed to collect the MongoDB id set before treating the filter as broad
COUNT_CHUNK = 2000
TOKEN_BASE = 65536


def run_designs(db, pg_dsn):
    # End to end: A = fixed MongoDB queries + adaptive driver, no storage; B = integer move tokens
    from psycopg.rows import dict_row
    from starlette.datastructures import QueryParams
    from app import search

    plies = 20
    docs = list(db.game_moves.aggregate([{'$project': {'s': {'$slice': ['$moves.san', plies]}}}], allowDiskUse=True))
    vocab = {}
    for d in docs:
        for san in d['s']:
            vocab.setdefault(san, len(vocab) + 1)
    out = {'handoff': HANDOFF, 'budget_s': BUDGET_S, 'decide_ms': DECIDE_MS, 'count_cap': search.COUNT_CAP, 'page': PAGE, 'cases': []}
    with psycopg.connect(pg_dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute('CREATE TEMP TABLE tmp_itok (game_id text PRIMARY KEY, tokens int4[] NOT NULL)')
        with conn.cursor().copy('COPY tmp_itok (game_id, tokens) FROM STDIN') as cp:
            for d in docs:
                cp.write_row((d['_id'], [i * TOKEN_BASE + vocab[s] for i, s in enumerate(d['s'], start=1)]))
        conn.execute('CREATE INDEX tmp_itok_gin ON tmp_itok USING gin (tokens)')
        conn.execute('VACUUM ANALYZE tmp_itok')
        del docs

        def sort_key_cursor(req, game_id):
            # Keyset cursor positioned at a given game, for continuing a PostgreSQL-first scan
            if req.sort == 'newest':
                key = conn.execute('SELECT played_at FROM games WHERE game_id = %s', (game_id,)).fetchone()['played_at']
            else:
                key = conn.execute('SELECT max(rating) AS r FROM game_player WHERE game_id = %s',
                                   (game_id,)).fetchone()['r']
            return {'phase': 1, 'key': key, 'id': game_id}

        for label, kind, value, extra, sort in COMBOS:
            req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
            base = search.build_where(conn, req.filters)
            if kind == 'line':
                flt = line_filters(value)[0]['position_key']
                toks = [i * TOKEN_BASE + vocab[s] for i, s in enumerate(parse_line(value).sans, start=1)]
            else:
                _, n, color, san = value
                flt = turn_filters(n, color, san)[0]['uci_candidates']
                toks = [ply_of(n, color) * TOKEN_BASE + vocab[san]]

            # Design A helpers
            def a_ids():
                # None means broad: more than HANDOFF matches, or not collected within DECIDE_MS
                from pymongo.errors import ExecutionTimeout
                try:
                    ids = [d['_id'] for d in db.game_moves.find(flt, {'_id': 1}, batch_size=10000,
                                                                max_time_ms=DECIDE_MS).limit(HANDOFF + 1)]
                except ExecutionTimeout:
                    return None
                return ids if len(ids) <= HANDOFF else None

            def a_where(ids):
                w = search.Where(list(base.parts), dict(base.params))
                w.add('g.game_id = ANY(%(mv_ids)s)', mv_ids=ids)
                return w

            def a_scan(page_size, cursor, cap, started):
                # PostgreSQL first: candidates in sort order, checked in chunks against MongoDB
                found, chunk_req = [], search.PageRequest(req.filters, req.sort, page_size, cursor)
                status = 'exhausted'
                while True:
                    if time.perf_counter() - started > BUDGET_S:
                        status = 'budget'
                        break
                    ids, nxt = search.page_ids(conn, base, chunk_req)
                    if ids:
                        hits = {d['_id'] for d in db.game_moves.find(dict(flt, _id={'$in': ids}), {'_id': 1},
                                                                     hint='_id_')}
                        found += [i for i in ids if i in hits]
                    if len(found) >= cap:
                        status = 'cap'
                        break
                    if nxt is None:
                        break
                    chunk_req.cursor = search.decode_cursor(nxt, req.sort)
                return found, status

            def a_live_count():
                started = time.perf_counter()
                ids = a_ids()
                if ids is not None:
                    return search.count_games(conn, a_where(ids), capped=True), 'exact'
                found, status = a_scan(COUNT_CHUNK, None, search.COUNT_CAP + 1, started)
                return len(found), status

            def a_page(cursor=None):
                started = time.perf_counter()
                ids = a_ids()
                if ids is not None:
                    r = search.PageRequest(req.filters, req.sort, PAGE, cursor)
                    return search.page_ids(conn, a_where(ids), r)[0], 'handoff'
                found, status = a_scan(500, cursor, PAGE, started)
                return found[:PAGE], status

            def a_exact():
                started = time.perf_counter()
                ids = a_ids()
                if ids is not None:
                    return search.count_games(conn, a_where(ids), capped=False), 'exact'
                found, status = a_scan(COUNT_CHUNK, None, 10 ** 9, started)
                return len(found), status

            # Design B
            wb = search.Where(list(base.parts), dict(base.params))
            wb.add('EXISTS (SELECT 1 FROM tmp_itok m WHERE m.game_id = g.game_id AND m.tokens @> %(mv_toks)s::int4[])',
                   mv_toks=toks)

            row = {'case': label, 'A': {}, 'B': {}}
            m, (n, st) = measure(a_live_count)
            row['A']['live_count'] = dict(m, n=n, status=st)
            m, (page1, st) = measure(a_page)
            row['A']['page1'] = dict(m, status=st, ids=page1)
            cur = sort_key_cursor(req, page1[-1]) if len(page1) == PAGE else None
            if cur:
                m, (page2, st) = measure(lambda: a_page(cur))
                row['A']['page2'] = dict(m, status=st, ids=page2)
            m, (n, st) = measure(a_exact)
            row['A']['exact_total'] = dict(m, n=n, status=st)

            m, n = measure(lambda: search.count_games(conn, wb, capped=True))
            row['B']['live_count'] = dict(m, n=n)
            m, (bpage1, bnext) = measure(lambda: search.page_ids(conn, wb, req))
            row['B']['page1'] = dict(m, ids=bpage1)
            if bnext:
                req2 = search.PageRequest(req.filters, req.sort, PAGE, search.decode_cursor(bnext, req.sort))
                m, (bpage2, _) = measure(lambda: search.page_ids(conn, wb, req2))
                row['B']['page2'] = dict(m, ids=bpage2)
            m, n = measure(lambda: search.count_games(conn, wb, capped=False))
            row['B']['exact_total'] = dict(m, n=n)

            row['page1_agree'] = row['A']['page1']['ids'] == row['B']['page1']['ids']
            row['page2_agree'] = row['A'].get('page2', {}).get('ids') == row['B'].get('page2', {}).get('ids')
            print(label, {d: {k: (v['ms'], v.get('n'), v.get('status')) for k, v in row[d].items()} for d in 'AB'},
                  'agree', row['page1_agree'], row['page2_agree'], flush=True)
            out['cases'].append(row)
    return out


def main():
    section = sys.argv[1]
    db = MongoClient(os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    dsn = os.environ['CHESSMASTER_PG_DSN']
    results = json.loads(OUT.read_text()) if OUT.exists() else {}
    started = datetime.now(timezone.utc).isoformat(timespec='seconds')
    if section == 'turn':
        data = run_turn(db, newest_ids(dsn))
    elif section == 'line':
        data = run_line(db, newest_ids(dsn))
    elif section == 'sanindex':
        data = run_sanindex(db, newest_ids(dsn))
    elif section == 'derived':
        data = run_derived(db, dsn)
    elif section == 'combo':
        data = run_combo(db, dsn)
    elif section == 'encoding':
        data = run_encoding(db, dsn)
    elif section == 'designs':
        data = run_designs(db, dsn)
    else:
        sys.exit('section: turn, line, sanindex, derived, combo, encoding or designs')
    results[section] = {'run_at': started, 'data': data}
    results['method'] = (f'Local month-wide 1M dataset. Times in ms. Fast operations: median of {FAST_RUNS - 1} warm runs '
                         f'after one discarded run; operations slower than {SLOW_MS} ms on the first run: second run '
                         f'only. ids_capped returns up to {ID_CAP} ids. Chunks: {CHUNKS} chunks of {CHUNK} newest '
                         'game ids checked against the filter.')
    OUT.write_text(json.dumps(results, indent=1, default=str))
    print('saved', section)


if __name__ == '__main__':
    main()
