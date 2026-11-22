# Move token round 3: turn filters at any depth
# V2 = 20-ply token table plus a late-ply table (ply 21 to the end); V1 = one table with every ply
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/move_tokens_depth_bench.py [smoke]
# Builds a scratch schema bench in the local chessmaster database and drops it at the end.
# Reads game_moves only. No project table is changed.
import json
from contextlib import ExitStack
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_filter_bench as mfb  # noqa: E402  (loads backend .env and puts backend on the path)
import move_tokens_bench as mtb  # noqa: E402

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402
from app.moves import TOKEN_SAN_BITS, normalise_san, parse_line, san_code  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'move-tokens-depth.json'
EARLY = 20
PAGE = 8
GIN_MAX = 20_000
DEEP_PAGE = 25
UPLOADS = 2000
TABLES = {'early': 'bench.move_tokens', 'late': 'bench.move_tokens_late', 'all': 'bench.move_tokens_all'}

REGRESSION = mtb.CASES
LATE = [  # (label, line or None, [(move number, colour, SAN)], extra filters, sort)
    ('11. O-O, newest', None, [(11, 'white', 'O-O')], '', 'newest'),
    ('11. O-O + blitz, top rated', None, [(11, 'white', 'O-O')], 'timeClass=blitz', 'rating'),
    ('11. O-O + rating 2500+, top rated', None, [(11, 'white', 'O-O')], 'ratingMin=2500', 'rating'),
    ('11. O-O + player maia1, newest', None, [(11, 'white', 'O-O')], 'player=maia1', 'newest'),
    ('11. h3, newest', None, [(11, 'white', 'h3')], '', 'newest'),
    ('20. Rxe8, newest', None, [(20, 'white', 'Rxe8')], '', 'newest'),
    ('20... Kf7 + bullet, top rated', None, [(20, 'black', 'Kf7')], 'timeClass=bullet', 'rating'),
    ('30. Kf2, newest', None, [(30, 'white', 'Kf2')], '', 'newest'),
    ('40. Kg2, newest', None, [(40, 'white', 'Kg2')], '', 'newest'),
    ('150. Kf2 (beyond every game), newest', None, [(150, 'white', 'Kf2')], '', 'newest'),
    ('line e4 c5 + 15. h3, newest', 'e4 c5', [(15, 'white', 'h3')], '', 'newest'),
    ('11. O-O + 12. h3, top rated', None, [(11, 'white', 'O-O'), (12, 'white', 'h3')], '', 'rating'),
]
DEEP = [
    ('page 25 of 11. O-O, newest', None, [(11, 'white', 'O-O')], '', 'newest'),
    ('page 25 of 11. O-O + blitz, top rated', None, [(11, 'white', 'O-O')], 'timeClass=blitz', 'rating'),
]


def plan_brief(plan):
    # Node outline plus exact and lossy bitmap blocks
    root = plan[0]['Plan']
    nodes, exact, lossy = [], 0, 0

    def walk(n, depth):
        nonlocal exact, lossy
        name = n['Node Type'] + (f"({n['Index Name']})" if n.get('Index Name') else '')
        if n['Node Type'] in ('Seq Scan', 'Bitmap Heap Scan', 'Index Scan', 'Index Only Scan') and n.get('Relation Name'):
            name += f" on {n.get('Schema', '')}.{n['Relation Name']}"
        nodes.append(('  ' * depth) + name)
        exact += n.get('Exact Heap Blocks', 0) or 0
        lossy += n.get('Lossy Heap Blocks', 0) or 0
        for child in n.get('Plans', []):
            walk(child, depth + 1)

    walk(root, 0)
    return {'exec_ms': round(plan[0]['Execution Time'], 1), 'shared_hit': root.get('Shared Hit Blocks'),
            'shared_read': root.get('Shared Read Blocks'), 'exact_heap_blocks': exact, 'lossy_heap_blocks': lossy,
            'nodes': nodes[:16]}


mtb.plan_brief = plan_brief  # used by mtb.explained


def tok(ply, san, cache={}):
    code = cache.get(san)
    if code is None:
        code = cache[san] = san_code(san)
    return (ply << TOKEN_SAN_BITS) | code


