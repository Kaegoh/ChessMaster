# Upgrade game_moves documents from schema_version 1 to 2 by adding endgame (MongoDB migration 006).
# Online and resumable: it only ever selects version 1 documents, through the partial index schema_v1_pending,
# so it can run while the site is up, be stopped at any point and be run again; a finished database is a no-op.
# Each document is upgraded by one atomic update guarded by schema_version: 1, so a document is never half
# upgraded, a deleted game is not brought back and nothing is written twice.
#
# Per document it reads only initial_fen and the last move; the final position is that move applied to its
# stored position_before (endgames.final_board), not a replay of the game. --verify checks that shortcut
# against a full replay on a random sample first and stops on any difference.
#
# Writes: the documents of a batch are grouped by their endgame value and each group is one update
# ({_id: {$in: ids}, schema_version: 1} -> $set), sent together as one unordered bulk_write. About six in ten
# games have endgame null, so a batch of 1,000 is some 250 statements instead of 1,000.
# Progress is printed as JSON lines; the last line is the completeness check (version_1 must be 0).
import argparse
import json
import sys
import time
from multiprocessing import Pool

import chess
from pymongo import MongoClient, UpdateMany

import endgames

PENDING_INDEX = 'schema_v1_pending'
ENDGAME_INDEX = 'endgame_family_type'
CARD = {'initial_fen': 1, 'moves': {'$slice': -1}}
_client = None


def collection(uri, name):
    # One client per process
    global _client
    if _client is None:
        _client = MongoClient(uri, serverSelectionTimeoutMS=10000)
    return _client[name].game_moves


def upgrade_batch(moves, docs):
    # docs: version 1 documents with initial_fen and the last move. Returns (documents upgraded, with endgame)
    groups = {}
    for doc in docs:
        last = doc['moves'][-1] if doc.get('moves') else None
        value = endgames.game_endgame(doc['initial_fen'], last)
        # The family is part of the key: equal material can be two families (bishops on like or unlike squares)
        key = (value['family'], value['white'], value['black']) if value else None
        groups.setdefault(key, (value, []))[1].append(doc['_id'])
    if not groups:
        return 0, 0
    result = moves.bulk_write([
        UpdateMany({'_id': {'$in': ids}, 'schema_version': 1},
                   {'$set': {'schema_version': endgames.SCHEMA_VERSION, 'endgame': value}})
        for value, ids in groups.values()], ordered=False)
    labelled = sum(len(ids) for value, ids in groups.values() if value is not None)
    return result.modified_count, labelled


def upgrade_range(task):
    # Version 1 documents with low <= _id < high (None: unbounded), in _id order, a batch at a time
    uri, name, low, high, batch = task
    moves = collection(uri, name)
    upgraded = labelled = 0
    bounds = {} if low is None else {'$gte': low}
    if high is not None:
        bounds['$lt'] = high
    while True:
        query = {'schema_version': 1}
        if bounds:
            query['_id'] = bounds
        docs = list(moves.find(query, CARD, hint=PENDING_INDEX).sort('_id', 1).limit(batch))
        if not docs:
            return upgraded, labelled
        done, with_endgame = upgrade_batch(moves, docs)
        upgraded += done
        labelled += with_endgame
        bounds.pop('$gte', None)
        bounds['$gt'] = docs[-1]['_id']


def id_ranges(moves, parts):
    # _id ranges holding about equal numbers of version 1 documents, read from the pending index.
    # The first has no lower bound and the last no upper bound, so documents added meanwhile are covered
    buckets = moves.aggregate(
        [{'$match': {'schema_version': 1}}, {'$bucketAuto': {'groupBy': '$_id', 'buckets': parts}}],
        hint=PENDING_INDEX, allowDiskUse=True)
    starts = [bucket['_id']['min'] for bucket in buckets][1:]
    return list(zip([None] + starts, starts + [None]))


def verify(moves, size):
    # Final position from the last move alone against a full replay with python-chess, on a random sample
    checked = differences = 0
    for doc in moves.aggregate([{'$sample': {'size': size}},
                                {'$project': {'initial_fen': 1, 'moves.uci': 1, 'moves.position_before': 1}}]):
        board = chess.Board(doc['initial_fen'])
        for move in doc['moves']:
            board.push(chess.Move.from_uci(move['uci']))
        last = doc['moves'][-1] if doc['moves'] else None
        short = endgames.final_board(doc['initial_fen'], last)
        same = short.board_fen() == board.board_fen() and endgames.classify(short) == endgames.classify(board)
        checked += 1
        differences += not same
    return checked, differences


