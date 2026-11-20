# Fast batch import of Lichess PGN games into existing PostgreSQL and MongoDB schemas
# Reuses the single game importer rules so both importers store the same records

import argparse
import getpass
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from multiprocessing import Pool
from pathlib import Path

import chess.pgn
import psycopg
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient
from pymongo.errors import BulkWriteError

from import_lichess import (ImportConflict, SourceBuilder, positive, prepare, refresh_player_totals, same_document,
                            write_search_rows)

CHUNK_BYTES = 8 * 1024 * 1024
TASK_GAMES = 200
MAX_BATCH = 2000
GAME_COLUMNS = ['game_id', 'source', 'source_url', 'result', 'termination', 'played_at', 'rated',
                'content_hash', 'analysis_available', 'uploaded_by', 'opening_id', 'tournament_id',
                'time_control_id']
PLAYER_COLUMNS = ['color', 'player_id', 'rating', 'rating_diff', 'title_at_game']


def read_raw_records(stream, limit, max_bytes):
    # Yield bounded raw records split at Event header lines
    pending, count = b'', 0
    while True:
        chunk = stream.read(CHUNK_BYTES)
        if not chunk:
            break
        sections = (pending + chunk).split(b'\n[Event ')
        pending = b'[Event ' + sections[-1] if len(sections) > 1 else sections[0]
        for index, section in enumerate(sections[:-1]):
            record = section if index == 0 else b'[Event ' + section
            if len(record) > max_bytes:
                raise ValueError('PGN record exceeds the byte limit')
            if record.strip():
                count += 1
                yield record
                if count == limit:
                    return
        if len(pending) > max_bytes:
            raise ValueError('PGN record exceeds the byte limit')
    if pending.strip():
        yield pending


def parse_records(task):
    # Worker: parse and validate one group of records with the importer rules
    first, records, max_moves = task
    results = []
    for offset, data in enumerate(records):
        try:
            raw = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
            stream = io.StringIO(raw)
            game = chess.pgn.read_game(stream, Visitor=SourceBuilder)
            if game is None or game.errors:
                raise ValueError('invalid chess notation')
            if stream.read().strip():
                raise ValueError('more than one game between Event headers')
            results.append(prepare(game, raw, max_moves))
        except ValueError as error:
            raise ValueError(f'Record {first + offset}: {error}') from None
    return results


def record_tasks(stream, limit, max_bytes, max_moves, slots, stop):
    # Group records into worker tasks and wait when too many are in flight
    def wait():
        while not slots.acquire(timeout=0.5):
            if stop.is_set():
                return False
        return not stop.is_set()

    group, first = [], 1
    for number, record in enumerate(read_raw_records(stream, limit, max_bytes), 1):
        group.append(record)
        if len(group) == TASK_GAMES:
            if not wait():
                return
            yield first, group, max_moves
            group, first = [], number + 1
    if group and wait():
        yield first, group, max_moves


def resolve_players(conn, cache, batch):
    # Insert unseen players in a stable order and fetch their ids
    unseen = {}
    for prepared in batch:
        for player in prepared[1]:
            identity = player['username'].lower()
            if identity not in cache and identity not in unseen:
                unseen[identity] = (player['username'], player['country_code'])
    if unseen:
        identities = sorted(unseen)
        conn.execute(
            "INSERT INTO players(source,lichess_id,username,country_code) "
            "SELECT 'lichess', l, u, c FROM unnest(%s::text[],%s::text[],%s::text[]) AS t(l,u,c) "
            "ORDER BY l ON CONFLICT (lichess_id) DO NOTHING",
            (identities, [unseen[i][0] for i in identities], [unseen[i][1] for i in identities]))
        cache.update(conn.execute('SELECT lichess_id, player_id FROM players WHERE lichess_id = ANY(%s)',
                                  (identities,)).fetchall())
    for prepared in batch:
        for player in prepared[1]:
            player['player_id'] = cache[player['username'].lower()]


def resolve_openings(conn, cache, batch):
    unseen = sorted({p[2] for p in batch if p[2][1] is not None and p[2] not in cache},
                    key=lambda item: (item[1], item[0] or ''))
    if unseen:
        conn.execute('INSERT INTO opening(eco,name) SELECT e, n FROM unnest(%s::text[],%s::text[]) AS t(e,n) '
                     'ON CONFLICT (eco,name) DO NOTHING', ([o[0] for o in unseen], [o[1] for o in unseen]))
        for opening_id, eco, name in conn.execute(
                'SELECT opening_id, eco, name FROM opening WHERE name = ANY(%s)', ([o[1] for o in unseen],)):
            cache[(eco, name)] = opening_id


