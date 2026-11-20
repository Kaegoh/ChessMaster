# Move token round 2: the proposed token table measured as it would be built, against design A
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/move_tokens_bench.py [smoke|searches|fallback]
# Builds a scratch schema bench in the local chessmaster database (token table, write cost tables)
# and drops it at the end. Reads game_moves only. No project table is changed.
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_filter_bench as mfb  # noqa: E402  (loads backend .env and puts backend on the path)

import psycopg  # noqa: E402
from psycopg import errors as pg_errors  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from pymongo.errors import ExecutionTimeout  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402
import chess  # noqa: E402

from app.moves import SUFFIX_RE, move_token, normalise_san, parse_line  # noqa: E402

TOKEN_MAX_PLIES = 20  # round 2 stored the first 20 plies only


def canonical_sans(initial_fen, ucis, limit=TOKEN_MAX_PLIES):
    # Canonical SAN by replay; None for games that do not start from the standard position
    if initial_fen != chess.STARTING_FEN:
        return None
    board, sans = chess.Board(), []
    for uci in ucis[:limit]:
        move = chess.Move.from_uci(uci)
        sans.append(SUFFIX_RE.sub('', board.san(move)))
        board.push(move)
    return sans

OUT = Path(__file__).resolve().parent / 'results' / 'move-tokens.json'
PAGE = 8
HANDOFF = 20_000  # largest MongoDB id set handed to PostgreSQL
DECIDE_MS = 1000  # time allowed to collect that id set
BUDGET_S = 5.0  # limit per request, both designs
COUNT_CHUNK = 2000
MOVE_WALK_MIN = 50_000  # token matches from which a page walks in sort order instead of collecting
MOVE_WALK_BUDGET = '300ms'
DEEP_PAGE = 25
LOAD_BATCH = 2000
UPLOADS = 2000
REPEATS = 3

RUY_24 = 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Na5 Bc2 c5 d4 Qc7 Nbd2 cxd4'
CASES = mfb.COMBOS + [  # (label, kind, value, extra filters, sort)
    ('player maia1 + line e4, newest', 'line', 'e4', 'player=maia1', 'newest'),
    ('line e4 c5 Nf3 + turn 3... d6 + blitz, top rated', 'line_turn', ('e4 c5 Nf3', (3, 'black', 'd6')),
     'timeClass=blitz', 'rating'),
    ('line h4 a5 h5 a4 h6 a3 hxg7 axb2 (rare or none), newest', 'line', 'h4 a5 h5 a4 h6 a3 hxg7 axb2', '', 'newest'),
]
DEEP_CASES = [
    ('page 25 of line e4, newest', 'line', 'e4', '', 'newest'),
    ('page 25 of line e4 c5 + blitz + 2000+, top rated', 'line', 'e4 c5', 'timeClass=blitz&ratingMin=2000', 'rating'),
]
FALLBACK_CASES = [  # move filters beyond the stored 20 plies
    ('turn 11. O-O, newest', 'turn', (11, 'white', 'O-O'), '', 'newest'),
    ('turn 11. O-O + blitz, top rated', 'turn', (11, 'white', 'O-O'), 'timeClass=blitz', 'rating'),
    ('turn 20. Rxe8, newest', 'turn', (20, 'white', 'Rxe8'), '', 'newest'),
    ('line Ruy Lopez closed, 24 plies (no match), newest', 'line', RUY_24, '', 'newest'),
    # Two 22-ply lines taken from a random sample of 20,000 games (no 22-ply line occurred twice there)
    ('line 22 plies, Owen defence, newest', 'line',
     'e4 b6 d4 Bb7 Bd3 e6 Nf3 Nf6 Bg5 Be7 Bxf6 Bxf6 O-O O-O c3 d5 e5 Be7 Nbd2 Nd7 b4 c5', '', 'newest'),
    ('line 22 plies, Caro-Kann + 2000+, top rated', 'line',
     'e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng5 h6 Nxf7 Kxf7 Nf3 Nf6 Bc4 e6 Nh4 Bh7 O-O Bd6 Re1 Re8', 'ratingMin=2000',
     'rating'),
]

