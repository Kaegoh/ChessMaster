import argparse
import getpass
import hashlib
import io
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.pgn
import psycopg
from bson import BSON
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient


class ImportConflict(ValueError):
    pass


class SourceBuilder(chess.pgn.GameBuilder):
    def parse_san(self, board, san):
        self.source_san = san
        return super().parse_san(board, san)

    def visit_move(self, board, move):
        super().visit_move(board, move)
        self.variation_stack[-1].source_san = self.source_san

    def visit_result(self, result):
        if len(self.variation_stack) == 1:
            self.game.source_result = result
        super().visit_result(result)


class RecordReader:
    # Bound each parsed record including comments and variations
    def __init__(self, stream, limit):
        self.stream = stream
        self.limit = limit
        self.parts = []
        self.bytes = 0

    def readline(self):
        line = self.stream.readline(self.limit + 1)
        self.bytes += len(line.encode('utf-8'))
        if self.bytes > self.limit:
            raise ValueError('PGN record exceeds the byte limit')
        self.parts.append(line)
        return line


def read_records(path, limit, max_bytes):
    with Path(path).open(encoding='utf-8-sig', newline=None) as stream:
        for number in range(1, limit + 1):
            reader = RecordReader(stream, max_bytes)
            game = chess.pgn.read_game(reader, Visitor=SourceBuilder)
            if game is None:
                return
            if game.errors:
                raise ValueError(f'Record {number} has invalid chess notation')
            raw = ''.join(reader.parts)
            yield game, raw


def supplied_headers(raw):
    headers = {}
    for line in raw.splitlines():
        if not line.strip():
            if headers:
                break
            continue
        match = chess.pgn.TAG_REGEX.fullmatch(line.strip())
        if not match:
            raise ValueError('Expected a PGN header line')
        name, value = match.groups()
        if name in headers:
            raise ValueError(f'Duplicate PGN header {name}')
        if '\x00' in value:
            raise ValueError('NUL characters are not supported')
        headers[name] = value
    return headers


def optional(headers, name):
    value = headers.get(name)
    return None if value is None or value.strip() in ('', '-', '?') else value


def number(headers, name, nonnegative=False):
    value = optional(headers, name)
    if value is None:
        return None
    if not re.fullmatch(r'[+-]?\d+', value):
        raise ValueError(f'Invalid integer in {name}')
    result = int(value)
    if not -2147483648 <= result <= 2147483647 or (nonnegative and result < 0):
        raise ValueError(f'Integer outside allowed range in {name}')
    return result


def played_at(headers):
    date, time = headers.get('UTCDate'), headers.get('UTCTime')
    if not date or not time or '?' in date + time or date == '-' or time == '-':
        return None
    return datetime.strptime(date + ' ' + time, '%Y.%m.%d %H:%M:%S').replace(tzinfo=timezone.utc)


def event_identity(event):
    matches = re.findall(r'https://lichess\.org/(tournament|swiss)/([A-Za-z0-9]+)(?=$|[\s/?#])', event or '')
    if len(matches) > 1:
        raise ValueError('Multiple tournament identities in Event')
    if not matches:
        return None
    kind, identity = matches[0]
    return ('arena' if kind == 'tournament' else 'swiss', identity)