def resolve_tournaments(conn, cache, batch):
    unseen = sorted({p[3] for p in batch if p[3] is not None and p[3] not in cache})
    if unseen:
        conn.execute("INSERT INTO tournament(source,event_kind,source_tournament_id) "
                     "SELECT 'lichess', k, i FROM unnest(%s::text[],%s::text[]) AS t(k,i) ON CONFLICT DO NOTHING",
                     ([t[0] for t in unseen], [t[1] for t in unseen]))
        for tournament_id, kind, identity in conn.execute(
                "SELECT tournament_id, event_kind, source_tournament_id FROM tournament "
                "WHERE source='lichess' AND source_tournament_id = ANY(%s)", ([t[1] for t in unseen],)):
            cache[(kind, identity)] = tournament_id


def resolve_time_controls(conn, cache, batch):
    unseen = sorted({p[6] for p in batch if p[6][0] is not None and p[6] not in cache},
                    key=lambda item: item[0])
    if unseen:
        notations = [c[0] for c in unseen]
        if len(set(notations)) != len(notations):
            raise ImportConflict('Inconsistent time control within a batch')
        conn.execute('INSERT INTO time_control(notation,base_seconds,increment_seconds) '
                     'SELECT n, b, i FROM unnest(%s::text[],%s::integer[],%s::integer[]) AS t(n,b,i) '
                     'ON CONFLICT (notation) DO NOTHING', (notations, [c[1] for c in unseen], [c[2] for c in unseen]))
        stored = {row[1]: row for row in conn.execute(
            'SELECT time_control_id, notation, base_seconds, increment_seconds FROM time_control '
            'WHERE notation = ANY(%s)', (notations,))}
        for control in unseen:
            row = stored.get(control[0])
            if row is None or tuple(row[2:]) != control[1:]:
                raise ImportConflict(f'Inconsistent time control: {control[0]}')
            cache[control] = row[0]


def write_metadata(conn, caches, batch):
    # One transaction: references, new games as pending, participants, checks
    ids = [p[0]['game_id'] for p in batch]
    with conn.transaction():
        resolve_players(conn, caches['players'], batch)
        resolve_openings(conn, caches['openings'], batch)
        resolve_tournaments(conn, caches['tournaments'], batch)
        resolve_time_controls(conn, caches['controls'], batch)
        for metadata, _, opening, tournament, _, _, control, _ in batch:
            metadata['opening_id'] = caches['openings'][opening] if opening[1] is not None else None
            metadata['tournament_id'] = caches['tournaments'][tournament] if tournament is not None else None
            metadata['time_control_id'] = caches['controls'][control] if control[0] is not None else None
        existing = {row[0]: row for row in conn.execute(
            'SELECT ' + ','.join(GAME_COLUMNS) + ',import_state FROM games WHERE game_id = ANY(%s) '
            'ORDER BY game_id FOR UPDATE', (ids,))}
        ready = set()
        for prepared in batch:
            metadata = prepared[0]
            row = existing.get(metadata['game_id'])
            if row is None:
                continue
            if tuple(metadata[column] for column in GAME_COLUMNS) != row[:-1]:
                raise ImportConflict(f"Conflicting SQL metadata for {metadata['game_id']}")
            if row[-1] == 'ready':
                ready.add(metadata['game_id'])
        fresh = [p for p in batch if p[0]['game_id'] not in existing]
        if fresh:
            with conn.cursor() as cursor:
                with cursor.copy('COPY games (' + ','.join(GAME_COLUMNS) + ',import_state) FROM STDIN') as copy:
                    for prepared in fresh:
                        copy.write_row([prepared[0][column] for column in GAME_COLUMNS] + ['pending'])
                with cursor.copy('COPY game_player (game_id,' + ','.join(PLAYER_COLUMNS) + ') FROM STDIN') as copy:
                    for prepared in fresh:
                        for player in prepared[1]:
                            copy.write_row([prepared[0]['game_id']] + [player[column] for column in PLAYER_COLUMNS])
        if existing:
            actual = {}
            for row in conn.execute('SELECT game_id,' + ','.join(PLAYER_COLUMNS) + ' FROM game_player '
                                    'WHERE game_id = ANY(%s) ORDER BY game_id, color', (list(existing),)):
                actual.setdefault(row[0], []).append(row[1:])
            for prepared in batch:
                game_id = prepared[0]['game_id']
                if game_id in existing:
                    expected = sorted(tuple(player[column] for column in PLAYER_COLUMNS) for player in prepared[1])
                    if actual.get(game_id, []) != expected:
                        raise ImportConflict(f'Conflicting participants for {game_id}')
            unfinished = [game_id for game_id in existing if game_id not in ready]
            if unfinished:
                conn.execute("UPDATE games SET import_state='pending' WHERE game_id = ANY(%s)", (unfinished,))
    return ready