def build(db, conn, dsn, limit=None):
    conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    conn.execute('CREATE SCHEMA bench')
    for name, rel in TABLES.items():
        conn.execute(f'CREATE TABLE {rel} (game_id text COLLATE "C" PRIMARY KEY REFERENCES public.games'
                     ' ON DELETE CASCADE, tokens int4[] NOT NULL)')
    pipeline = [{'$project': {'s': '$moves.san'}}]
    if limit:
        pipeline.insert(0, {'$limit': limit})
    stats = {'games': 0, 'tokens_early': 0, 'tokens_late': 0, 'longest_game_plies': 0}
    conns = {name: psycopg.connect(dsn, autocommit=True) for name in TABLES}
    started = time.perf_counter()
    try:
        stack = ExitStack()
        copies = {name: stack.enter_context(conns[name].cursor().copy(f'COPY {rel} (game_id, tokens) FROM STDIN'))
                  for name, rel in TABLES.items()}
        for d in db.game_moves.aggregate(pipeline, allowDiskUse=True, batchSize=2000):
            # Stored SAN equals canonical SAN in every game of this dataset (round 2), so no replay
            toks = [tok(i, s) for i, s in enumerate(d['s'], start=1)]
            copies['early'].write_row((d['_id'], toks[:EARLY]))
            copies['late'].write_row((d['_id'], toks[EARLY:]))
            copies['all'].write_row((d['_id'], toks))
            stats['games'] += 1
            stats['tokens_early'] += min(len(toks), EARLY)
            stats['tokens_late'] += max(len(toks) - EARLY, 0)
            stats['longest_game_plies'] = max(stats['longest_game_plies'], len(toks))
        stack.close()
    finally:
        for c in conns.values():
            c.close()
    stats['backfill_pass_s'] = round(time.perf_counter() - started, 1)
    for name, rel in TABLES.items():
        t, _ = mtb.timed(lambda: conn.execute(f'CREATE INDEX {name}_gin ON {rel} USING gin (tokens)'))
        conn.execute(f'VACUUM ANALYZE {rel}')
        stats[name] = {'gin_build_s': round(t / 1000, 2),
                       'heap_bytes': mtb.size(conn, rel)['h'],
                       'total_bytes': mtb.size(conn, rel)['t'],
                       'pk_bytes': mtb.size(conn, rel.replace('bench.', 'bench.') + '_pkey')['t'],
                       'gin_bytes': mtb.size(conn, f'bench.{name}_gin')['t']}
    stats['ready_games_without_row'] = conn.execute(
        "SELECT count(*) AS n FROM games g WHERE g.import_state = 'ready'"
        ' AND NOT EXISTS (SELECT 1 FROM bench.move_tokens_late m WHERE m.game_id = g.game_id)').fetchone()['n']
    print('build', stats, flush=True)
    return stats


class Search:
    def __init__(self, conn, db, variant, line, turns, extra, sort):
        self.conn, self.db, self.variant, self.sort = conn, db, variant, sort
        self.req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
        self.base = search.build_where(conn, self.req.filters)
        toks, flts = [], []
        if line:
            parsed = parse_line(line)
            toks += [tok(i, s) for i, s in enumerate(parsed.sans, start=1)]
            flts.append(mfb.line_filters(line)[0]['position_key'])
        for n, color, san in turns:
            san = normalise_san(san)
            toks.append(tok(mfb.ply_of(n, color), san))
            flts.append(mfb.turn_filters(n, color, san)[0]['uci_candidates'])
        self.flt = flts[0] if len(flts) == 1 else {'$and': flts}
        early = [t for t in toks if t >> TOKEN_SAN_BITS <= EARLY]
        late = [t for t in toks if t >> TOKEN_SAN_BITS > EARLY]
        if variant == 'V1':
            self.parts = [('all', toks)]
        else:
            self.parts = [(name, ts) for name, ts in (('early', early), ('late', late)) if ts]

    def where(self, gin_table=None):
        w = search.Where(list(self.base.parts), dict(self.base.params))
        for i, (name, ts) in enumerate(self.parts):
            key = f'mv{i}'
            if name == gin_table:
                w.add(f'g.game_id = ANY(ARRAY(SELECT m.game_id FROM {TABLES[name]} m'
                      f' WHERE m.tokens @> %({key})s::int4[]))', **{key: ts})
            else:
                w.add(f'EXISTS (SELECT 1 FROM {TABLES[name]} m WHERE m.game_id = g.game_id'
                      f' AND m.tokens @> %({key})s::int4[])', **{key: ts})
        return w

    def request(self, cursor):
        return search.PageRequest(self.req.filters, self.sort, PAGE, cursor)

    def count(self, capped):
        return search.count_games(self.conn, self.where(), capped)

    def page_planner(self, cursor=None):
        return search.page_ids(self.conn, self.where(), self.request(cursor))

    def page_gin(self, cursor=None):
        return search.page_ids(self.conn, self.where(self.narrowest()[0]), self.request(cursor))

    def narrowest(self):
        best = None
        for name, ts in self.parts:
            n = self.conn.execute(f'SELECT count(*) AS n FROM (SELECT 1 FROM {TABLES[name]}'
                                  ' WHERE tokens @> %s::int4[] LIMIT %s) s', (ts, GIN_MAX + 1)).fetchone()['n']
            if best is None or n < best[1]:
                best = (name, n)
        return best

    def page_rule2(self, cursor=None):
        name, n = self.narrowest()
        if n <= GIN_MAX:
            return search.page_ids(self.conn, self.where(name), self.request(cursor)), 'gin'
        return search.page_ids(self.conn, self.where(), self.request(cursor)), 'planner'


