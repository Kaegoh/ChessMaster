import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import chess
from psycopg import Error as PsycopgError
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pymongo.errors import DuplicateKeyError, ExecutionTimeout, PyMongoError

from .chess_rules import speed_sql
from .db import Databases, pg_execute
from .errors import ApiError
from .moves import SUFFIX_RE, parse_fen_position, position_hash, position_key
from .search import RATING_LIMIT, TIME_CLASSES, _choices, _flag, _invalid, _rating, _single
from .timing import timed

# Shared counting rules with the builder in database/importer
IMPORTER_DIR = Path(__file__).resolve().parents[2] / 'database' / 'importer'
if str(IMPORTER_DIR) not in sys.path:
    sys.path.append(str(IMPORTER_DIR))
import explorer_cells as cells  # noqa: E402

log = logging.getLogger('chessmaster')

PARAMS = {'fen', 'timeClass', 'ratingMin', 'ratingMax', 'analysed'}
BANDS = range(cells.NO_BAND, 101)  # rating sums up to 20,200
LIVE_MS = 3000
LIVE_MAX = 50000
LATE_FROM = cells.EARLY_PLIES + 1  # positions before ply 22 onwards are not in the buckets
TOP = 8
MOVE_QUALITY = 'move_quality'
# Fewest analysed games behind an average cost that is shown, whatever threshold the builder was run with.
# Measured on the 1M set: the stored evaluations of one opening position hardly differ between games (the
# spread of one move's losses around its average is 0 for most moves and at most 2.3 win-chance points), so
# ten games already put the average within a point. Below ten it would be a handful of games, not an average
QUALITY_MIN_GAMES = 10
START_KEY = position_key(chess.Board())


@dataclass
class Query:
    key: str
    classes: list[str] | None
    sum_low: int | None
    sum_high: int | None
    analysed: bool | None


def parse(params) -> Query:
    unknown = set(params) - PARAMS
    if unknown:
        raise _invalid(f'Unknown parameter: {sorted(unknown)[0]}')
    fen = _single(params, 'fen')
    if fen is not None and len(fen) > 100:
        raise _invalid('fen: at most 100 characters')
    low, high = _rating(_single(params, 'ratingMin'), 'ratingMin'), _rating(_single(params, 'ratingMax'), 'ratingMax')
    if low is not None and high is not None and low > high:
        raise _invalid('ratingMin must not be above ratingMax')
    rated = low is not None or high is not None
    # Average of both ratings in range, written as exact bounds on the sum (the /games rule)
    return Query(key=parse_fen_position(fen) if fen else START_KEY,
                 classes=_choices(_single(params, 'timeClass'), 'timeClass', TIME_CLASSES),
                 sum_low=2 * (low or 0) if rated else None,
                 sum_high=2 * (high if high is not None else RATING_LIMIT) if rated else None,
                 analysed=_flag(_single(params, 'analysed'), 'analysed'))


# Tallies: {next move or None: [games, white, draws, black]}

def _bucket_tallies(mongo, q: Query, positions: list[str]) -> dict[str, dict]:
    # One aggregation over explorer_buckets: whole bands read their sums, the partly covered edge bands
    # filter their cells by the exact rating sum
    if q.sum_low is None:
        bands, partial = list(BANDS), []
    else:
        bands = [b for b in BANDS if b >= 0 and b * cells.BAND_WIDTH <= q.sum_high
                 and (b + 1) * cells.BAND_WIDTH - 1 >= q.sum_low]
        partial = [b for b in bands if b * cells.BAND_WIDTH < q.sum_low or (b + 1) * cells.BAND_WIDTH - 1 > q.sum_high]
    def values(field):
        return {'$map': {'input': {'$objectToArray': '$' + field}, 'as': 'e', 'in': '$$e.v'}}
    rows = {'$cond': [{'$in': ['$_id.b', partial]},
                      {'$filter': {'input': values('cells'), 'as': 'c', 'cond': {'$and': [
                          {'$gte': ['$$c.r', q.sum_low]}, {'$lte': ['$$c.r', q.sum_high]}]}}},
                      values('sums')]} if partial else values('sums')
    match = {}
    if q.classes:
        match['row.t'] = {'$in': q.classes}
    if q.analysed is not None:
        match['row.a'] = q.analysed
    pipeline = [
        {'$match': {'_id': {'$in': [{'p': p, 'b': b} for p in positions for b in bands]}}},
        {'$project': {'row': rows}},
        {'$unwind': '$row'},
        *([{'$match': match}] if match else []),
        {'$group': {'_id': {'p': '$_id.p', 'm': '$row.m'}, 'n': {'$sum': '$row.n'}, 'w': {'$sum': '$row.w'},
                    'd': {'$sum': '$row.d'}, 'l': {'$sum': '$row.l'}}},
        {'$match': {'n': {'$gt': 0}}},
    ]
    out = {p: {} for p in positions}
    with timed('mongo'):
        for row in mongo.explorer_buckets.aggregate(pipeline):
            out[row['_id']['p']][row['_id']['m']] = [row['n'], row['w'], row['d'], row['l']]
    return out