def ensure_documents(collection, documents):
    # Insert missing documents and compare every stored document with its source
    if not documents:
        return
    expected = {document['_id']: document for document in documents}
    stored = {document['_id']: document for document in collection.find({'_id': {'$in': list(expected)}})}
    for game_id, document in stored.items():
        if not same_document(document, expected[game_id]):
            raise ImportConflict(f'Existing MongoDB document differs from the complete source record: {game_id}')
    missing = [document for game_id, document in expected.items() if game_id not in stored]
    if not missing:
        return
    try:
        collection.insert_many(missing, ordered=False)
    except BulkWriteError as error:
        if any(item.get('code') != 11000 for item in error.details.get('writeErrors', [])):
            raise
    written = {document['_id']: document
               for document in collection.find({'_id': {'$in': [document['_id'] for document in missing]}})}
    for document in missing:
        stored_now = written.get(document['_id'])
        if stored_now is None or not same_document(stored_now, document):
            raise ImportConflict(f"MongoDB document verification failed: {document['_id']}")


def import_batch(conn, mongo, caches, batch):
    # Same protocol as the single game importer, applied to a whole batch
    ids = sorted(p[0]['game_id'] for p in batch)
    conn.execute('SELECT pg_advisory_lock(hashtextextended(id,0)) FROM unnest(%s::text[]) AS ids(id)', (ids,))
    try:
        ready = write_metadata(conn, caches, batch)
        unfinished = [game_id for game_id in ids if game_id not in ready]
        try:
            ensure_documents(mongo.game_moves, [p[4] for p in batch])
            ensure_documents(mongo.game_analysis, [p[5] for p in batch if p[5] is not None])
            without = [p[0]['game_id'] for p in batch if p[5] is None]
            if without and mongo.game_analysis.find_one({'_id': {'$in': without}}, {'_id': 1}) is not None:
                raise ImportConflict('Unexpected analysis document')
            with conn.transaction():
                # Missing search rows are also added for games that were already ready
                write_search_rows(conn, {p[0]['game_id']: p[7] for p in batch})
                if unfinished:
                    conn.execute("UPDATE games SET import_state='ready' WHERE game_id = ANY(%s)", (unfinished,))
        except Exception:
            if unfinished:
                conn.execute("UPDATE games SET import_state='failed' WHERE game_id = ANY(%s) "
                             "AND import_state<>'ready'", (unfinished,))
            raise
        return len(unfinished), len(ready)
    finally:
        conn.execute('SELECT pg_advisory_unlock(hashtextextended(id,0)) FROM unnest(%s::text[]) AS ids(id)', (ids,))


def unique_games(batch):
    # A game id repeated inside one batch must be the same complete record
    kept, repeats, seen = [], 0, {}
    for prepared in batch:
        game_id, digest = prepared[0]['game_id'], prepared[0]['content_hash']
        if game_id in seen:
            if seen[game_id] != digest:
                raise ImportConflict(f'Conflicting source records for {game_id}')
            repeats += 1
        else:
            seen[game_id] = digest
            kept.append(prepared)
    return kept, repeats


def open_source(path):
    # Stream compressed archives through zstd without extracting them to disk
    if path.suffix != '.zst':
        return path.open('rb'), None
    zstd = shutil.which('zstd')
    if not zstd:
        raise ValueError('zstd is required on PATH for compressed input')
    reader = subprocess.Popen([zstd, '-dc', '--long=31', str(path)], stdout=subprocess.PIPE)
    return reader.stdout, reader