def prepare(game, raw, max_moves=10000):
    headers = supplied_headers(raw)
    match = re.fullmatch(r'https://lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?', headers.get('Site', ''))
    if not match:
        raise ValueError('Dataset import requires a recognised Lichess Site ID')
    if headers.get('Variant', 'Standard') not in ('Standard', 'Chess'):
        raise ValueError('Only standard chess is supported')
    if headers.get('SetUp') not in (None, '0', '1'):
        raise ValueError('Invalid SetUp header')
    if (headers.get('SetUp') == '1') != ('FEN' in headers):
        raise ValueError('Custom FEN requires SetUp 1 and vice versa')
    for prefix in ('White', 'Black'):
        if not re.fullmatch(r'[A-Za-z0-9_-]{2,30}', headers.get(prefix, '')):
            raise ValueError(f'Unidentified {prefix} player is unsupported in dataset imports')
    if headers['White'].lower() == headers['Black'].lower():
        raise ValueError('A game requires different players')
    result = headers.get('Result')
    if result not in ('1-0', '0-1', '1/2-1/2', '*'):
        raise ValueError('Missing or invalid Result')
    if getattr(game, 'source_result', None) != result:
        raise ValueError('Movetext result must match the Result header')
    if '\x00' in raw:
        raise ValueError('NUL characters are not supported')
    canonical = raw.replace('\r\n', '\n').replace('\r', '\n').strip('\n') + '\n'
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    board = game.board()
    if not board.is_valid() or board.chess960:
        raise ValueError('Invalid or unsupported starting board')
    initial_fen = board.fen(en_passant='fen')
    if game.eval() is not None:
        raise ValueError('Initial position evaluations need a separate policy')
    moves, evaluations = [], []
    for ply, node in enumerate(game.mainline(), 1):
        if ply > max_moves or node.move not in board.legal_moves:
            raise ValueError('Move limit exceeded or illegal mainline move')
        move = {'ply': ply, 'move_number': board.fullmove_number,
                'color': 'white' if board.turn else 'black', 'san': node.source_san,
                'uci': node.move.uci(), 'position_before': ' '.join(board.fen(en_passant='legal').split()[:4])}
        clock = node.clock()
        if clock is not None:
            if not math.isfinite(clock) or clock < 0:
                raise ValueError('Invalid clock value')
            move['clock_ms'] = round(clock * 1000)
        moves.append(move)
        board.push(node.move)
        score = node.eval()
        if score is not None:
            white = score.white()
            evaluations.append({'ply': ply, 'mate': white.mate()} if white.is_mate()
                               else {'ply': ply, 'cp': white.score()})
    if not moves:
        raise ValueError('Empty mainlines are unsupported in dataset imports')
    control = optional(headers, 'TimeControl')

    numeric = re.fullmatch(
        r'([0-9]+)\+([0-9]+)',
        control or '',
    )

    base, increment = (
        (int(numeric[1]), int(numeric[2]))
        if numeric
        else (None, None)
    )

    if numeric and max(base, increment) > 2147483647:
        raise ValueError('Time control exceeds SQL integer range')

    eco = optional(headers, 'ECO')

    if eco is not None and not re.fullmatch(r'[A-E]\d{2}', eco):
        raise ValueError('Invalid ECO code')

    event = optional(headers, 'Event')

    rated = (
        True
        if event and event.startswith('Rated ')
        else False
        if event and event.startswith('Casual ')
        else None
    )

    metadata = {
        'game_id': match[1],
        'source': 'lichess',
        'source_url': headers['Site'],
        'result': result,
        'termination': optional(headers, 'Termination'),
        'played_at': played_at(headers),
        'rated': rated,
        'content_hash': digest,
        'analysis_available': bool(evaluations),
        'uploaded_by': None,
    }
    participants = []
    for color, prefix in (('white', 'White'), ('black', 'Black')):
        participants.append({'color': color, 'username': headers[prefix],
                             'rating': number(headers, prefix + 'Elo', True),
                             'rating_diff': number(headers, prefix + 'RatingDiff'),
                             'title_at_game': optional(headers, prefix + 'Title'),
                             'country_code': optional(headers, prefix + 'Country')})
    move_doc = {'_id': match[1], 'schema_version': 1, 'content_hash': digest,
                'initial_fen': initial_fen, 'original_pgn': canonical, 'source_headers': headers, 'moves': moves}
    analysis = {'_id': match[1], 'schema_version': 1, 'content_hash': digest,
                'source': 'pgn', 'score_perspective': 'white', 'evaluations': evaluations} if evaluations else None
    for document in (move_doc, analysis):
        if document is not None and len(BSON.encode(document)) > 15 * 1024 * 1024:
            raise ValueError('Document exceeds importer BSON size limit')
    return (
        metadata,
        participants,
        (eco, optional(headers, 'Opening')),
        event_identity(event),
        move_doc,
        analysis,
        (control, base, increment),
    )