def _filter_sql(q: Query) -> tuple[str, dict]:
    # Conditions on games g matching the explorer filters, the same rules as the buckets
    conds, params = ["g.import_state = 'ready'"], {}
    if q.classes:
        conds.append(f'{speed_sql("tc")} = ANY(%(classes)s)')
        params['classes'] = q.classes
    if q.sum_low is not None:
        conds.append("EXISTS (SELECT 1 FROM game_player rw JOIN game_player rb ON rb.game_id = rw.game_id"
                     " AND rb.color = 'black' WHERE rw.game_id = g.game_id AND rw.color = 'white'"
                     ' AND rw.rating + rb.rating BETWEEN %(sum_low)s AND %(sum_high)s)')
        params.update(sum_low=q.sum_low, sum_high=q.sum_high)
    if q.analysed is not None:
        conds.append('g.analysis_available = %(analysed)s')
        params['analysed'] = q.analysed
    return ' AND '.join(conds), params


TALLY = ("count(*) AS n, count(*) FILTER (WHERE g.result = '1-0') AS w,"
         " count(*) FILTER (WHERE g.result = '1/2-1/2') AS d, count(*) FILTER (WHERE g.result = '0-1') AS l")


def _sql_tallies(conn, q: Query, reach: list[str], pairs: list[tuple[str, str]]) -> dict:
    # Live tally: games reaching the position once each, and each game once per next move
    where, params = _filter_sql(q)
    rows = pg_execute(conn, f"""
        WITH ok AS MATERIALIZED (
            SELECT g.game_id, g.result FROM games g LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
            WHERE g.game_id = ANY(%(reach)s::text[]) AND {where}),
        moves AS (SELECT DISTINCT game_id, uci FROM unnest(%(pg)s::text[], %(pu)s::text[]) AS m(game_id, uci))
        SELECT NULL AS uci, {TALLY} FROM ok g
        UNION ALL
        SELECT m.uci, {TALLY} FROM ok g JOIN moves m ON m.game_id = g.game_id GROUP BY m.uci
    """, dict(params, reach=reach, pg=[p[0] for p in pairs], pu=[p[1] for p in pairs])).fetchall()
    return {r['uci']: [r['n'], r['w'], r['d'], r['l']] for r in rows}


def _merge(into: dict, extra: dict) -> None:
    for m, counts in extra.items():
        total = into.setdefault(m, [0, 0, 0, 0])
        for i, value in enumerate(counts):
            total[i] += value


def _live_moves(mongo, key: str, late_only: bool) -> dict[str, list[str]]:
    # {game id: next moves from the position}; late_only: occurrences from ply 22, which buckets do not hold
    cond = {'$eq': ['$$m.position_before', key]}
    match = {'moves.position_before': key}
    if late_only:
        cond = {'$and': [cond, {'$gte': ['$$m.ply', LATE_FROM]}]}
        match = {'moves': {'$elemMatch': {'position_before': key, 'ply': {'$gte': LATE_FROM}}}}
    pipeline = [{'$match': match}, {'$project': {'u': {'$map': {
        'input': {'$filter': {'input': '$moves', 'as': 'm', 'cond': cond}}, 'as': 'm', 'in': '$$m.uci'}}}}]
    found = {}
    try:
        with timed('mongo'):
            for doc in mongo.game_moves.aggregate(pipeline, hint='position_ply_lookup', maxTimeMS=LIVE_MS):
                found[doc['_id']] = doc['u']
                if len(found) > LIVE_MAX:
                    break
    except ExecutionTimeout:
        found = None
    if found is None or len(found) > LIVE_MAX:
        raise ApiError(503, 'query_timeout', 'Too many games reach this position to count them live within 3 seconds.')
    return found


