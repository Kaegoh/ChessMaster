# Fill game_move_tokens (006), game_positions (007) and game_endings (009) for ready games without a row
# Streams MongoDB game_moves in bounded batches; safe to rerun. Ends with the completeness check.
import argparse
import getpass
import json
import sys
import time

import chess
import psycopg
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient

from move_tokens import game_positions, game_tokens

BATCH = 2000


# Table: (columns, GIN index whose pending list is merged after the fill)
TABLES = {
    'game_move_tokens': ('(game_id, ply_count, tokens)', 'game_move_tokens_search'),
    'game_positions': ('(game_id, hashes)', 'game_positions_search'),
    'game_endings': ('(game_id, ends_in_mate)', None),
}


def missing_ids(conn, table):
    # Ready games without a row in table, in batches by game_id
    last = ''
    while True:
        rows = conn.execute(
            "SELECT g.game_id FROM games g WHERE g.import_state = 'ready' AND g.game_id > %s"
            f' AND NOT EXISTS (SELECT 1 FROM {table} m WHERE m.game_id = g.game_id)'
            ' ORDER BY g.game_id LIMIT %s', (last, BATCH)).fetchall()
        if not rows:
            return
        last = rows[-1][0]
        yield [row[0] for row in rows]


def search_row(table, doc, counts):
    # Same values as the importers write (import_lichess.prepare)
    ucis = [m['uci'] for m in doc['moves']]
    if table == 'game_move_tokens':
        tokens = game_tokens(doc['initial_fen'], ucis)
        counts['nonstandard_start'] += tokens is None
        return len(ucis), tokens
    # Final position: the stored position before the last move plus that move, or the start without moves
    keys = [m['position_before'] for m in doc['moves']]
    if keys:
        board = chess.Board(keys[-1] + ' 0 1')
        board.push(chess.Move.from_uci(ucis[-1]))
    else:
        board = chess.Board(doc['initial_fen'])
    if table == 'game_endings':
        return (board.is_checkmate(),)
    final_key = ' '.join(board.fen(en_passant='legal').split()[:4])
    return (game_positions(keys, final_key),)


def main():
    parser = argparse.ArgumentParser(description='Backfill the search tables from MongoDB game_moves')
    parser.add_argument('--pg-dsn', default='host=localhost port=5432 dbname=chessmaster user=chessmaster_app')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    parser.add_argument('--password-prompt', action='store_true')
    parser.add_argument('--check-only', action='store_true', help='Only report ready games without a row')
    args = parser.parse_args()
    options = conninfo_to_dict(args.pg_dsn)
    if 'password' in options:
        parser.error('Do not put passwords in command arguments')
    if args.password_prompt:
        options['password'] = getpass.getpass('PostgreSQL password: ')
    options['connect_timeout'] = 10
    counts = {**{table: 0 for table in TABLES}, 'nonstandard_start': 0, 'missing_documents': 0}
    started = time.perf_counter()
    with psycopg.connect(**options, autocommit=True) as conn, \
            MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
        if conn.execute('SELECT current_database()').fetchone()[0] != args.mongo_db:
            raise ValueError('PostgreSQL and MongoDB database names must match')
        conn.execute('SET search_path = public, pg_catalog')
        moves = client[args.mongo_db].game_moves
        if not args.check_only:
            for table in TABLES:
                for ids in missing_ids(conn, table):
                    projection = {'initial_fen': 1, 'moves.uci': 1, 'moves.position_before': 1}
                    if table == 'game_endings':
                        # Only the last move is needed
                        projection = {'initial_fen': 1, 'moves': {'$slice': -1}}
                    docs = {d['_id']: d for d in moves.find({'_id': {'$in': ids}}, projection)}
                    rows = []
                    for game_id in ids:
                        doc = docs.get(game_id)
                        if doc is None:
                            counts['missing_documents'] += 1
                            continue
                        rows.append((game_id, search_row(table, doc, counts)))
                    columns = TABLES[table][0]
                    with conn.transaction(), conn.cursor().copy(f'COPY {table} {columns} FROM STDIN') as copy:
                        for game_id, values in rows:
                            copy.write_row((game_id, *values))
                    counts[table] += len(rows)
                    if counts[table] % 100000 < BATCH:
                        print(json.dumps(dict(counts, seconds=round(time.perf_counter() - started))), flush=True)
        for table, (_, index) in TABLES.items():
            if index:
                # Merge the GIN pending list now rather than leaving it for autovacuum; searches scan it until then
                conn.execute('SELECT gin_clean_pending_list(%s::regclass)', (index,))
            conn.execute(f'ANALYZE {table}')
            counts[f'{table}_missing'] = conn.execute(
                "SELECT count(*) FROM games g WHERE g.import_state = 'ready'"
                f' AND NOT EXISTS (SELECT 1 FROM {table} m WHERE m.game_id = g.game_id)').fetchone()[0]
    counts['seconds'] = round(time.perf_counter() - started, 1)
    print(json.dumps(counts), flush=True)
    if any(counts[f'{table}_missing'] for table in TABLES):
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        detail = str(error) if isinstance(error, ValueError) else 'Check database availability and the applied schema'
        print(f'Backfill stopped: {type(error).__name__}: {detail}. Rows already written are kept; rerun to continue.',
              file=sys.stderr)
        sys.exit(1)