def lookup_references(conn, participants, opening, tournament):
    for player in sorted(participants, key=lambda item: item['username'].lower()):
        identity = player['username'].lower()
        conn.execute('INSERT INTO players(source,lichess_id,username,country_code) VALUES (%s,%s,%s,%s) '
                     'ON CONFLICT (lichess_id) DO NOTHING', ('lichess', identity, player['username'], player['country_code']))
        player['player_id'] = conn.execute('SELECT player_id FROM players WHERE lichess_id=%s', (identity,)).fetchone()[0]
    opening_id = tournament_id = None
    if opening[1] is not None:
        conn.execute('INSERT INTO opening(eco,name) VALUES (%s,%s) ON CONFLICT (eco,name) DO NOTHING', opening)
        opening_id = conn.execute('SELECT opening_id FROM opening WHERE eco IS NOT DISTINCT FROM %s AND name=%s', opening).fetchone()[0]
    if tournament is not None:
        conn.execute("INSERT INTO tournament(source,event_kind,source_tournament_id) VALUES ('lichess',%s,%s) ON CONFLICT DO NOTHING", tournament)
        tournament_id = conn.execute("SELECT tournament_id FROM tournament WHERE source='lichess' AND event_kind=%s AND source_tournament_id=%s", tournament).fetchone()[0]
    return opening_id, tournament_id


def ensure_document(collection, document):
    existing = collection.find_one({'_id': document['_id']})
    if existing is not None:
        if existing != document:
            raise ImportConflict('Existing MongoDB document differs from the complete source record')
        return
    collection.insert_one(document)
    if collection.find_one({'_id': document['_id']}) != document:
        raise ImportConflict('MongoDB document verification failed')

def lookup_time_control(conn, control):
    notation, base, increment = control

    if notation is None:
        return None

    conn.execute(
        "INSERT INTO time_control "
        "(notation, base_seconds, increment_seconds) "
        "VALUES (%s, %s, %s) "
        "ON CONFLICT (notation) DO NOTHING",
        (notation, base, increment),
    )

    row = conn.execute(
        "SELECT time_control_id, base_seconds, increment_seconds "
        "FROM time_control "
        "WHERE notation = %s",
        (notation,),
    ).fetchone()

    if row is None or row[1:] != (base, increment):
        raise ImportConflict(
            f'Inconsistent time control: {notation}'
        )

    return row[0]

def import_game(conn, mongo, prepared):
    (
        metadata,
        participants,
        opening,
        tournament,
        move_doc,
        analysis,
        control,
    ) = prepared

    game_id = metadata['game_id']

    # Keep concurrent imports of one game together across both databases.
    conn.execute(
        'SELECT pg_advisory_lock(hashtextextended(%s,0))',
        (game_id,),
    )

    try:
        with conn.transaction():
            (
                metadata['opening_id'],
                metadata['tournament_id'],
            ) = lookup_references(
                conn,
                participants,
                opening,
                tournament,
            )

            metadata['time_control_id'] = lookup_time_control(
                conn,
                control,
            )

            columns = list(metadata)

            existing = conn.execute('SELECT ' + ','.join(columns) + ',import_state FROM games WHERE game_id=%s FOR UPDATE', (game_id,)).fetchone()
            if existing is not None and tuple(metadata.values()) != existing[:-1]:
                raise ImportConflict(f'Conflicting SQL metadata for {game_id}')
            if existing is None:
                conn.execute('INSERT INTO games(' + ','.join(columns) + ') VALUES (' + ','.join(['%s'] * len(columns)) + ')', tuple(metadata.values()))
                for player in participants:
                    conn.execute('INSERT INTO game_player(game_id,color,player_id,rating,rating_diff,title_at_game) VALUES (%s,%s,%s,%s,%s,%s)',
                                 (game_id, player['color'], player['player_id'], player['rating'], player['rating_diff'], player['title_at_game']))
            actual = conn.execute('SELECT color,player_id,rating,rating_diff,title_at_game FROM game_player WHERE game_id=%s ORDER BY color', (game_id,)).fetchall()
            expected = sorted((p['color'], p['player_id'], p['rating'], p['rating_diff'], p['title_at_game']) for p in participants)
            if actual != expected:
                raise ImportConflict(f'Conflicting participants for {game_id}')
            was_ready = existing is not None and existing[-1] == 'ready'
            if not was_ready:
                conn.execute("UPDATE games SET import_state='pending' WHERE game_id=%s", (game_id,))
        try:
            ensure_document(mongo.game_moves, move_doc)
            if analysis is not None:
                ensure_document(mongo.game_analysis, analysis)
            elif mongo.game_analysis.find_one({'_id': game_id}) is not None:
                raise ImportConflict('Unexpected analysis document')
            with conn.transaction():
                conn.execute("UPDATE games SET import_state='ready' WHERE game_id=%s", (game_id,))
        except Exception:
            if not was_ready:
                conn.execute("UPDATE games SET import_state='failed' WHERE game_id=%s AND import_state<>'ready'", (game_id,))
            raise
        return 'verified_existing' if was_ready else 'imported'
    finally:
        conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (game_id,))