def main():
    parser = argparse.ArgumentParser(description='Fast batch Lichess PGN import into existing schemas')
    parser.add_argument('pgn', type=Path, help='PGN file, optionally zstd compressed')
    parser.add_argument('--limit', type=positive, required=True, help='Maximum number of games to read')
    parser.add_argument('--max-record-bytes', type=positive, default=1024 * 1024)
    parser.add_argument('--max-moves', type=positive, default=10000)
    parser.add_argument('--workers', type=positive, default=os.cpu_count() or 1)
    parser.add_argument('--batch-size', type=positive, default=1000)
    parser.add_argument('--pg-dsn', default='host=localhost port=5432 dbname=chessmaster user=chessmaster_app')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    parser.add_argument('--password-prompt', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    options = conninfo_to_dict(args.pg_dsn)
    if 'password' in options:
        parser.error('Do not put passwords in command arguments')
    if not args.pgn.is_file():
        parser.error('PGN file does not exist')
    if args.batch_size > MAX_BATCH:
        parser.error(f'Batch size must not exceed {MAX_BATCH}')

    counts = {'processed': 0, 'imported': 0, 'verified_existing': 0, 'moves': 0, 'empty_mainline': 0,
              'analysis_games': 0, 'evaluations': 0}
    caches = {'players': {}, 'openings': {}, 'tournaments': {}, 'controls': {}}
    started = time.monotonic()

    def flush(batch, conn, mongo):
        kept, repeats = unique_games(batch)
        if conn is not None:
            imported, verified = import_batch(conn, mongo, caches, kept) if kept else (0, 0)
            counts['imported'] += imported
            counts['verified_existing'] += verified + repeats
        for prepared in batch:
            counts['processed'] += 1
            counts['moves'] += len(prepared[4]['moves'])
            counts['empty_mainline'] += not prepared[4]['moves']
            counts['analysis_games'] += prepared[5] is not None
            counts['evaluations'] += len(prepared[5]['evaluations']) if prepared[5] else 0

    def process(conn=None, mongo=None):
        stream, reader = open_source(args.pgn)
        slots, stop = threading.Semaphore(args.workers * 3), threading.Event()
        tasks = record_tasks(stream, args.limit, args.max_record_bytes, args.max_moves, slots, stop)
        batch, reported = [], 0
        try:
            with Pool(args.workers) as pool:
                try:
                    for results in pool.imap(parse_records, tasks):
                        slots.release()
                        batch.extend(results)
                        while len(batch) >= args.batch_size:
                            flush(batch[:args.batch_size], conn, mongo)
                            batch = batch[args.batch_size:]
                        if counts['processed'] - reported >= 10000:
                            reported = counts['processed']
                            elapsed = time.monotonic() - started
                            print(json.dumps({**counts, 'seconds': round(elapsed),
                                              'games_per_second': round(counts['processed'] / elapsed)}), flush=True)
                    if batch:
                        flush(batch, conn, mongo)
                finally:
                    # Let the task feeder thread finish before the pool closes
                    stop.set()
            if reader is not None and counts['processed'] < args.limit and reader.wait() != 0:
                raise ValueError('zstd could not read the whole archive')
        finally:
            if reader is not None:
                reader.kill()
            stream.close()

    if args.dry_run:
        process()
    else:
        if args.password_prompt:
            options['password'] = getpass.getpass('PostgreSQL password: ')
        options['connect_timeout'] = 10
        with psycopg.connect(**options, autocommit=True) as conn, \
                MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
            actual = conn.execute('SELECT current_database()').fetchone()[0]
            if actual != args.mongo_db:
                raise ValueError('PostgreSQL and MongoDB database names must match')
            mongo = client[args.mongo_db]
            if not mongo.write_concern.acknowledged:
                raise ValueError('Acknowledged MongoDB writes are required')
            if not {'game_moves', 'game_analysis'} <= set(mongo.list_collection_names()):
                raise ValueError('Apply MongoDB schemas before importing')
            conn.execute('SET search_path = public, pg_catalog')
            try:
                process(conn, mongo)
            finally:
                refresh_player_totals(conn, best_effort=True)
    if counts['processed'] == 0:
        raise ValueError('No PGN games were found')
    elapsed = time.monotonic() - started
    print(json.dumps({**counts, 'seconds': round(elapsed),
                      'games_per_second': round(counts['processed'] / elapsed)}), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        detail = str(error) if isinstance(error, ValueError) else 'Check database availability and the applied schema'
        print(f'Import stopped: {type(error).__name__}: {detail}. Committed games retain their IDs on retry.',
              file=sys.stderr)
        sys.exit(1)