def _late_extra(db: Databases, conn, q: Query, key: str) -> tuple[dict, list[str]]:
    # Games reaching a precomputed position after ply 21 add what the buckets did not count for them
    late = _live_moves(db.mongo, key, late_only=True)
    if not late:
        return {}, []
    with timed('mongo'):
        docs = {d['_id']: d for d in db.mongo.game_moves.find(
            {'_id': {'$in': list(late)}}, {'initial_fen': 1, 'moves.position_before': 1, 'moves.uci': 1})}
    reach, pairs = [], []
    for game_id, ucis in late.items():
        if game_id not in docs:
            continue  # deleted meanwhile
        moves = docs[game_id]['moves']
        early = cells.reached([(m['position_before'], m['uci']) for m in moves],
                              cells.final_key(docs[game_id]['initial_fen'], moves[-1] if moves else None))
        counted = early.get(key)
        if counted is None:
            reach.append(game_id)
        pairs += [(game_id, u) for u in set(ucis) - (counted or set())]
    # Move rows only for games already counted at this position
    tallies = _sql_tallies(conn, q, reach, [])
    if pairs:
        moved = _sql_tallies(conn, q, sorted({g for g, _ in pairs}), pairs)
        moved.pop(None, None)
        _merge(tallies, moved)
    if not reach:
        tallies.pop(None, None)
    return tallies, list(late)


def _top_games(conn, q: Query, key: str, ids: list[str] | None, extra: list[str]) -> list[str]:
    # Highest average rating first, among games reaching the position: walks game_rating_sums (migration 012)
    # from the top and stops after eight matches
    conds, params = ["g.import_state = 'ready'"], {'h': position_hash(key), 'ids': ids, 'extra': extra}
    if ids is not None:
        conds.append('g.game_id = ANY(%(ids)s::text[])')
    else:
        reach = 'EXISTS (SELECT 1 FROM game_positions gp WHERE gp.game_id = g.game_id AND gp.hashes @> ARRAY[%(h)s]::int8[])'
        conds.append(f'({reach} OR g.game_id = ANY(%(extra)s::text[]))' if extra else reach)
    if q.classes:
        conds.append(f'{speed_sql("tc")} = ANY(%(classes)s)')
        params['classes'] = q.classes
    if q.sum_low is not None:
        conds.append('r.rating_sum BETWEEN %(sum_low)s AND %(sum_high)s')
        params.update(sum_low=q.sum_low, sum_high=q.sum_high)
    if q.analysed is not None:
        conds.append('g.analysis_available = %(analysed)s')
        params['analysed'] = q.analysed
    rows = pg_execute(conn, f"""
        SELECT g.game_id FROM game_rating_sums r
        JOIN games g ON g.game_id = r.game_id
        LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
        WHERE {' AND '.join(conds)}
        ORDER BY r.rating_sum DESC NULLS LAST, r.game_id LIMIT {TOP}
    """, params).fetchall()
    return [r['game_id'] for r in rows]


def _scope_sql(conn, q: Query) -> int:
    where, params = _filter_sql(q)
    return pg_execute(conn, f'SELECT count(*) AS n FROM games g LEFT JOIN time_control tc'
                            f' ON tc.time_control_id = g.time_control_id WHERE {where}', params).fetchone()['n']


def _heads(mongo, keys: list[str]) -> set[str]:
    with timed('mongo'):
        return {d['_id']['p'] for d in mongo.explorer_buckets.find(
            {'_id': {'$in': [{'p': k, 'b': cells.HEAD} for k in keys]}}, {'_id': 1})}


def tally(db: Databases, conn, q: Query, live: bool = False) -> dict:
    # Counts for the response: precomputed when the position has a head document, otherwise live
    # (live=True skips the buckets, so tests can check both paths agree)
    heads = set() if live else _heads(db.mongo, [cells.SCOPE, q.key])
    precomputed = q.key in heads
    wanted = [cells.SCOPE] + ([q.key] if precomputed else [])
    buckets = _bucket_tallies(db.mongo, q, wanted) if cells.SCOPE in heads else {}
    scope = buckets[cells.SCOPE].get(None, [0])[0] if cells.SCOPE in heads else _scope_sql(conn, q)
    if precomputed:
        tallies = buckets[q.key]
        extra, late_ids = _late_extra(db, conn, q, q.key)
        _merge(tallies, extra)
        top = _top_games(conn, q, q.key, None, late_ids)
    else:
        live = _live_moves(db.mongo, q.key, late_only=False)
        # Games that end in the position have no next move: game_positions holds final positions
        ended = [r['game_id'] for r in pg_execute(
            conn, 'SELECT game_id FROM game_positions WHERE hashes @> ARRAY[%s]::int8[]', (position_hash(q.key),))]
        reach = sorted(set(live) | set(ended))
        tallies = _sql_tallies(conn, q, reach, [(g, u) for g, ucis in live.items() for u in set(ucis)])
        top = _top_games(conn, q, q.key, reach, [])
    return {'scope': scope, 'tallies': tallies, 'top': top, 'precomputed': precomputed}