COLLECT_SQL = ('EXISTS (SELECT 1 FROM bench.move_tokens m WHERE m.game_id = g.game_id'
               ' AND m.tokens @> %(mv_toks)s::int4[])')
# Matching ids taken from the GIN index first, then sorted: the planner cannot walk the sort order
GIN_SQL = ('g.game_id = ANY(ARRAY(SELECT m.game_id FROM bench.move_tokens m'
           ' WHERE m.tokens @> %(mv_toks)s::int4[]))')
GIN_MAX = 20_000  # rule 2: at most this many token matches, collect them through the GIN index
# Scalar subquery: cannot use the GIN index, so the planner walks games in sort order
WALK_SQL = '(SELECT m.tokens FROM bench.move_tokens m WHERE m.game_id = g.game_id) @> %(mv_toks)s::int4[]'


def save(results):
    OUT.write_text(json.dumps(results, indent=1, default=str))


def timed(fn):
    started = time.perf_counter()
    try:
        result = fn()
    except pg_errors.QueryCanceled:
        result = 'timeout'
    return (time.perf_counter() - started) * 1000, result


def measure(fn):
    # Median of 3 warm runs after one discarded run; slow operations: second run only
    first, result = timed(fn)
    if first > mfb.SLOW_MS:
        second, result = timed(fn)
        return {'ms': round(second, 1), 'cold_ms': round(first, 1)}, result
    warm = [timed(fn) for _ in range(3)]
    return {'ms': round(statistics.median(t for t, _ in warm), 1), 'cold_ms': round(first, 1)}, warm[-1][1]


def size(conn, rel):
    return conn.execute('SELECT pg_total_relation_size(%s::regclass) AS t, pg_relation_size(%s::regclass) AS h',
                        (rel, rel)).fetchone()


# Section 1: backfill from MongoDB with canonical SAN by replay

def run_backfill(db, conn, limit=None):
    conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    conn.execute('CREATE SCHEMA bench')
    conn.execute(
        'CREATE TABLE bench.move_tokens ('
        ' game_id text COLLATE "C" PRIMARY KEY REFERENCES public.games ON DELETE CASCADE,'
        ' ply_count smallint NOT NULL CHECK (ply_count >= 0),'
        f' tokens int4[] CHECK (cardinality(tokens) <= {TOKEN_MAX_PLIES}))')
    pipeline = [{'$project': {'f': '$initial_fen', 'u': {'$slice': ['$moves.uci', TOKEN_MAX_PLIES]},
                              's': {'$slice': ['$moves.san', TOKEN_MAX_PLIES]}, 'n': {'$size': '$moves'}}}]
    if limit:
        pipeline.insert(0, {'$limit': limit})
    stats = {'games': 0, 'nonstandard_start': 0, 'empty_games': 0, 'source_san_differs': 0,
             'replay_s': 0.0}
    started = time.perf_counter()
    with conn.cursor().copy('COPY bench.move_tokens (game_id, ply_count, tokens) FROM STDIN') as cp:
        for d in db.game_moves.aggregate(pipeline, allowDiskUse=True, batchSize=5000):
            t0 = time.perf_counter()
            sans = canonical_sans(d['f'], d['u'])
            if sans is None:
                stats['nonstandard_start'] += 1
                tokens = None
            else:
                tokens = [move_token(i, s) for i, s in enumerate(sans, start=1)]
                if sans != d['s']:
                    stats['source_san_differs'] += 1
            stats['replay_s'] += time.perf_counter() - t0
            stats['games'] += 1
            stats['empty_games'] += d['n'] == 0
            cp.write_row((d['_id'], d['n'], tokens))
    stats['backfill_total_s'] = round(time.perf_counter() - started, 1)
    stats['replay_s'] = round(stats['replay_s'], 1)
    t, _ = timed(lambda: conn.execute('CREATE INDEX move_tokens_gin ON bench.move_tokens USING gin (tokens)'))
    stats['gin_build_s'] = round(t / 1000, 2)
    conn.execute('VACUUM ANALYZE bench.move_tokens')
    s = size(conn, 'bench.move_tokens')
    stats['table_total_bytes'] = s['t']
    stats['heap_bytes'] = s['h']
    stats['pk_bytes'] = size(conn, 'bench.move_tokens_pkey')['t']
    stats['gin_bytes'] = size(conn, 'bench.move_tokens_gin')['t']
    # Completeness: one token row per ready game
    stats['ready_games_without_row'] = conn.execute(
        "SELECT count(*) AS n FROM games g WHERE g.import_state = 'ready'"
        ' AND NOT EXISTS (SELECT 1 FROM bench.move_tokens m WHERE m.game_id = g.game_id)').fetchone()['n']
    print('backfill', stats, flush=True)
    return stats


