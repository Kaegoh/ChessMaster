# Position (fen) filter: designs compared on the 1M demo set
# A: MongoDB position index only (adaptive hand-off, decided once per search), no new storage
# B: PostgreSQL hashes of every position a game passes through, GIN
# C: PostgreSQL hashes of positions after plies 0 to 20 plus the final position, GIN; later positions from MongoDB
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/position_filter_bench.py [smoke]
# Builds a scratch schema bench in the local chessmaster database and drops it at the end.
import hashlib
import json
import sys
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_filter_bench as mfb  # noqa: E402  (loads backend .env and puts backend on the path)
import move_tokens_bench as mtb  # noqa: E402
import move_tokens_depth_bench as mdb  # noqa: E402  (plan_brief with lossy blocks)

import chess  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from pymongo.errors import ExecutionTimeout  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402
from app.moves import parse_line, position_key  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'position-filter.json'
EARLY = 20  # design C: positions after plies 0 to EARLY are stored
PAGE = 8
GIN_MAX = 20_000
HANDOFF = 20_000
DECIDE_MS = 1000
TABLES = {'all': 'bench.pos_all', 'early': 'bench.pos_early'}
PLY_INDEX = 'bench_position_ply'  # design C: temporary MongoDB index (moves.position_before, moves.ply)


def pos_hash(key):
    # 64-bit hash of the stored position key (four FEN fields, en passant only when legal)
    return int.from_bytes(hashlib.blake2b(key.encode(), digest_size=8).digest(), 'big', signed=True)


def key_after(line):
    board = chess.Board()
    for san in parse_line(line).sans if line else []:
        board.push_san(san)
    return position_key(board)


def build(db, conn, dsn, limit=None):
    conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    conn.execute('CREATE SCHEMA bench')
    for rel in TABLES.values():
        conn.execute(f'CREATE TABLE {rel} (game_id text COLLATE "C" PRIMARY KEY REFERENCES public.games'
                     ' ON DELETE CASCADE, hashes int8[] NOT NULL)')
    conn.execute('CREATE TABLE bench.pos_final (game_id text COLLATE "C" PRIMARY KEY, hash int8 NOT NULL)')
    pipeline = [{'$project': {'f': '$initial_fen', 'p': '$moves.position_before',
                              'u': {'$arrayElemAt': ['$moves.uci', -1]}}}]
    if limit:
        pipeline.insert(0, {'$limit': limit})
    stats = {'games': 0, 'positions': 0, 'distinct_in_game_all': 0, 'distinct_in_game_early': 0}
    conns = {name: psycopg.connect(dsn, autocommit=True) for name in ('all', 'early', 'final')}
    started = time.perf_counter()
    try:
        with ExitStack() as stack:
            cp = {name: stack.enter_context(conns[name].cursor().copy(
                f'COPY {rel} (game_id, hashes) FROM STDIN')) for name, rel in TABLES.items()}
            cp['final'] = stack.enter_context(conns['final'].cursor().copy(
                'COPY bench.pos_final (game_id, hash) FROM STDIN'))
            for d in db.game_moves.aggregate(pipeline, allowDiskUse=True, batchSize=2000):
                keys = d['p']
                if keys:
                    board = chess.Board(keys[-1] + ' 0 1')
                    board.push(chess.Move.from_uci(d['u']))
                    final = position_key(board)
                else:
                    final = ' '.join(d['f'].split()[:4])
                hashes = [pos_hash(k) for k in keys] + [pos_hash(final)]
                every = sorted(set(hashes))
                early = sorted(set(hashes[:EARLY + 1]) | {hashes[-1]})
                cp['all'].write_row((d['_id'], every))
                cp['early'].write_row((d['_id'], early))
                cp['final'].write_row((d['_id'], hashes[-1]))
                stats['games'] += 1
                stats['positions'] += len(hashes)
                stats['distinct_in_game_all'] += len(every)
                stats['distinct_in_game_early'] += len(early)
    finally:
        for c in conns.values():
            c.close()
    stats['backfill_pass_s'] = round(time.perf_counter() - started, 1)
    conn.execute('CREATE INDEX pos_final_hash ON bench.pos_final (hash)')
    for name, rel in TABLES.items():
        t, _ = mtb.timed(lambda: conn.execute(f'CREATE INDEX {name}_gin ON {rel} USING gin (hashes)'))
        conn.execute(f'VACUUM ANALYZE {rel}')
        size = mtb.size(conn, rel)
        stats[name] = {'gin_build_s': round(t / 1000, 1), 'heap_bytes': size['h'], 'total_bytes': size['t'],
                       'pk_bytes': mtb.size(conn, rel + '_pkey')['t'], 'gin_bytes': mtb.size(conn, f'bench.{name}_gin')['t']}
    conn.execute('VACUUM ANALYZE bench.pos_final')
    print('build', stats, flush=True)
    return stats