def move_quality(mongo, key: str, tallies: dict) -> dict:
    # {uci: quality} for the listed moves of one position, from the derived collection move_quality (MongoDB
    # migration 005, database/importer/build_move_quality.py): one indexed read by _id. It covers every
    # engine-analysed game, whatever the explorer filters. A database without the collection, or with it
    # empty, gives no rows, and a failed read is not allowed to fail the explorer.
    ucis = [uci for uci, counts in tallies.items() if uci is not None and counts[0] > 0]
    if not ucis:
        return {}
    try:
        with timed('mongo'):
            docs = list(mongo[MOVE_QUALITY].find({'_id': {'$in': [{'p': key, 'm': uci} for uci in ucis]},
                                                  'games': {'$gte': QUALITY_MIN_GAMES}}))
    except PyMongoError:
        log.exception('Move quality could not be read; the explorer answers without it')
        return {}
    return {d['_id']['m']: {'games': d['games'], 'avgLoss': round(d['avg_loss'], 1),
                            'avgCpLoss': round(d['avg_cp_loss'], 1), 'inaccuracies': d['inaccuracies'],
                            'mistakes': d['mistakes'], 'blunders': d['blunders']} for d in docs}


def response(q: Query, result: dict, cards: dict, quality: dict | None = None) -> dict:
    board = chess.Board(q.key + ' 0 1')
    tallies = result['tallies']
    quality = quality or {}
    moves = []
    for uci, (n, w, d, l) in tallies.items():
        if uci is None or n == 0:
            continue
        moves.append({'san': SUFFIX_RE.sub('', board.san(chess.Move.from_uci(uci))), 'uci': uci,
                      'games': n, 'white': max(w, 0), 'draws': max(d, 0), 'black': max(l, 0),
                      'quality': quality.get(uci)})
    moves.sort(key=lambda m: (-m['games'], m['uci']))
    n, w, d, l = (max(v, 0) for v in tallies.get(None, [0, 0, 0, 0]))
    return {'scopeGames': result['scope'], 'position': {'games': n, 'white': w, 'draws': d, 'black': l},
            'opening': None, 'moves': moves, 'topGames': [cards[g] for g in result['top'] if g in cards]}


# Keeping the buckets current when games are added, edited or deleted

GAME_META = f"""
SELECT g.game_id, g.result, tc.base_seconds, tc.increment_seconds, w.rating + b.rating AS rating_sum,
       g.analysis_available
FROM games g
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
JOIN game_player b ON b.game_id = g.game_id AND b.color = 'black'
WHERE g.game_id = ANY(%(ids)s::text[])
"""


def game_deltas(mongo, conn, ids: list[str], sign: int, acc: dict | None = None,
                result: str | None = None) -> dict | None:
    # Signed bucket deltas for whole ready games, read from both databases; result overrides the stored result
    # (an edit). Works on any connection: rows are read through a dict cursor
    acc = {} if acc is None else acc
    if not ids:
        return acc
    with timed('pg'), conn.cursor(row_factory=dict_row) as cur:
        meta = {r['game_id']: r for r in cur.execute(GAME_META, {'ids': ids}).fetchall()}
    try:
        with timed('mongo'):
            docs = {d['_id']: d for d in mongo.game_moves.find(
                {'_id': {'$in': ids}}, {'initial_fen': 1, 'moves.position_before': 1, 'moves.uci': 1})}
        heads = _heads(mongo, [cells.SCOPE] + sorted(_all_positions(docs)))
    except PyMongoError:
        log.exception('Explorer counts could not be read from MongoDB')
        return None  # record() then refuses, so the game change is not made without its count change
    games = {}
    for game_id in ids:
        if game_id in meta and game_id in docs:
            moves = docs[game_id]['moves']
            games[game_id] = cells.reached([(m['position_before'], m['uci']) for m in moves],
                                           cells.final_key(docs[game_id]['initial_fen'], moves[-1] if moves else None))
    if cells.SCOPE not in heads:
        return acc  # buckets not built: nothing to keep current
    for game_id, positions in games.items():
        r = meta[game_id]
        cells.add_game(acc, positions, (result or r['result'], cells.time_class(r['base_seconds'], r['increment_seconds']),
                                        r['rating_sum'], r['analysis_available']), sign=sign, keep=heads)
    return acc