# Section 2: write cost of the GIN index

def run_write_cost(conn):
    newest = [r['game_id'] for r in conn.execute(
        "SELECT game_id FROM games WHERE import_state = 'ready' AND played_at IS NOT NULL"
        ' ORDER BY played_at DESC, game_id DESC LIMIT %s', (UPLOADS,)).fetchall()]
    runs = {v: [] for v in ('none', 'maintained', 'rebuilt')}
    for rep in range(REPEATS):
        for variant in runs:
            conn.execute('DROP TABLE IF EXISTS bench.wc')
            conn.execute('CREATE TABLE bench.wc (game_id text COLLATE "C" PRIMARY KEY,'
                         ' ply_count smallint NOT NULL, tokens int4[])')
            if variant == 'maintained':
                conn.execute('CREATE INDEX wc_gin ON bench.wc USING gin (tokens)')
            started, last = time.perf_counter(), ''
            while True:
                rows = conn.execute(
                    'INSERT INTO bench.wc SELECT game_id, ply_count, tokens FROM bench.move_tokens'
                    ' WHERE game_id > %s ORDER BY game_id LIMIT %s RETURNING game_id', (last, LOAD_BATCH)).fetchall()
                if not rows:
                    break
                last = max(r['game_id'] for r in rows)
            load_s = time.perf_counter() - started
            build_s = None
            if variant == 'rebuilt':
                t, _ = timed(lambda: conn.execute('CREATE INDEX wc_gin ON bench.wc USING gin (tokens)'))
                build_s = t / 1000
            gin_after_load = size(conn, 'bench.wc_gin')['t'] if variant != 'none' else None
            # Uploads: newest games deleted and inserted again, one game per transaction
            conn.execute('DELETE FROM bench.wc WHERE game_id = ANY(%s)', (newest,))
            started = time.perf_counter()
            for gid in newest:
                conn.execute('INSERT INTO bench.wc SELECT game_id, ply_count, tokens FROM bench.move_tokens'
                             ' WHERE game_id = %s', (gid,))
            upload_ms = (time.perf_counter() - started) * 1000 / len(newest)
            row = {'load_s': round(load_s, 2), 'build_s': round(build_s, 2) if build_s else None,
                   'upload_ms_per_game': round(upload_ms, 3), 'gin_bytes_after_load': gin_after_load,
                   'gin_bytes_after_uploads': size(conn, 'bench.wc_gin')['t'] if variant != 'none' else None}
            runs[variant].append(row)
            print(rep + 1, variant, row, flush=True)
    conn.execute('DROP TABLE IF EXISTS bench.wc')
    median = {}
    for variant, rows in runs.items():
        median[variant] = {k: (statistics.median(r[k] for r in rows) if rows[0][k] is not None else None)
                           for k in rows[0]}
    return {'runs': runs, 'median': median, 'load_batch': LOAD_BATCH, 'uploads': UPLOADS}


# Section 3: searches

def plan_brief(plan):
    root = plan[0]['Plan']
    nodes = []

    def walk(n, depth):
        name = n['Node Type']
        if n.get('Index Name'):
            name += f"({n['Index Name']})"
        nodes.append(('  ' * depth) + name)
        for child in n.get('Plans', []):
            walk(child, depth + 1)

    walk(root, 0)
    return {'exec_ms': round(plan[0]['Execution Time'], 1), 'rows': root.get('Actual Rows'),
            'shared_hit': root.get('Shared Hit Blocks'), 'shared_read': root.get('Shared Read Blocks'),
            'nodes': nodes[:14]}


