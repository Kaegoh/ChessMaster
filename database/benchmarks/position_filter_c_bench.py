# Position filter design C, round 2: early plies 12 against 20, late condition only when late games exist
# Run from backend/ with backend/.venv:
#   .venv/bin/python ../database/benchmarks/position_filter_c_bench.py [smoke]
# Builds a scratch schema bench in the local chessmaster database and a temporary MongoDB index
# (moves.position_before, moves.ply); drops both at the end. No project table or index is changed.
import json
import sys
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_filter_bench as mfb  # noqa: E402  (loads backend .env and puts backend on the path)
import move_tokens_bench as mtb  # noqa: E402
import move_tokens_depth_bench as mdb  # noqa: E402,F401  (plan_brief with lossy blocks)
import position_filter_bench as pfb  # noqa: E402

import chess  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from pymongo.errors import ExecutionTimeout  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402

from app import search  # noqa: E402
from app.moves import position_key  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'position-filter-c.json'
VARIANTS = (12, 20)
PAGE = 8
GIN_MAX = 20_000
HANDOFF = 20_000
DECIDE_MS = 1000
PLY_INDEX = 'bench_position_ply'


def build(db, conn, dsn, limit=None):
    conn.execute('DROP SCHEMA IF EXISTS bench CASCADE')
    conn.execute('CREATE SCHEMA bench')
    for n in VARIANTS:
        conn.execute(f'CREATE TABLE bench.pos_early{n} (game_id text COLLATE "C" PRIMARY KEY'
                     ' REFERENCES public.games ON DELETE CASCADE, hashes int8[] NOT NULL)')
    conn.execute('CREATE TABLE bench.pos_final (game_id text COLLATE "C" PRIMARY KEY, hash int8 NOT NULL)')
    pipeline = [{'$project': {'f': '$initial_fen', 'p': '$moves.position_before',
                              'u': {'$arrayElemAt': ['$moves.uci', -1]}}}]
    if limit:
        pipeline.insert(0, {'$limit': limit})
    stats = {'games': 0}
    names = [f'early{n}' for n in VARIANTS] + ['final']
    conns = {name: psycopg.connect(dsn, autocommit=True) for name in names}
    started = time.perf_counter()
    try:
        with ExitStack() as stack:
            cp = {f'early{n}': stack.enter_context(conns[f'early{n}'].cursor().copy(
                f'COPY bench.pos_early{n} (game_id, hashes) FROM STDIN')) for n in VARIANTS}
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
                hashes = [pfb.pos_hash(k) for k in keys] + [pfb.pos_hash(final)]
                for n in VARIANTS:
                    cp[f'early{n}'].write_row((d['_id'], sorted(set(hashes[:n + 1]) | {hashes[-1]})))
                cp['final'].write_row((d['_id'], hashes[-1]))
                stats['games'] += 1
    finally:
        for c in conns.values():
            c.close()
    stats['pass_s'] = round(time.perf_counter() - started, 1)
    conn.execute('CREATE INDEX pos_final_hash ON bench.pos_final (hash)')
    conn.execute('VACUUM ANALYZE bench.pos_final')
    for n in VARIANTS:
        rel = f'bench.pos_early{n}'
        t, _ = mtb.timed(lambda: conn.execute(f'CREATE INDEX early{n}_gin ON {rel} USING gin (hashes)'))
        conn.execute(f'VACUUM ANALYZE {rel}')
        size = mtb.size(conn, rel)
        stats[f'early{n}'] = {'gin_build_s': round(t / 1000, 1), 'heap_bytes': size['h'], 'total_bytes': size['t'],
                              'gin_bytes': mtb.size(conn, f'bench.early{n}_gin')['t']}
    print('build', stats, flush=True)
    return stats


