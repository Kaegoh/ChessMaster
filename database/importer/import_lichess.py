import argparse
import getpass
import hashlib
import io
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import chess.pgn
import psycopg
from bson import BSON
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient

from endgames import SCHEMA_VERSION, classify
from move_tokens import game_positions, game_tokens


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
    try:
        return datetime.strptime(date + ' ' + time, '%Y.%m.%d %H:%M:%S').replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError('Invalid UTCDate or UTCTime') from None


def upload_played_at(headers):
    # Uploads: UTCDate and UTCTime first, else Date and Time as most non-Lichess PGNs carry; a missing time
    # means midnight UTC and a partial date such as 2026.??.?? gives no date. A bad UTCDate rejects the game;
    # the Date fallback is informal in other tools, so a value it cannot read only means no date
    for date_tag, time_tag in (('UTCDate', 'UTCTime'), ('Date', 'Time')):
        date = headers.get(date_tag)
        if not date or '?' in date or date == '-':
            continue
        time = headers.get(time_tag)
        if not time or '?' in time or time == '-':
            time = '00:00:00'
        try:
            return datetime.strptime(date + ' ' + time, '%Y.%m.%d %H:%M:%S').replace(tzinfo=timezone.utc)
        except ValueError:
            if date_tag == 'UTCDate':
                raise ValueError('Invalid UTCDate or UTCTime') from None
            try:
                return datetime.strptime(date, '%Y.%m.%d').replace(tzinfo=timezone.utc)
            except ValueError:
                return None
    return None


def event_identity(event):
    matches = re.findall(r'https://lichess\.org/(tournament|swiss)/([A-Za-z0-9]+)(?=$|[\s/?#])', event or '')
    if len(matches) > 1:
        raise ValueError('Multiple tournament identities in Event')
    if not matches:
        return None
    kind, identity = matches[0]
    return ('arena' if kind == 'tournament' else 'swiss', identity)


UPLOAD_NAME_MAX = 50
UPLOAD_EARLIEST = datetime(1000, 1, 1, tzinfo=timezone.utc)
UPLOAD_RATING_MAX = 4000  # the search rating limit; keeps explorer rating sums inside its bands


def lichess_site_id(headers):
    match = re.fullmatch(r'https://lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?', headers.get('Site', ''))
    return match[1] if match else None