def explained(conn, fn):
    # Runs fn once with every search statement also run under EXPLAIN (ANALYZE, BUFFERS)
    plans = []
    real_exec, real_one = search.pg_execute, search.pg_one

    def record(c, sql, params=None):
        try:
            # Own savepoint so a cancelled EXPLAIN leaves the caller's transaction usable
            with c.transaction():
                plans.append(plan_brief(c.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql,
                                                  params).fetchone()['QUERY PLAN']))
        except pg_errors.QueryCanceled:
            plans.append({'cancelled': True})

    def ex(c, sql, params=None):
        record(c, sql, params)
        return real_exec(c, sql, params)

    def one(c, sql, params=None):
        record(c, sql, params)
        return real_one(c, sql, params)

    search.pg_execute, search.pg_one = ex, one
    try:
        timed(fn)
    finally:
        search.pg_execute, search.pg_one = real_exec, real_one
    return plans


class Search:
    # One search as the API would run it: filters, move filter, sort
    def __init__(self, conn, db, label, kind, value, extra, sort):
        self.conn, self.db, self.label, self.sort = conn, db, label, sort
        self.req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
        self.base = search.build_where(conn, self.req.filters)
        toks, flts = [], []
        if kind in ('line', 'line_turn'):
            text = value if kind == 'line' else value[0]
            line = parse_line(text)
            toks += [move_token(i, s) for i, s in enumerate(line.sans[:TOKEN_MAX_PLIES], start=1)]
            if line.plies <= 2:
                # Short lines: the turn index is tighter than the position index (fairer to design A)
                first = {f'moves.{i}.uci': u for i, u in enumerate(line.ucis[:-1])}
                n, color = (line.plies + 1) // 2, 'white' if line.plies % 2 else 'black'
                flts.append(dict(first, moves={'$elemMatch': {'move_number': n, 'color': color,
                                                              'uci': line.ucis[-1]}}))
            else:
                flts.append(mfb.line_filters(text)[0]['position_key'])
            self.covered = line.plies <= TOKEN_MAX_PLIES
        if kind in ('turn', 'line_turn'):
            n, color, san = (value if kind == 'turn' else value[1])[-3:]
            san = normalise_san(san)
            ply = mfb.ply_of(n, color)
            if ply <= TOKEN_MAX_PLIES:
                toks.append(move_token(ply, san))
                self.covered = getattr(self, 'covered', True)
            else:
                self.covered = False
            flts.append(mfb.turn_filters(n, color, san)[0]['uci_candidates'])
        self.toks = toks
        self.flt = flts[0] if len(flts) == 1 else {'$and': flts}
        self.w_collect = self.where(COLLECT_SQL, mv_toks=toks) if toks else self.where()
        self.w_walk = self.where(WALK_SQL, mv_toks=toks) if toks else self.where()
        self.w_gin = self.where(GIN_SQL, mv_toks=toks) if toks else self.where()

    def where(self, sql=None, **params):
        w = search.Where(list(self.base.parts), dict(self.base.params))
        if sql:
            w.add(sql, **params)
        return w

    def request(self, cursor):
        return search.PageRequest(self.req.filters, self.sort, PAGE, cursor)

    # Design B

    def b_count(self, capped):
        return search.count_games(self.conn, self.w_collect, capped)

    def b_page_collect(self, cursor=None):
        return search.page_ids(self.conn, self.w_collect, self.request(cursor))

    def b_page_walk(self, cursor=None):
        return search.page_ids(self.conn, self.w_walk, self.request(cursor))

    def token_matches(self):
        return self.conn.execute(
            'SELECT count(*) AS n FROM (SELECT 1 FROM bench.move_tokens WHERE tokens @> %s::int4[] LIMIT %s) s',
            (self.toks, MOVE_WALK_MIN)).fetchone()['n']

    def b_page_gin(self, cursor=None):
        return search.page_ids(self.conn, self.w_gin, self.request(cursor))

    def b_page_rule2(self, cursor=None):
        # Few token matches: collect them through the GIN index; otherwise the planner's choice
        if self.toks:
            n = self.conn.execute(
                'SELECT count(*) AS n FROM (SELECT 1 FROM bench.move_tokens WHERE tokens @> %s::int4[] LIMIT %s) s',
                (self.toks, GIN_MAX + 1)).fetchone()['n']
            if n <= GIN_MAX:
                return self.b_page_gin(cursor), 'gin'
        return self.b_page_collect(cursor), 'planner'

    def b_page_chosen(self, cursor=None):
        # Broad move filter: walk in sort order within a budget, else collect matches and sort
        if self.toks and self.token_matches() >= MOVE_WALK_MIN:
            try:
                with self.conn.transaction():
                    self.conn.execute(f"SET LOCAL statement_timeout = '{MOVE_WALK_BUDGET}'")
                    return self.b_page_walk(cursor), 'walk'
            except pg_errors.QueryCanceled:
                return self.b_page_collect(cursor), 'walk cancelled, collect'
        return self.b_page_collect(cursor), 'collect'

    # Design A (and the fallback beyond 20 plies), deciding once per search

    def a_decide(self):
        # Ids when few enough to hand over within DECIDE_MS, else None (broad)
        try:
            ids = [d['_id'] for d in self.db.game_moves.find(self.flt, {'_id': 1}, batch_size=10000,
                                                            max_time_ms=DECIDE_MS).limit(HANDOFF + 1)]
        except ExecutionTimeout:
            return None
        return ids if len(ids) <= HANDOFF else None

    def a_base(self):
        # Fallback keeps the stored 20-ply prefix in PostgreSQL; design A uses no tokens
        return self.w_collect if self.use_prefix else self.base

    def a_where(self, ids):
        w = search.Where(list(self.a_base().parts), dict(self.a_base().params))
        w.add('g.game_id = ANY(%(mv_ids)s)', mv_ids=ids)
        return w

    def a_scan(self, chunk, cursor, cap):
        started = time.perf_counter()
        found, req, status = [], search.PageRequest(self.req.filters, self.sort, chunk, cursor), 'exhausted'
        while True:
            if time.perf_counter() - started > BUDGET_S:
                return found, 'budget'
            ids, nxt = search.page_ids(self.conn, self.a_base(), req)
            if ids:
                hits = {d['_id'] for d in self.db.game_moves.find(dict(self.flt, _id={'$in': ids}), {'_id': 1},
                                                                  hint='_id_')}
                found += [i for i in ids if i in hits]
            if len(found) >= cap:
                return found, 'cap'
            if nxt is None:
                return found, status
            req.cursor = search.decode_cursor(nxt, self.sort)

    def a_count(self, ids, capped):
        if ids is not None:
            return search.count_games(self.conn, self.a_where(ids), capped), 'handoff'
        found, status = self.a_scan(COUNT_CHUNK, None, search.COUNT_CAP + 1 if capped else 10 ** 9)
        return len(found), status

    def a_page(self, ids, cursor=None):
        if ids is not None:
            return search.page_ids(self.conn, self.a_where(ids), self.request(cursor))[0], 'handoff'
        found, status = self.a_scan(500, cursor, PAGE)
        return found[:PAGE], status

    def cursor_after(self, game_id):
        if self.sort == 'newest':
            key = self.conn.execute('SELECT played_at FROM games WHERE game_id = %s', (game_id,)).fetchone()['played_at']
        else:
            key = self.conn.execute('SELECT max(rating) AS r FROM game_player WHERE game_id = %s',
                                    (game_id,)).fetchone()['r']
        return {'phase': 1, 'key': key, 'id': game_id}