def positive(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError('Must be positive')
    return result


def main():
    parser = argparse.ArgumentParser(description='Bounded standard Lichess PGN import into existing schemas')
    parser.add_argument('pgn', type=Path)
    parser.add_argument('--limit', type=positive, default=10)
    parser.add_argument('--max-record-bytes', type=positive, default=1024 * 1024)
    parser.add_argument('--max-moves', type=positive, default=10000)
    parser.add_argument('--pg-dsn', default='host=localhost port=5432 dbname=chessmaster_test user=chessmaster_app')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster_test')
    parser.add_argument('--password-prompt', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    options = conninfo_to_dict(args.pg_dsn)
    if 'password' in options:
        parser.error('Do not put passwords in command arguments')
    if not args.pgn.is_file():
        parser.error('PGN file does not exist')
    counts = {'processed': 0, 'imported': 0, 'verified_existing': 0, 'moves': 0, 'analysis_games': 0, 'evaluations': 0}
    def process(conn=None, mongo=None):
        for game, raw in read_records(args.pgn, args.limit, args.max_record_bytes):
            prepared = prepare(game, raw, args.max_moves)
            if conn is not None:
                counts[import_game(conn, mongo, prepared)] += 1
            counts['processed'] += 1
            counts['moves'] += len(prepared[4]['moves'])
            counts['analysis_games'] += prepared[5] is not None
            counts['evaluations'] += len(prepared[5]['evaluations']) if prepared[5] else 0
            if counts['processed'] % 100 == 0:
                print(json.dumps(counts), flush=True)
    if args.dry_run:
        process()
    else:
        if args.password_prompt:
            options['password'] = getpass.getpass('PostgreSQL password: ')
        options['connect_timeout'] = 10
        with psycopg.connect(**options, autocommit=True) as conn, MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
            actual = conn.execute('SELECT current_database()').fetchone()[0]
            if actual != args.mongo_db:
                raise ValueError('PostgreSQL and MongoDB database names must match')
            mongo = client[args.mongo_db]
            if not mongo.write_concern.acknowledged:
                raise ValueError('Acknowledged MongoDB writes are required')
            if not {'game_moves', 'game_analysis'} <= set(mongo.list_collection_names()):
                raise ValueError('Apply MongoDB schemas before importing')
            conn.execute('SET search_path = public, pg_catalog')
            process(conn, mongo)
    if counts['processed'] == 0:
        raise ValueError('No PGN games were found')
    print(json.dumps(counts), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        detail = str(error) if isinstance(error, ValueError) else 'Check database availability and the applied schema'
        print(f'Import stopped: {type(error).__name__}: {detail}. Committed games retain their IDs on retry.', file=sys.stderr)
        sys.exit(1)