class Search:
    def __init__(self, conn, db, design, key, extra, sort):
        self.conn, self.db, self.design, self.key, self.sort = conn, db, design, key, sort
        self.h = pos_hash(key)
        self.req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
        self.base = search.build_where(conn, self.req.filters)
        self.late_ids = None

    def copy_base(self):
        return search.Where(list(self.base.parts), dict(self.base.params))

    def request(self, cursor):
        return search.PageRequest(self.req.filters, self.sort, PAGE, cursor)

    # Design B and C

    def late(self):
        # C: games reaching the position only after ply EARLY (never the final position, stored in PostgreSQL)
        flt = {'moves': {'$elemMatch': {'position_before': self.key, 'ply': {'$gte': EARLY + 2}}}}
        try:
            ids = [d['_id'] for d in self.db.game_moves.find(flt, {'_id': 1}, hint=PLY_INDEX,
                                                            max_time_ms=DECIDE_MS).limit(HANDOFF + 1)]
        except ExecutionTimeout:
            return None
        return ids if len(ids) <= HANDOFF else None

    def where(self, gin=False):
        w = self.copy_base()
        table = TABLES['all' if self.design == 'B' else 'early']
        if gin:
            cond = f'g.game_id = ANY(ARRAY(SELECT p.game_id FROM {table} p WHERE p.hashes @> ARRAY[%(ph)s::int8]))'
        else:
            cond = f'EXISTS (SELECT 1 FROM {table} p WHERE p.game_id = g.game_id AND p.hashes @> ARRAY[%(ph)s::int8])'
        if self.design == 'C':
            cond = f'({cond} OR g.game_id = ANY(%(late)s))'
            w.add(cond, ph=self.h, late=self.late_ids)
        else:
            w.add(cond, ph=self.h)
        return w

    def prepare(self):
        if self.design == 'C':
            self.late_ids = self.late()
            if self.late_ids is None:
                raise RuntimeError('late positions too broad to hand over')

    def count(self, capped):
        self.prepare()
        return search.count_games(self.conn, self.where(), capped)

    def matches(self):
        table = TABLES['all' if self.design == 'B' else 'early']
        return self.conn.execute(f'SELECT count(*) AS n FROM (SELECT 1 FROM {table} WHERE hashes @> ARRAY[%s::int8]'
                                 ' LIMIT %s) s', (self.h, GIN_MAX + 1)).fetchone()['n']

    def page(self, cursor=None):
        self.prepare()
        gin = self.matches() <= GIN_MAX
        return search.page_ids(self.conn, self.where(gin), self.request(cursor))[0], 'gin' if gin else 'planner'

    # Design A

    def a_decide(self):
        try:
            ids = [d['_id'] for d in self.db.game_moves.find({'moves.position_before': self.key}, {'_id': 1},
                                                            batch_size=10000, max_time_ms=DECIDE_MS).limit(HANDOFF + 1)]
        except ExecutionTimeout:
            return None
        return ids if len(ids) <= HANDOFF else None

    def a_where(self, ids):
        w = self.copy_base()
        w.add('g.game_id = ANY(%(mv_ids)s)', mv_ids=ids)
        return w

    def a_scan(self, chunk, cursor, cap):
        started = time.perf_counter()
        found, req = [], search.PageRequest(self.req.filters, self.sort, chunk, cursor)
        while True:
            if time.perf_counter() - started > mtb.BUDGET_S:
                return found, 'budget'
            ids, nxt = search.page_ids(self.conn, self.base, req)
            if ids:
                hits = {d['_id'] for d in self.db.game_moves.find(
                    {'_id': {'$in': ids}, 'moves.position_before': self.key}, {'_id': 1}, hint='_id_')}
                found += [i for i in ids if i in hits]
            if len(found) >= cap:
                return found, 'cap'
            if nxt is None:
                return found, 'exhausted'
            req.cursor = search.decode_cursor(nxt, self.sort)

    def a_count(self, ids, capped):
        if ids is not None:
            return search.count_games(self.conn, self.a_where(ids), capped), 'handoff'
        found, status = self.a_scan(2000, None, search.COUNT_CAP + 1 if capped else 10 ** 9)
        return len(found), status

    def a_page(self, ids):
        if ids is not None:
            return search.page_ids(self.conn, self.a_where(ids), self.request(None))[0], 'handoff'
        found, status = self.a_scan(500, None, PAGE)
        return found[:PAGE], status