def entry(m, value, extra=None):
    out = dict(m)
    if value == 'timeout':
        out['status'] = 'timeout'
    elif extra:
        out.update(extra)
    return out


def run_design_b(s, cursor=None):
    row = {}
    m, n = measure(lambda: s.b_count(True))
    row['live_count'] = entry(m, n, {'n': n})
    m, n = measure(lambda: s.b_count(False))
    row['exact_total'] = entry(m, n, {'n': n})
    for name, fn in (('page_collect', s.b_page_collect), ('page_walk', s.b_page_walk)):
        m, res = measure(lambda: fn(cursor))
        row[name] = entry(m, res, {'ids': res[0]} if res != 'timeout' else None)
    m, res = measure(lambda: s.b_page_chosen(cursor))
    row['page_chosen'] = dict(m, ids=res[0][0], method=res[1])
    m, res = measure(lambda: s.b_page_gin(cursor))
    row['page_gin'] = entry(m, res, {'ids': res[0]} if res != 'timeout' else None)
    m, res = measure(lambda: s.b_page_rule2(cursor))
    row['page_rule2'] = dict(m, ids=res[0][0], method=res[1])
    m, n = measure(s.token_matches)
    row['token_match_check'] = dict(m, n=n)
    return row


def run_design_a(s, cursor=None):
    s.use_prefix = False
    row = {}
    t, ids = timed(s.a_decide)
    row['decide'] = {'ms': round(t, 1), 'handoff_ids': None if ids is None else len(ids)}
    m, (n, st) = measure(lambda: s.a_count(ids, True))
    row['live_count'] = dict(m, n=n, status=st)
    m, (page, st) = measure(lambda: s.a_page(ids, cursor))
    row['page'] = dict(m, ids=page, status=st)
    m, (n, st) = measure(lambda: s.a_count(ids, False))
    row['exact_total'] = dict(m, n=n, status=st)
    return row, ids