def audit_range(task):
    # Read only: version 2 documents in an _id range whose stored endgame differs from the recomputed one
    uri, name, low, high = task
    bounds = {} if low is None else {'$gte': low}
    if high is not None:
        bounds['$lt'] = high
    query = {'schema_version': endgames.SCHEMA_VERSION}
    if bounds:
        query['_id'] = bounds
    checked, wrong = 0, []
    for doc in collection(uri, name).find(query, dict(CARD, endgame=1)):
        last = doc['moves'][-1] if doc.get('moves') else None
        checked += 1
        if doc.get('endgame', 'missing') != endgames.game_endgame(doc['initial_fen'], last):
            wrong.append(doc['_id'])
    return checked, wrong


def audit(moves, uri, name, workers):
    parts = [bucket['_id']['min'] for bucket in moves.aggregate(
        [{'$bucketAuto': {'groupBy': '$_id', 'buckets': workers * 4}}], hint='_id_', allowDiskUse=True)][1:]
    tasks = [(uri, name, low, high) for low, high in zip([None] + parts, parts + [None])]
    checked, wrong = 0, []
    with Pool(min(workers, len(tasks))) as pool:
        for count, ids in pool.imap_unordered(audit_range, tasks):
            checked += count
            wrong += ids
    return {'audited_version_2': checked, 'stored_differs_from_recomputed': len(wrong), 'examples': sorted(wrong)[:10]}


def state(moves):
    # Counts by version. version_1 comes from the pending index and with_endgame from the endgame index;
    # the total is a count over the _id index, so none of them reads a document
    pending = moves.count_documents({'schema_version': 1}, hint=PENDING_INDEX)
    total = moves.count_documents({}, hint='_id_')
    # {$gte: ''} (any string) is counted from the index keys; {$exists: true} would fetch every document
    labelled = moves.count_documents({'endgame.family': {'$gte': ''}}, hint=ENDGAME_INDEX)
    return {'documents': total, 'version_1': pending, 'version_2': total - pending, 'with_endgame': labelled,
            'endgame_null': total - pending - labelled}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('Must be positive')
    return number


def main():
    parser = argparse.ArgumentParser(description='Add endgame to game_moves documents (schema_version 1 to 2)')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    parser.add_argument('--workers', type=positive, default=8)
    parser.add_argument('--batch', type=positive, default=1000)
    parser.add_argument('--verify', type=int, default=2000,
                        help='Games to check against a full replay before writing (0 to skip)')
    parser.add_argument('--check-only', action='store_true', help='Only report the counts by version')
    parser.add_argument('--audit', action='store_true',
                        help='Read only: recompute the endgame of every version 2 document and compare it with the '
                             'stored value (about 25 s on 1M games)')
    parser.add_argument('--max-ranges', type=positive, default=None,
                        help='Stop after this many _id ranges (to try a partial run)')
    args = parser.parse_args()
    started = time.perf_counter()
    moves = collection(args.mongo_uri, args.mongo_db)
    names = {index['name'] for index in moves.list_indexes()}
    if not {PENDING_INDEX, ENDGAME_INDEX} <= names:
        raise ValueError('Apply database/mongodb/migrations/006_endgame_types.js first')
    before = state(moves)
    print(json.dumps({'database': args.mongo_db, **before}), flush=True)
    if args.audit:
        report = audit(moves, args.mongo_uri, args.mongo_db, args.workers)
        print(json.dumps(dict(report, seconds=round(time.perf_counter() - started, 1))), flush=True)
        sys.exit(1 if report['stored_differs_from_recomputed'] else 0)
    upgraded = labelled = 0
    if not args.check_only and before['version_1']:
        if args.verify > 0:
            checked, differences = verify(moves, args.verify)
            print(json.dumps({'verified_against_full_replay': checked, 'differences': differences}), flush=True)
            if differences:
                raise ValueError('The final position from the last move differs from a full replay')
        # Many small ranges: workers stay busy to the end and progress is reported per range
        parts = max(args.workers, min(args.workers * 16, before['version_1'] // args.batch + 1))
        tasks = [(args.mongo_uri, args.mongo_db, low, high, args.batch) for low, high in id_ranges(moves, parts)]
        if args.max_ranges:
            tasks = tasks[:args.max_ranges]
        reported = time.perf_counter()
        with Pool(min(args.workers, len(tasks))) as pool:
            for done, with_endgame in pool.imap_unordered(upgrade_range, tasks):
                upgraded += done
                labelled += with_endgame
                if time.perf_counter() - reported >= 5:
                    reported = time.perf_counter()
                    print(json.dumps({'upgraded': upgraded, 'with_endgame': labelled,
                                      'seconds': round(reported - started)}), flush=True)
    after = state(moves)
    print(json.dumps({'upgraded': upgraded, **after, 'complete': after['version_1'] == 0,
                      'seconds': round(time.perf_counter() - started, 1)}), flush=True)
    if after['version_1'] and not args.check_only:
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        detail = str(error) if isinstance(error, ValueError) else 'Check that MongoDB is running and migration 006 is applied'
        print(f'Backfill stopped: {type(error).__name__}: {detail}. Documents already upgraded are kept; '
              'run it again to continue.', file=sys.stderr)
        sys.exit(1)