def run_variant(s, cursor=None, with_counts=True):
    row = {}
    if with_counts:
        m, n = mtb.measure(lambda: s.count(True))
        row['live_count'] = mtb.entry(m, n, {'n': n})
        m, n = mtb.measure(lambda: s.count(False))
        row['exact_total'] = mtb.entry(m, n, {'n': n})
    m, res = mtb.measure(lambda: s.page_rule2(cursor))
    row['page_rule2'] = mtb.entry(m, res, {'ids': res[0][0], 'method': res[1]} if res != 'timeout' else None)
    m, res = mtb.measure(lambda: s.page_gin(cursor))
    row['page_gin'] = mtb.entry(m, res, {'ids': res[0]} if res != 'timeout' else None)
    m, res = mtb.measure(lambda: s.page_planner(cursor))
    row['page_planner'] = mtb.entry(m, res, {'ids': res[0]} if res != 'timeout' else None)
    return row


def reference(conn, db, s):
    ids = [d['_id'] for d in db.game_moves.find(s.flt, {'_id': 1}, batch_size=10000, max_time_ms=mfb.MAX_MS)]
    w = search.Where(list(s.base.parts), dict(s.base.params))
    w.add('g.game_id = ANY(%(ref_ids)s)', ref_ids=ids)
    conn.execute("SET statement_timeout = '120s'")
    total = search.count_games(conn, w, False)
    page1, nxt = search.page_ids(conn, w, s.request(None))
    page2 = search.page_ids(conn, w, s.request(search.decode_cursor(nxt, s.sort)))[0] if nxt else []
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    return {'mongo_ids': len(ids), 'total': total, 'page1': page1, 'page2': page2}


def brief(row):
    out = {k: (v['ms'], v.get('n'), v.get('method') or v.get('status')) for k, v in row.items() if 'ms' in v}
    if 'page2' in row:
        out['page2'] = brief(row['page2'])
    return out