def run_searches(db, conn, cases, deep_cases, fallback_cases):
    out = {'settings': {'page': PAGE, 'handoff': HANDOFF, 'decide_ms': DECIDE_MS, 'budget_s': BUDGET_S,
                        'move_walk_min': MOVE_WALK_MIN, 'gin_max': GIN_MAX, 'move_walk_budget': MOVE_WALK_BUDGET,
                        'rating_walk_budget': search.WALK_BUDGET, 'count_cap': search.COUNT_CAP},
           'cases': [], 'deep': [], 'fallback': []}
    conn.execute(f"SET statement_timeout = '{int(BUDGET_S * 1000)}ms'")
    for label, kind, value, extra, sort in cases:
        s = Search(conn, db, label, kind, value, extra, sort)
        row = {'case': label, 'B': run_design_b(s)}
        page1 = row['B']['page_collect']['ids']
        if len(page1) == PAGE:
            cur = s.cursor_after(page1[-1])
            row['B_page2'] = {k: row2 for k, row2 in run_design_b(s, cur).items() if k.startswith('page')}
        row['A'], _ = run_design_a(s)
        if len(page1) == PAGE:
            m, (page2, st) = measure(lambda: s.a_page(s.a_decide(), cur))
            row['A']['page2_including_decide'] = dict(m, ids=page2, status=st)
        row['plans'] = {
            'count': explained(conn, lambda: s.b_count(False)),
            'page_collect': explained(conn, s.b_page_collect),
            'page_walk': explained(conn, s.b_page_walk),
            'page_rule2': explained(conn, s.b_page_rule2),
        }
        b = row['B']
        row['agree'] = {
            'pages_B': b['page_collect']['ids'] == b['page_chosen']['ids'] == b['page_rule2']['ids']
            and b['page_gin'].get('ids', b['page_collect']['ids']) == b['page_collect']['ids']
            and b['page_walk'].get('ids', b['page_collect']['ids']) == b['page_collect']['ids'],
            'page1_A_B': row['A']['page']['ids'] == b['page_collect']['ids'],
            'total_A_B': row['A']['exact_total']['n'] == b['exact_total']['n'],
        }
        if 'B_page2' in row:
            p2 = row['B_page2']
            row['agree']['page2_A_B'] = row['A']['page2_including_decide']['ids'] == p2['page_collect']['ids']
            row['agree']['page2_B'] = p2['page_chosen']['ids'] == p2['page_collect']['ids'] == p2['page_rule2']['ids']
        print(label, json.dumps({'B': {k: (v['ms'], v.get('n'), v.get('method') or v.get('status'))
                                       for k, v in b.items()},
                                 'A': {k: (v['ms'], v.get('n'), v.get('status')) for k, v in row['A'].items()},
                                 'agree': row['agree']}), flush=True)
        out['cases'].append(row)

    for label, kind, value, extra, sort in deep_cases:
        s = Search(conn, db, label, kind, value, extra, sort)
        cursor, ids_seen = None, []
        for _ in range(DEEP_PAGE - 1):
            ids, nxt = s.b_page_collect(cursor)
            ids_seen += ids
            cursor = search.decode_cursor(nxt, sort)
        row = {'case': label, 'B': {k: v for k, v in run_design_b(s, cursor).items() if k.startswith('page')}}
        s.use_prefix = False
        m, (page, st) = measure(lambda: s.a_page(s.a_decide(), cursor))
        row['A_page_including_decide'] = dict(m, ids=page, status=st)
        row['agree'] = (row['B']['page_chosen']['ids'] == row['B']['page_collect']['ids'] == row['B']['page_rule2']['ids']
                        == row['A_page_including_decide']['ids'])
        print(label, {k: (v['ms'], v.get('method') or v.get('status')) for k, v in row['B'].items()},
              row['A_page_including_decide']['ms'], 'agree', row['agree'], flush=True)
        out['deep'].append(row)

    for label, kind, value, extra, sort in fallback_cases:
        s = Search(conn, db, label, kind, value, extra, sort)
        s.use_prefix = bool(s.toks)
        row = {'case': label, 'prefix_tokens': len(s.toks)}
        # Reference: every matching id from MongoDB without a time limit, then PostgreSQL
        t, all_ids = timed(lambda: [d['_id'] for d in db.game_moves.find(s.flt, {'_id': 1}, batch_size=10000,
                                                                        max_time_ms=mfb.MAX_MS)])
        ref_w = s.where('g.game_id = ANY(%(ref_ids)s)', ref_ids=all_ids)
        conn.execute("SET statement_timeout = '60s'")
        ref_total = search.count_games(conn, ref_w, False)
        ref_page = search.page_ids(conn, ref_w, s.request(None))[0]
        conn.execute(f"SET statement_timeout = '{int(BUDGET_S * 1000)}ms'")
        row['reference'] = {'mongo_ids': len(all_ids), 'collect_ms': round(t, 1), 'total': ref_total}
        t, ids = timed(s.a_decide)
        row['decide'] = {'ms': round(t, 1), 'handoff_ids': None if ids is None else len(ids)}
        m, (n, st) = measure(lambda: s.a_count(ids, True))
        row['live_count'] = dict(m, n=n, status=st)
        m, (page, st) = measure(lambda: s.a_page(ids))
        row['page'] = dict(m, ids=page, status=st)
        m, (n, st) = measure(lambda: s.a_count(ids, False))
        row['exact_total'] = dict(m, n=n, status=st)
        row['agree'] = {'page': page == ref_page, 'total': n == ref_total}
        print(label, row['reference'], row['decide'],
              {k: (row[k]['ms'], row[k].get('n'), row[k]['status']) for k in ('live_count', 'page', 'exact_total')},
              row['agree'], flush=True)
        out['fallback'].append(row)
    conn.execute('RESET statement_timeout')
    return out