def prepare(game, raw, max_moves=10000, uploader=None):
    # uploader set: an application upload (new UPL: id allocated when written, players never merged)
    headers = supplied_headers(raw)
    site_id = lichess_site_id(headers)
    if uploader is None and site_id is None:
        raise ValueError('Dataset import requires a recognised Lichess Site ID')
    if headers.get('Variant', 'Standard') not in ('Standard', 'Chess'):
        raise ValueError('Only standard chess is supported')
    if headers.get('SetUp') not in (None, '0', '1'):
        raise ValueError('Invalid SetUp header')
    if (headers.get('SetUp') == '1') != ('FEN' in headers):
        raise ValueError('Custom FEN requires SetUp 1 and vice versa')
    for prefix in ('White', 'Black'):
        if uploader is not None:
            name = optional(headers, prefix)
            if name is None or name != name.strip() or len(name) > UPLOAD_NAME_MAX or not name.isprintable():
                raise ValueError(f'{prefix} name is required (1 to {UPLOAD_NAME_MAX} printable characters)')
        elif not re.fullmatch(r'[A-Za-z0-9_-]{2,30}', headers.get(prefix, '')):
            raise ValueError(f'Unidentified {prefix} player is unsupported in dataset imports')
    if uploader is None and headers['White'].lower() == headers['Black'].lower():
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
        if ply > max_moves:
            raise ValueError(f'More than {max_moves} plies')
        if node.move not in board.legal_moves:
            raise ValueError('Move limit exceeded or illegal mainline move')
        move = {'ply': ply, 'move_number': board.fullmove_number,
                'color': 'white' if board.turn else 'black', 'san': node.source_san,
                'uci': node.move.uci(), 'position_before': ' '.join(board.fen(en_passant='legal').split()[:4])}
        clock = node.clock()
        if clock is not None:
            # Bounded so the value fits a BSON integer
            if not math.isfinite(clock) or not 0 <= clock <= 10 ** 9:
                raise ValueError('Invalid clock value')
            move['clock_ms'] = round(clock * 1000)
        moves.append(move)
        board.push(node.move)
        score = node.eval()
        if score is not None:
            white = score.white()
            if abs(white.mate() if white.is_mate() else white.score()) > 2147483647:
                raise ValueError('Evaluation outside the supported range')
            evaluations.append({'ply': ply, 'mate': white.mate()} if white.is_mate()
                               else {'ply': ply, 'cp': white.score()})
    # Games without moves are kept for results and win rates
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

    if uploader is not None:
        if not moves:
            raise ValueError('No moves found')
        # A checkmate decides the winner; the dataset's results come from Lichess and are kept as recorded
        if board.is_checkmate():
            winner = '0-1' if board.turn else '1-0'
            if result != winner:
                raise ValueError(f'Result must be {winner}: the game ends in checkmate')
        for name in ('Termination', 'Opening', 'WhiteTitle', 'BlackTitle', 'WhiteCountry', 'BlackCountry'):
            if len(headers.get(name, '')) > 100:
                raise ValueError(f'{name} is longer than 100 characters')
        for prefix in ('White', 'Black'):
            rating = number(headers, prefix + 'Elo', True)
            if rating is not None and rating > UPLOAD_RATING_MAX:
                raise ValueError(f'{prefix}Elo must be at most {UPLOAD_RATING_MAX}')
        moment = upload_played_at(headers)
        if moment is not None and not UPLOAD_EARLIEST <= moment <= datetime.now(timezone.utc) + timedelta(days=1):
            raise ValueError('The game date must be between the year 1000 and today')
    else:
        moment = played_at(headers)
    game_id = site_id if uploader is None else None
    metadata = {
        'game_id': game_id,
        'source': 'lichess' if uploader is None else 'upload',
        'source_url': headers['Site'] if uploader is None else None,
        'result': result,
        'termination': optional(headers, 'Termination'),
        'played_at': moment,
        'rated': rated,
        'content_hash': digest,
        'analysis_available': bool(evaluations),
        'uploaded_by': uploader,
    }
    participants = []
    for color, prefix in (('white', 'White'), ('black', 'Black')):
        participants.append({'color': color, 'username': headers[prefix],
                             'rating': number(headers, prefix + 'Elo', True),
                             'rating_diff': number(headers, prefix + 'RatingDiff'),
                             'title_at_game': optional(headers, prefix + 'Title'),
                             'country_code': optional(headers, prefix + 'Country')})
    ratings = [player['rating'] for player in participants]
    # game_moves schema_version 2 (MongoDB migration 006): endgame is the material left in the final position,
    # null when it is not an endgame or the game has no moves (endgames.py)
    move_doc = {'_id': game_id, 'schema_version': SCHEMA_VERSION, 'content_hash': digest,
                'initial_fen': initial_fen, 'original_pgn': canonical, 'source_headers': headers, 'moves': moves,
                'endgame': classify(board) if moves else None}
    analysis = {'_id': game_id, 'schema_version': 1, 'content_hash': digest,
                'source': 'pgn', 'score_perspective': 'white', 'evaluations': evaluations} if evaluations else None
    for document in (move_doc, analysis):
        if document is not None and len(BSON.encode(document)) > 15 * 1024 * 1024:
            raise ValueError('Document exceeds importer BSON size limit')
    # Search rows (game_move_tokens, game_positions, game_endings), derived from the stored moves
    tokens = game_tokens(initial_fen, [m['uci'] for m in moves])
    final_key = ' '.join(board.fen(en_passant='legal').split()[:4])
    positions = game_positions([m['position_before'] for m in moves], final_key)
    return (
        metadata,
        participants,
        (eco, optional(headers, 'Opening')),
        event_identity(event) if uploader is None else None,
        move_doc,
        analysis,
        (control, base, increment),
        {'ply_count': len(moves), 'tokens': tokens, 'positions': positions, 'ends_in_mate': board.is_checkmate(),
         'rating_sum': None if None in ratings else sum(ratings)},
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


def same_document(stored, expected):
    # A game_moves document stored as schema_version 1 and not yet upgraded by backfill_endgames.py matches
    # the version 2 record without its endgame; the backfill adds the field later
    if stored == expected:
        return True
    if stored.get('schema_version') != 1 or expected.get('schema_version') != SCHEMA_VERSION or 'endgame' not in expected:
        return False
    legacy = {key: value for key, value in expected.items() if key != 'endgame'}
    return stored == dict(legacy, schema_version=1)


def ensure_document(collection, document):
    existing = collection.find_one({'_id': document['_id']})
    if existing is not None:
        if not same_document(existing, document):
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

def write_search_rows(conn, rows):
    # Insert missing search rows (move tokens, positions, endings, rating sums) and verify each against its source
    ids = sorted(rows)
    with conn.cursor() as cursor:
        cursor.executemany(
            'INSERT INTO game_move_tokens (game_id, ply_count, tokens) VALUES (%s, %s, %s) ON CONFLICT (game_id) DO NOTHING',
            [(game_id, rows[game_id]['ply_count'], rows[game_id]['tokens']) for game_id in ids])
        cursor.executemany(
            'INSERT INTO game_positions (game_id, hashes) VALUES (%s, %s) ON CONFLICT (game_id) DO NOTHING',
            [(game_id, rows[game_id]['positions']) for game_id in ids])
        cursor.executemany(
            'INSERT INTO game_endings (game_id, ends_in_mate) VALUES (%s, %s) ON CONFLICT (game_id) DO NOTHING',
            [(game_id, rows[game_id]['ends_in_mate']) for game_id in ids])
        cursor.executemany(
            'INSERT INTO game_rating_sums (game_id, rating_sum) VALUES (%s, %s) ON CONFLICT (game_id) DO NOTHING',
            [(game_id, rows[game_id]['rating_sum']) for game_id in ids])
    tokens = {row[0]: (row[1], row[2]) for row in conn.execute(
        'SELECT game_id, ply_count, tokens FROM game_move_tokens WHERE game_id = ANY(%s)', (ids,))}
    positions = {row[0]: row[1] for row in conn.execute(
        'SELECT game_id, hashes FROM game_positions WHERE game_id = ANY(%s)', (ids,))}
    endings = {row[0]: row[1] for row in conn.execute(
        'SELECT game_id, ends_in_mate FROM game_endings WHERE game_id = ANY(%s)', (ids,))}
    rating_sums = {row[0]: row[1] for row in conn.execute(
        'SELECT game_id, rating_sum FROM game_rating_sums WHERE game_id = ANY(%s)', (ids,))}
    for game_id in ids:
        if game_id not in rating_sums or rating_sums[game_id] != rows[game_id]['rating_sum']:
            raise ImportConflict(f'Rating sum row differs from the source record: {game_id}')
        if endings.get(game_id) != rows[game_id]['ends_in_mate']:
            raise ImportConflict(f'Ending row differs from the source record: {game_id}')
        if tokens.get(game_id) != (rows[game_id]['ply_count'], rows[game_id]['tokens']):
            raise ImportConflict(f'Move token row differs from the source record: {game_id}')
        if positions.get(game_id) != rows[game_id]['positions']:
            raise ImportConflict(f'Position row differs from the source record: {game_id}')


def refresh_player_totals(conn, best_effort=False):
    # Player list totals (migration 011) are a materialized view: refresh after every import run, also a stopped
    # one, since its committed games count; best effort so a refresh error never hides the import error
    try:
        if conn.execute("SELECT to_regclass('v_player_totals')").fetchone()[0] is not None:
            conn.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_totals')
        # Leaderboard rows (migration 013) come from the same games
        if conn.execute("SELECT to_regclass('v_player_board')").fetchone()[0] is not None:
            conn.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_board')
    except psycopg.Error as error:
        if not best_effort:
            raise
        print(f'v_player_totals was not refreshed ({type(error).__name__}); run REFRESH MATERIALIZED VIEW '
              'CONCURRENTLY v_player_totals as the view owner', file=sys.stderr)


def import_game(conn, mongo, prepared):
    (
        metadata,
        participants,
        opening,
        tournament,
        move_doc,
        analysis,
        control,
        move_row,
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
                write_search_rows(conn, {game_id: move_row})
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
            try:
                process(conn, mongo)
            finally:
                refresh_player_totals(conn, best_effort=True)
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