class SearchC:
    def __init__(self, conn, db, n, key, extra, sort):
        self.conn, self.db, self.n, self.key, self.sort = conn, db, n, key, sort
        self.h = pfb.pos_hash(key)
        self.table = f'bench.pos_early{n}'
        self.req = search.parse_page_request(QueryParams((extra + '&' if extra else '') + f'sort={sort}&limit={PAGE}'))
        self.base = search.build_where(conn, self.req.filters)

    def request(self, cursor):
        return search.PageRequest(self.req.filters, self.sort, PAGE, cursor)

    def late(self):
        # Games reaching the position only after ply n (the final position is stored in PostgreSQL)
        flt = {'moves': {'$elemMatch': {'position_before': self.key, 'ply': {'$gte': self.n + 2}}}}
        try:
            ids = [d['_id'] for d in self.db.game_moves.find(flt, {'_id': 1}, hint=PLY_INDEX,
                                                            max_time_ms=DECIDE_MS).limit(HANDOFF + 1)]
        except ExecutionTimeout:
            raise RuntimeError('late positions not collected within the decision time') from None
        if len(ids) > HANDOFF:
            raise RuntimeError('late positions too broad to hand over')
        return ids

    def where(self, late, gin):
        w = search.Where(list(self.base.parts), dict(self.base.params))
        if gin:
            cond = f'g.game_id = ANY(ARRAY(SELECT p.game_id FROM {self.table} p WHERE p.hashes @> ARRAY[%(ph)s::int8]))'
        else:
            cond = (f'EXISTS (SELECT 1 FROM {self.table} p WHERE p.game_id = g.game_id'
                    ' AND p.hashes @> ARRAY[%(ph)s::int8])')
        if late:
            # Only when some game reaches the position after ply n; otherwise the GIN bitmap stays usable
            w.add(f'({cond} OR g.game_id = ANY(%(late)s))', ph=self.h, late=late)
        else:
            w.add(cond, ph=self.h)
        return w

    def count(self, capped):
        late = self.late()
        return search.count_games(self.conn, self.where(late, False), capped), len(late)

    def page(self, cursor=None):
        late = self.late()
        n = self.conn.execute(f'SELECT count(*) AS n FROM (SELECT 1 FROM {self.table} WHERE hashes @> ARRAY[%s::int8]'
                              ' LIMIT %s) s', (self.h, GIN_MAX + 1)).fetchone()['n']
        gin = n + len(late) <= GIN_MAX
        return search.page_ids(self.conn, self.where(late, gin), self.request(cursor))[0], 'gin' if gin else 'planner'

    def late_ms(self):
        t, ids = mtb.timed(self.late)
        return round(t, 1), len(ids) if isinstance(ids, list) else ids


def reference(conn, db, label, key, extra, sort):
    s = SearchC(conn, db, VARIANTS[0], key, extra, sort)
    w = search.Where(list(s.base.parts), dict(s.base.params))
    if not label.startswith('start'):
        # Every game reaching the position: MongoDB (no time limit) plus final positions
        ids = {d['_id'] for d in db.game_moves.find({'moves.position_before': key}, {'_id': 1},
                                                   batch_size=10000, max_time_ms=600_000)}
        ids |= {r['game_id'] for r in conn.execute('SELECT game_id FROM bench.pos_final WHERE hash = %s',
                                                   (pfb.pos_hash(key),))}
        w.add('g.game_id = ANY(%(ref)s)', ref=sorted(ids))
    # The start position: every game passes through it, so the base filters alone define the answer
    conn.execute("SET statement_timeout = '300s'")
    total = search.count_games(conn, w, False)
    page1 = search.page_ids(conn, w, s.request(None))[0]
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    return {'total': total, 'page1': page1}