def _all_positions(docs: dict) -> set[str]:
    out = set()
    for doc in docs.values():
        moves = doc['moves']
        out |= set(cells.reached([(m['position_before'], m['uci']) for m in moves],
                                 cells.final_key(doc['initial_fen'], moves[-1] if moves else None)))
    return out


class CountsUnavailable(Exception):
    # MongoDB could not be read to work out a game's count change, so the game change must not go ahead
    pass


# Serialises applying: operations reach MongoDB in the order they were recorded
DRAIN_LOCK = 'explorer_pending'


def record(conn, game_id: str, reason: str, acc: dict | None) -> None:
    # Writes the count change of one game change into explorer_pending (migration 014), on the caller's
    # connection and inside its transaction, so the two commit or roll back together
    if acc is None:
        raise CountsUnavailable(game_id)
    updates = []
    for (p, b), deltas in acc.items():
        update = cells.update_doc(deltas)
        if update:
            updates.append({'p': p, 'b': b, 'inc': update['$inc'], 'set': update['$set']})
    if not updates:
        return  # buckets not built, or no precomputed position is involved
    with timed('pg'):
        conn.execute('INSERT INTO explorer_pending (game_id, reason, updates) VALUES (%s, %s, %s)',
                     (game_id, reason, Jsonb(updates)))


def _apply_operation(mongo, op_id: int, updates: list[dict]) -> None:
    # Applies one operation so that repeating it changes nothing. Each bucket takes the counts and the
    # operation id in a single document update, which MongoDB applies atomically; a bucket that already
    # lists the id is skipped. Only when every bucket has it are the ids removed again.
    ids = []
    for u in updates:
        bucket = {'p': u['p'], 'b': u['b']}
        ids.append(bucket)
        update = {'$inc': u['inc'], '$set': u['set'], '$addToSet': {'ops': op_id}}
        # Decrements apply only while no count would go below zero (buckets that never counted the game)
        guard = cells.decrement_guard(update)
        try:
            result = mongo.explorer_buckets.update_one({'_id': bucket, 'ops': {'$ne': op_id}, **guard}, update,
                                                       upsert=not guard)
        except DuplicateKeyError:
            continue  # the bucket exists and already has this operation
        if guard and result.matched_count == 0 and mongo.explorer_buckets.count_documents(
                {'_id': bucket, 'ops': op_id}, limit=1) == 0:
            log.warning('Explorer counts are stale for %s band %s; run database/importer/build_explorer.py',
                        u['p'], u['b'])
    mongo.explorer_buckets.update_many({'_id': {'$in': ids}, 'ops': op_id}, {'$pull': {'ops': op_id}})


def drain(db: Databases) -> int:
    # Applies every recorded count change, oldest first, and removes each once it is in MongoDB. Called after
    # every write and at start. A failure leaves the remaining rows for the next call, so the counts catch up
    # exactly instead of drifting; nothing is lost when the process stops between the two databases.
    done = 0
    try:
        with db.pg.connection(timeout=db.pg_wait_seconds) as conn, conn.transaction():
            with timed('pg'), conn.cursor(row_factory=tuple_row) as cur:
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (DRAIN_LOCK,))
                pending = cur.execute('SELECT op_id, updates FROM explorer_pending ORDER BY op_id').fetchall()
            for op_id, updates in pending:
                try:
                    with timed('mongo'):
                        _apply_operation(db.mongo, op_id, updates)
                except PyMongoError:
                    log.exception('Explorer counts not applied yet (operation %s); they are applied on the next'
                                  ' write or restart', op_id)
                    break  # later operations wait, so the order holds
                with timed('pg'):
                    conn.execute('DELETE FROM explorer_pending WHERE op_id = %s', (op_id,))
                done += 1
    except (PsycopgError, PoolTimeout):
        log.exception('Explorer count changes could not be read; they stay recorded and are applied later')
    return done