def reference(conn, db, s, mongo_ids=True):
    # Every game reaching the position: MongoDB position index (no time limit) plus final positions
    ids = set()
    if mongo_ids:
        ids = {d['_id'] for d in db.game_moves.find({'moves.position_before': s.key}, {'_id': 1},
                                                   batch_size=10000, max_time_ms=600_000)}
    finals = {r['game_id'] for r in conn.execute('SELECT game_id FROM bench.pos_final WHERE hash = %s', (s.h,))}
    w = s.copy_base()
    w.add('g.game_id = ANY(%(ref)s)', ref=sorted(ids | finals))
    conn.execute("SET statement_timeout = '300s'")
    total = search.count_games(conn, w, False)
    page1 = search.page_ids(conn, w, s.request(None))[0]
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    return {'mongo_ids': len(ids), 'final_only': len(finals - ids), 'total': total, 'page1': page1}


def cases(conn, db):
    # Fixed positions from opening lines plus positions of one fixed real game (newest game of 45+ plies)
    newest = conn.execute(
        "SELECT g.game_id FROM games g JOIN bench.pos_all p USING (game_id) WHERE g.import_state = 'ready'"
        ' AND cardinality(p.hashes) >= 46 ORDER BY g.played_at DESC, g.game_id DESC LIMIT 1').fetchone()['game_id']
    doc = db.game_moves.find_one({'_id': newest}, {'moves.position_before': 1, 'moves.uci': 1})
    keys = [m['position_before'] for m in doc['moves']]
    board = chess.Board(keys[-1] + ' 0 1')
    board.push(chess.Move.from_uci(doc['moves'][-1]['uci']))
    return newest, [
        ('start position, newest', key_after(''), '', 'newest'),
        ('after 1. e4, newest', key_after('e4'), '', 'newest'),
        ('Sicilian 1. e4 c5 2. Nf3 + blitz + 2000+, top rated', key_after('e4 c5 Nf3'),
         'timeClass=blitz&ratingMin=2000', 'rating'),
        ('Italian (5 plies) + bullet, newest', key_after('e4 e5 Nf3 Nc6 Bc4'), 'timeClass=bullet', 'newest'),
        ('QGD by transposition (6 plies) + rapid, top rated', key_after('d4 Nf6 c4 e6 Nf3 d5'), 'timeClass=rapid', 'rating'),
        ('Najdorf (10 plies), newest', key_after('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6'), '', 'newest'),
        ('after 1. e4 + player maia1, newest', key_after('e4'), 'player=maia1', 'newest'),
        ('real game, position after 16 plies, newest', keys[16], '', 'newest'),
        ('real game, position after 40 plies, newest', keys[40], '', 'newest'),
        ('real game, final position, newest', position_key(board), '', 'newest'),
        ('position never reached (h4 a5 h5 a4 h6 a3 hxg7 axb2), newest', key_after('h4 a5 h5 a4 h6 a3 hxg7 axb2'),
         '', 'newest'),
    ]


