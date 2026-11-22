import argparse
import getpass
import json
import sys
import time
from datetime import datetime, timezone

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from explorer_cells import EARLY_PLIES, HEAD, SCOPE, add_game, documents, final_key, reached, time_class
from import_lichess import positive
from move_tokens import position_hash

# Rebuilds MongoDB explorer_buckets (migration 003) from all ready games: positions reached by at least
# --threshold games get precomputed counts; the explorer answers rarer positions live. Run after bulk imports,
# while no uploads are being made. Builds into a new collection and renames it over the old one.
TARGET = 'explorer_buckets'
INSERT_BATCH = 50

HEADS_SQL = """
SELECT h, count(*) FROM game_positions gp JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready',
       unnest(gp.hashes) h
GROUP BY h HAVING count(*) >= %s
"""
META_SQL = """
SELECT g.game_id, g.result, tc.base_seconds, tc.increment_seconds, w.rating + b.rating, g.analysis_available
FROM games g
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
JOIN game_player b ON b.game_id = g.game_id AND b.color = 'black'
WHERE g.import_state = 'ready'
"""
MOVES_PIPELINE = [
    {'$project': {'initial_fen': 1, 'early': {'$slice': ['$moves', EARLY_PLIES]}, 'last': {'$arrayElemAt': ['$moves', -1]}}},
    {'$project': {'initial_fen': 1, 'early.position_before': 1, 'early.uci': 1,
                  'last.position_before': 1, 'last.uci': 1}},
]


class BuildError(ValueError):
    pass


def build(conn, mongo, threshold=1000, target=TARGET, log=print):
    # conn: a psycopg connection inside a transaction (tuple rows), so both reads share one snapshot
    started = time.monotonic()
    # Common positions, counted exactly from game_positions (the same position set a game contributes here)
    conn.execute("SET LOCAL work_mem = '256MB'")
    heads = dict(conn.execute(HEADS_SQL, (threshold,)).fetchall())
    meta = {}
    with conn.cursor(name='explorer_meta') as cur:
        cur.itersize = 50000
        for game_id, result, base, increment, rating_sum, analysed in cur.execute(META_SQL):
            meta[game_id] = (result, time_class(base, increment), rating_sum, analysed)
    log(json.dumps({'heads': len(heads), 'ready_games': len(meta), 'seconds': round(time.monotonic() - started)}))

    acc, keys, seen = {}, {}, 0
    for doc in mongo.game_moves.aggregate(MOVES_PIPELINE, batchSize=5000, allowDiskUse=True):
        game = meta.get(doc['_id'])
        if game is None:
            continue
        seen += 1
        early = [(m['position_before'], m['uci']) for m in doc.get('early', [])]
        positions = reached(early, final_key(doc['initial_fen'], doc.get('last')))
        keep = set()
        for key in positions:
            h = position_hash(key)
            if h in heads:
                keep.add(key)
                keys[h] = key
        add_game(acc, positions, game, keep=keep)
    if seen != len(meta):
        raise BuildError(f'{len(meta) - seen} ready games have no game_moves document')
    if len(keys) != len(heads):
        raise BuildError(f'{len(heads) - len(keys)} common positions were not found in game_moves')

    # Each precomputed position's own count must equal its game_positions count
    totals = {}
    for (p, _), cells in acc.items():
        for (m, *_), counts in cells.items():
            if m is None:
                totals[p] = totals.get(p, 0) + counts[0]
    bad = [key for h, key in keys.items() if totals.get(key) != heads[h]]
    if bad or totals.get(SCOPE, 0) != len(meta):
        raise BuildError(f'Counts disagree with PostgreSQL for {len(bad)} positions')

    built_at = datetime.now(timezone.utc)
    docs = documents(acc)
    docs += [{'_id': {'p': key, 'b': HEAD}, 'games': heads[h], 'built_at': built_at} for h, key in keys.items()]
    docs.append({'_id': {'p': SCOPE, 'b': HEAD}, 'games': len(meta), 'built_at': built_at})

    # Same validator as the target collection from migration 003
    info = mongo.list_collections(filter={'name': target})
    options = next(iter(info), None)
    if options is None:
        raise BuildError(f'Apply MongoDB migrations 003 and 004 first ({target} is missing)')
    staging = mongo[target + '_build']
    staging.drop()
    mongo.create_collection(staging.name, validator=options['options'].get('validator'),
                            validationLevel='strict', validationAction='error', collation={'locale': 'simple'})
    for i in range(0, len(docs), INSERT_BATCH):
        staging.insert_many(docs[i:i + INSERT_BATCH], ordered=False)
    staging.rename(target, dropTarget=True)
    # Count changes recorded before this build's snapshot are now part of the rebuilt counts: remove them so
    # they are not applied a second time. Rows committed after the snapshot are invisible here and stay.
    if conn.execute("SELECT to_regclass('explorer_pending')").fetchone()[0] is not None:
        conn.execute('DELETE FROM explorer_pending')
    summary = {'positions': len(keys), 'documents': len(docs), 'ready_games': len(meta),
               'seconds': round(time.monotonic() - started)}
    log(json.dumps(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description='Rebuild MongoDB explorer_buckets from the ready games')
    parser.add_argument('--threshold', type=positive, default=1000, help='Games a position needs to be precomputed')
    parser.add_argument('--pg-dsn', default='host=localhost port=5432 dbname=chessmaster user=chessmaster_app')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    parser.add_argument('--password-prompt', action='store_true')
    args = parser.parse_args()
    options = conninfo_to_dict(args.pg_dsn)
    if 'password' in options:
        parser.error('Do not put passwords in command arguments')
    if args.password_prompt:
        options['password'] = getpass.getpass('PostgreSQL password: ')
    try:
        with psycopg.connect(**options, connect_timeout=10, autocommit=True) as conn, \
                MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
            if conn.execute('SELECT current_database()').fetchone()[0] != args.mongo_db:
                raise BuildError('PostgreSQL and MongoDB database names must match')
            with conn.transaction():
                # One snapshot for the head counts and the metadata
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                build(conn, client[args.mongo_db], args.threshold)
    except PyMongoError as error:
        print(f'Explorer build stopped (MongoDB): {error}. Check that migrations 003 and 004 are applied.',
              file=sys.stderr)
        sys.exit(1)
    except (BuildError, psycopg.Error) as error:
        print(f'Explorer build stopped: {error}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