def main():
    smoke = len(sys.argv) > 1 and sys.argv[1] == 'smoke'
    searches_only = len(sys.argv) > 1 and sys.argv[1] in ('searches', 'fallback')
    fallback_only = len(sys.argv) > 1 and sys.argv[1] == 'fallback'
    db = mfb.MongoClient(mfb.os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        mfb.os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    results = json.loads(OUT.read_text()) if OUT.exists() and not smoke else {}
    results['run_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    results['dataset'] = '1M demo dataset (local chessmaster)'
    with psycopg.connect(mfb.os.environ['CHESSMASTER_PG_DSN'], autocommit=True, row_factory=dict_row) as conn:
        try:
            backfill = run_backfill(db, conn, limit=5000 if smoke else None)
            results['backfill_rerun' if searches_only else 'backfill'] = backfill
            if not smoke and not searches_only:
                save(results)
                results['write_cost'] = run_write_cost(conn)
                save(results)
            if fallback_only:
                results['searches']['fallback'] = run_searches(db, conn, [], [], FALLBACK_CASES)['fallback']
            else:
                results['searches'] = run_searches(db, conn, CASES[:2] if smoke else CASES,
                                                   DEEP_CASES[:1] if smoke else DEEP_CASES,
                                                   FALLBACK_CASES[2:3] if smoke else FALLBACK_CASES)
            if not smoke:
                save(results)
        finally:
            conn.execute('RESET statement_timeout')
            conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    print('saved' if not smoke else 'smoke ok')


if __name__ == '__main__':
    main()