def run_cases(db, conn, smoke):
    conn.execute(f"SET statement_timeout = '{int(mtb.BUDGET_S * 1000)}ms'")
    real_doc = conn.execute(
        "SELECT g.game_id FROM games g JOIN game_move_tokens t USING (game_id) WHERE g.import_state = 'ready'"
        ' AND t.ply_count >= 45 ORDER BY g.played_at DESC, g.game_id DESC LIMIT 1').fetchone()['game_id']
    doc = db.game_moves.find_one({'_id': real_doc}, {'moves.position_before': 1, 'moves.uci': 1})
    keys = [m['position_before'] for m in doc['moves']]
    board = chess.Board(keys[-1] + ' 0 1')
    board.push(chess.Move.from_uci(doc['moves'][-1]['uci']))
    k = pfb.key_after
    todo = [
        ('start position, newest', k(''), '', 'newest'),
        ('after 1. e4, newest', k('e4'), '', 'newest'),
        ('Sicilian 1. e4 c5 2. Nf3 + blitz + 2000+, top rated', k('e4 c5 Nf3'), 'timeClass=blitz&ratingMin=2000', 'rating'),
        ('Italian (5 plies) + bullet, newest', k('e4 e5 Nf3 Nc6 Bc4'), 'timeClass=bullet', 'newest'),
        ('QGD by transposition (6 plies) + rapid, top rated', k('d4 Nf6 c4 e6 Nf3 d5'), 'timeClass=rapid', 'rating'),
        ('Najdorf (10 plies), newest', k('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6'), '', 'newest'),
        ('Najdorf English attack (14 plies), newest', k('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6'), '', 'newest'),
        ('Ruy Lopez closed (16 plies), newest', k('e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O'), '', 'newest'),
        ('after 1. e4 + player maia1, newest', k('e4'), 'player=maia1', 'newest'),
        ('real game, position after 16 plies, newest', keys[16], '', 'newest'),
        ('real game, position after 40 plies, newest', keys[40], '', 'newest'),
        ('real game, final position, newest', position_key(board), '', 'newest'),
        ('position never reached, newest', k('h4 a5 h5 a4 h6 a3 hxg7 axb2'), '', 'newest'),
    ]
    out = {'fixed_game': real_doc, 'cases': []}
    for label, key, extra, sort in (todo[1:3] if smoke else todo):
        ref = reference(conn, db, label, key, extra, sort)
        row = {'case': label, 'reference_total': ref['total']}
        for n in VARIANTS:
            s = SearchC(conn, db, n, key, extra, sort)
            r = {}
            try:
                r['late_lookup_ms'], r['late_games'] = s.late_ms()
                m, res = mtb.measure(lambda: s.count(True))
                r['live_count'] = mtb.entry(m, res, {'n': res[0]} if res != 'timeout' else None)
                m, res = mtb.measure(lambda: s.count(False))
                r['exact_total'] = mtb.entry(m, res, {'n': res[0]} if res != 'timeout' else None)
                m, res = mtb.measure(s.page)
                r['page'] = mtb.entry(m, res, {'ids': res[0], 'method': res[1]} if res != 'timeout' else None)
                r['plans'] = {'exact_total': mtb.explained(conn, lambda: s.count(False)), 'page': mtb.explained(conn, s.page)}
            except RuntimeError as error:
                r['error'] = str(error)
            r['agree'] = {'total': r.get('exact_total', {}).get('n') == ref['total'],
                          'page': r.get('page', {}).get('ids') == ref['page1']}
            row[f'N{n}'] = r
        print(label, ref['total'], {v: {k2: (row[v][k2]['ms'], row[v][k2].get('n'), row[v][k2].get('method'))
                                        if isinstance(row[v].get(k2), dict) and 'ms' in row[v][k2] else row[v].get(k2)
                                        for k2 in ('late_lookup_ms', 'late_games', 'live_count', 'exact_total', 'page',
                                                   'agree', 'error')} for v in (f'N{n}' for n in VARIANTS)}, flush=True)
        out['cases'].append(row)
    conn.execute('RESET statement_timeout')
    return out


def main():
    smoke = len(sys.argv) > 1 and sys.argv[1] == 'smoke'
    db = mfb.MongoClient(mfb.os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        mfb.os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    dsn = mfb.os.environ['CHESSMASTER_PG_DSN']
    results = {'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
               'dataset': '1M demo dataset (local chessmaster)', 'variants_early_plies': VARIANTS}
    mtb.OUT = OUT
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        try:
            results['build'] = build(db, conn, dsn, limit=5000 if smoke else None)
            t, _ = mtb.timed(lambda: db.game_moves.create_index(
                [('moves.position_before', 1), ('moves.ply', 1)], name=PLY_INDEX))
            results['mongo_ply_index'] = {'build_s': round(t / 1000, 1),
                                          'bytes': db.command('collStats', 'game_moves')['indexSizes'].get(PLY_INDEX)}
            print('mongo index', results['mongo_ply_index'], flush=True)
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