def run_cases(db, conn, smoke):
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    game, todo = cases(conn, db)
    out = {'fixed_game': game, 'cases': []}
    for label, key, extra, sort in (todo[1:3] if smoke else todo):
        ref = reference(conn, db, Search(conn, db, 'B', key, extra, sort), mongo_ids=not label.startswith('start'))
        row = {'case': label, 'key': key, 'reference': {k: ref[k] for k in ('mongo_ids', 'final_only', 'total')}}
        for design in ('B', 'C'):
            s = Search(conn, db, design, key, extra, sort)
            r = {}
            try:
                m, n = mtb.measure(lambda: s.count(True))
                r['live_count'] = mtb.entry(m, n, {'n': n})
                m, n = mtb.measure(lambda: s.count(False))
                r['exact_total'] = mtb.entry(m, n, {'n': n})
                m, res = mtb.measure(s.page)
                r['page'] = mtb.entry(m, res, {'ids': res[0], 'method': res[1]} if res != 'timeout' else None)
                r['plans'] = {'exact_total': mtb.explained(conn, lambda: s.count(False)), 'page': mtb.explained(conn, s.page)}
            except RuntimeError as error:
                r['error'] = str(error)
            r['agree'] = {'total': r.get('exact_total', {}).get('n') == ref['total'],
                          'page': r.get('page', {}).get('ids') == ref['page1']}
            row[design] = r
        s = Search(conn, db, 'A', key, extra, sort)
        t, ids = mtb.timed(s.a_decide)
        a = {'decide': {'ms': round(t, 1), 'handoff_ids': None if ids is None else len(ids)}}
        m, (n, st) = mtb.measure(lambda: s.a_count(ids, True))
        a['live_count'] = dict(m, n=n, status=st)
        m, (n, st) = mtb.measure(lambda: s.a_count(ids, False))
        a['exact_total'] = dict(m, n=n, status=st)
        m, (page, st) = mtb.measure(lambda: s.a_page(ids))
        a['page'] = dict(m, ids=page, status=st)
        a['agree'] = {'total': n == ref['total'], 'page': page == ref['page1']}
        row['A'] = a
        brief = {d: {k: (v['ms'], v.get('n'), v.get('method') or v.get('status')) for k, v in row[d].items()
                     if isinstance(v, dict) and 'ms' in v} for d in ('A', 'B', 'C')}
        print(label, row['reference'], brief, {d: row[d].get('agree') for d in 'ABC'},
              {d: row[d].get('error') for d in 'BC' if row[d].get('error')}, flush=True)
        out['cases'].append(row)
    conn.execute('RESET statement_timeout')
    return out


def main():
    smoke = len(sys.argv) > 1 and sys.argv[1] == 'smoke'
    db = mfb.MongoClient(mfb.os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        mfb.os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    dsn = mfb.os.environ['CHESSMASTER_PG_DSN']
    results = {'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
               'dataset': '1M demo dataset (local chessmaster)', 'early_plies': EARLY,
               'hash': 'blake2b 64-bit of the stored position key'}
    mtb.OUT = OUT
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        try:
            results['build'] = build(db, conn, dsn, limit=5000 if smoke else None)
            t, _ = mtb.timed(lambda: db.game_moves.create_index(
                [('moves.position_before', 1), ('moves.ply', 1)], name=PLY_INDEX))
            stats = db.command('collStats', 'game_moves')['indexSizes']
            results['mongo_ply_index'] = {'build_s': round(t / 1000, 1), 'bytes': stats.get(PLY_INDEX),
                                          'position_before_lookup_bytes': stats.get('position_before_lookup')}
            print('mongo index', results['mongo_ply_index'], flush=True)
            if not smoke:
                mtb.save(results)
            results['searches'] = run_cases(db, conn, smoke)
            if not smoke:
                mtb.save(results)
        finally:
            conn.execute('RESET statement_timeout')
            conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
            if PLY_INDEX in db.game_moves.index_information():
                db.game_moves.drop_index(PLY_INDEX)
    print('saved' if not smoke else 'smoke ok')


if __name__ == '__main__':
    main()