def run_searches(db, conn, regression, late, deep):
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    out = {'settings': {'page': PAGE, 'gin_max': GIN_MAX, 'budget_s': mtb.BUDGET_S, 'early_plies': EARLY},
           'regression': [], 'late': [], 'deep': []}
    for label, kind, value, extra, sort in regression:
        line, turns = None, []
        if kind == 'line':
            line = value
        elif kind == 'turn':
            turns = [value[-3:]]
        else:
            line, turns = value[0], [value[1]]
        row = {'case': label}
        for variant in ('V2', 'V1'):
            s = Search(conn, db, variant, line, turns, extra, sort)
            row[variant] = run_variant(s)
            row[f'{variant}_plans'] = {'exact_total': mtb.explained(conn, lambda: s.count(False)),
                                       'page_rule2': mtb.explained(conn, s.page_rule2)}
        row['agree'] = (row['V1']['exact_total'].get('n') == row['V2']['exact_total'].get('n')
                        and row['V1']['page_rule2'].get('ids') == row['V2']['page_rule2'].get('ids'))
        print(label, {v: brief(row[v]) for v in ('V2', 'V1')}, 'agree', row['agree'], flush=True)
        out['regression'].append(row)

    for label, line, turns, extra, sort in late:
        s2 = Search(conn, db, 'V2', line, turns, extra, sort)
        ref = reference(conn, db, s2)
        row = {'case': label, 'reference': {k: ref[k] for k in ('mongo_ids', 'total')}, 'agree': {}}
        for variant in ('V2', 'V1'):
            s = Search(conn, db, variant, line, turns, extra, sort)
            r = run_variant(s)
            if len(ref['page1']) == PAGE and ref['page2']:
                cur = search.decode_cursor(
                    search.encode_cursor(sort, 1, mtb.Search.cursor_after(s, ref['page1'][-1])['key'],
                                         ref['page1'][-1]), sort)
                r['page2'] = run_variant(s, cur, with_counts=False)
            row[variant] = r
            row[f'{variant}_plans'] = {'exact_total': mtb.explained(conn, lambda: s.count(False)),
                                       'page_rule2': mtb.explained(conn, s.page_rule2)}
            pages = [r[k].get('ids') for k in ('page_rule2', 'page_gin', 'page_planner') if 'ids' in r[k]]
            row['agree'][variant] = {
                'total': r['exact_total'].get('n') == ref['total'],
                'page1': all(p == ref['page1'] for p in pages),
                'page2': all(r['page2'][k].get('ids', ref['page2']) == ref['page2']
                             for k in ('page_rule2', 'page_gin', 'page_planner')) if 'page2' in r else None,
            }
        print(label, row['reference'], {v: brief(row[v]) for v in ('V2', 'V1')}, row['agree'], flush=True)
        out['late'].append(row)

    for label, line, turns, extra, sort in deep:
        row = {'case': label}
        s = Search(conn, db, 'V2', line, turns, extra, sort)
        cursor = None
        for _ in range(DEEP_PAGE - 1):
            ids, nxt = s.page_rule2(cursor)[0]
            cursor = search.decode_cursor(nxt, sort)
        for variant in ('V2', 'V1'):
            sv = Search(conn, db, variant, line, turns, extra, sort)
            row[variant] = run_variant(sv, cursor, with_counts=False)
        pages = [row[v][k].get('ids') for v in ('V2', 'V1') for k in ('page_rule2', 'page_gin', 'page_planner')
                 if 'ids' in row[v][k]]
        row['agree'] = all(p == pages[0] for p in pages)
        print(label, {v: brief(row[v]) for v in ('V2', 'V1')}, 'agree', row['agree'], flush=True)
        out['deep'].append(row)
    conn.execute('RESET statement_timeout')
    return out


def run_uploads(conn):
    # Per game upload cost with each GIN maintained (foreign key to games included)
    newest = [r['game_id'] for r in conn.execute(
        "SELECT game_id FROM games WHERE import_state = 'ready' AND played_at IS NOT NULL"
        ' ORDER BY played_at DESC, game_id DESC LIMIT %s', (UPLOADS,)).fetchall()]
    out = {}
    for name, rel in TABLES.items():
        runs = []
        for _ in range(3):
            conn.execute('DROP TABLE IF EXISTS bench.hold')
            conn.execute(f'CREATE TABLE bench.hold AS SELECT * FROM {rel} WHERE game_id = ANY(%s)', (newest,))
            conn.execute(f'DELETE FROM {rel} WHERE game_id = ANY(%s)', (newest,))
            started = time.perf_counter()
            for gid in newest:
                conn.execute(f'INSERT INTO {rel} SELECT * FROM bench.hold WHERE game_id = %s', (gid,))
            runs.append((time.perf_counter() - started) * 1000 / len(newest))
        out[name] = {'upload_ms_per_game': round(statistics.median(runs), 3), 'runs': [round(r, 3) for r in runs]}
        print('upload', name, out[name], flush=True)
    conn.execute('DROP TABLE IF EXISTS bench.hold')
    return out


def main():
    smoke = len(sys.argv) > 1 and sys.argv[1] == 'smoke'
    db = mfb.MongoClient(mfb.os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        mfb.os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    dsn = mfb.os.environ['CHESSMASTER_PG_DSN']
    results = {'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
               'dataset': '1M demo dataset (local chessmaster)'}
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        try:
            results['build'] = build(db, conn, dsn, limit=5000 if smoke else None)
            if not smoke:
                mtb.OUT = OUT
                mtb.save(results)
            results['searches'] = run_searches(db, conn, REGRESSION[:1] if smoke else REGRESSION,
                                               LATE[5:6] if smoke else LATE, [] if smoke else DEEP)
            if not smoke:
                mtb.save(results)
            results['uploads'] = run_uploads(conn) if not smoke else None
            if not smoke:
                mtb.save(results)
        finally:
            conn.execute('RESET statement_timeout')
            conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    print('saved' if not smoke else 'smoke ok')


if __name__ == '__main__':
    main()
