import io
import logging
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import chess.pgn
from psycopg import errors as pg_errors
from psycopg.rows import dict_row, tuple_row

from . import explorer
from .db import Databases
from .errors import ApiError
from .timing import timed

log = logging.getLogger('chessmaster')

# Uploads reuse the dataset importer's parser, validation and derived search rows
IMPORTER_DIR = Path(__file__).resolve().parents[2] / 'database' / 'importer'
if str(IMPORTER_DIR) not in sys.path:
    sys.path.append(str(IMPORTER_DIR))
import import_lichess as importer  # noqa: E402

MAX_GAMES = 100
MAX_BYTES = 2 * 1024 * 1024
MAX_PLIES = 2000  # 1,000 full moves
NAME_MAX = importer.UPLOAD_NAME_MAX


@contextmanager
def writer(db: Databases):
    # A dedicated connection in autocommit mode, so session advisory locks span several transactions
    with db.pg.connection(timeout=db.pg_wait_seconds) as conn:
        conn.autocommit = True
        conn.row_factory = tuple_row
        try:
            yield conn
        finally:
            if not conn.closed and conn.info.transaction_status == 0:
                conn.row_factory = dict_row
                conn.autocommit = False
            elif not conn.closed:
                # Interrupted mid-query: close it so the pool discards it with any session locks
                conn.close()


@contextmanager
def upload_lock(conn, user_id: int, digest: str):
    # Serialises every write of one owner's record: concurrent identical uploads, retries and deletion
    key = f'upload:{user_id}:{digest}'
    with timed('pg'):
        conn.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', (key,))
    try:
        yield
    finally:
        with timed('pg'):
            conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s, 0))', (key,))


def _separate_games(text: str) -> str:
    # python-chess ends a game only at a blank line, so a header line straight after movetext would join
    # two games into one record; insert the missing blank line
    # (a tag-like line inside a { } comment is left alone)
    lines, in_moves, in_comment = [], False, False
    for line in text.split('\n'):
        is_tag = not in_comment and chess.pgn.TAG_REGEX.fullmatch(line.strip()) is not None
        if is_tag and in_moves:
            lines.append('')
        if not is_tag:
            for char in line:
                if char == '{':
                    in_comment = True
                elif char == '}':
                    in_comment = False
                elif char == ';' and not in_comment:
                    break  # rest-of-line comment
        in_moves = (bool(line.strip()) or in_comment) and not is_tag
        lines.append(line)
    return '\n'.join(lines)


def split_records(text: str) -> list[tuple]:
    # (game, raw) per PGN record, at most MAX_GAMES
    if len(text.encode('utf-8')) > MAX_BYTES:
        raise ApiError(422, 'validation', f'pgn: at most {MAX_BYTES // (1024 * 1024)} MB per request')
    if '\x00' in text:
        raise ApiError(422, 'validation', 'pgn: invalid character')
    stream = io.StringIO(_separate_games(text.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')))
    records = []
    while True:
        reader = importer.RecordReader(stream, MAX_BYTES)
        try:
            game = chess.pgn.read_game(reader, Visitor=importer.SourceBuilder)
        except (ValueError, IndexError, RecursionError):
            # Pathological input such as deeply nested variations
            raise ApiError(422, 'validation', f'pgn: game {len(records) + 1} could not be read') from None
        if game is None:
            break
        records.append((game, ''.join(reader.parts)))
        if len(records) > MAX_GAMES:
            raise ApiError(422, 'validation', f'pgn: at most {MAX_GAMES} games per request; send larger files in batches')
    if not records:
        raise ApiError(422, 'validation', 'pgn: no games found')
    return records


def _notation_error(game) -> str:
    match = re.search(r"san: '([^']*)'", str(game.errors[0]))
    if match:
        board = game.end().board()
        return f'Illegal move "{match[1]}" at move {board.fullmove_number}'
    return 'Invalid chess notation'


def prepare(game, raw: str, user_id: int):
    # (prepared, None) for a valid game, (None, message) otherwise
    if game.errors:
        return None, _notation_error(game)
    try:
        return importer.prepare(game, raw, MAX_PLIES, user_id), None
    except ValueError as error:
        return None, str(error)
    except (OverflowError, RecursionError):
        return None, 'Invalid PGN: a value is out of range'


def existing_copy(conn, prepared, user_id: int):
    # ('dataset', id) when the Lichess game is already stored, (state, id) for the owner's identical record
    metadata, move_doc = prepared[0], prepared[4]
    site_id = importer.lichess_site_id(move_doc['source_headers'])
    # Caller times it and supplies the transaction
    if site_id is not None:
        row = conn.execute("SELECT game_id FROM games WHERE game_id = %s AND import_state = 'ready'",
                           (site_id,)).fetchone()
        if row is not None:
            return 'dataset', row[0]
    row = conn.execute("SELECT import_state, game_id FROM games WHERE source = 'upload' AND uploaded_by = %s"
                       ' AND content_hash = %s FOR UPDATE', (user_id, metadata['content_hash'])).fetchone()
    return (row[0], row[1]) if row else None


def _same_source(mongo, game_id: str, canonical: str) -> bool:
    # Hash equality alone is not proof: compare the complete stored record
    with timed('mongo'):
        doc = mongo.game_moves.find_one({'_id': game_id}, {'original_pgn': 1})
    return doc is not None and doc['original_pgn'] == canonical


def _insert_new(conn, prepared) -> str:
    metadata, participants, opening, _, _, _, control, _ = prepared
    opening_id = None
    if opening[1] is not None:
        conn.execute('INSERT INTO opening (eco, name) VALUES (%s, %s) ON CONFLICT (eco, name) DO NOTHING', opening)
        opening_id = conn.execute('SELECT opening_id FROM opening WHERE eco IS NOT DISTINCT FROM %s AND name = %s',
                                  opening).fetchone()[0]
    time_control_id = importer.lookup_time_control(conn, control)
    # Allocated last, so a failed lookup does not use up one of the 65,536 upload ids
    try:
        game_id = conn.execute('SELECT allocate_upload_game_id()').fetchone()[0]
    except pg_errors.SequenceGeneratorLimitExceeded:
        raise ApiError(503, 'upload_ids_exhausted', 'No upload ids are left') from None
    row = dict(metadata, game_id=game_id, opening_id=opening_id, tournament_id=None, time_control_id=time_control_id)
    conn.execute('INSERT INTO games (' + ', '.join(row) + ') VALUES (' + ', '.join(['%s'] * len(row)) + ')',
                 tuple(row.values()))
    # Uploaded players are never merged by name: one new row per side
    for player in participants:
        player_id = conn.execute("INSERT INTO players (source, username, country_code) VALUES ('upload', %s, %s)"
                                 ' RETURNING player_id', (player['username'], player['country_code'])).fetchone()[0]
        conn.execute('INSERT INTO game_player (game_id, color, player_id, rating, rating_diff, title_at_game)'
                     ' VALUES (%s, %s, %s, %s, %s, %s)', (game_id, player['color'], player_id, player['rating'],
                                                          player['rating_diff'], player['title_at_game']))
    return game_id


def store(db: Databases, conn, prepared, user_id: int) -> tuple[str, str, str | None]:
    # (status, game id, message): SQL pending, MongoDB documents verified, then search rows, ready and the
    # explorer count change in one transaction
    mongo = db.mongo
    metadata, move_doc, analysis, move_row = prepared[0], prepared[4], prepared[5], prepared[7]
    with upload_lock(conn, user_id, metadata['content_hash']):
        with timed('pg'), conn.transaction():
            found = existing_copy(conn, prepared, user_id)
            if found is not None and found[0] in ('dataset', 'ready'):
                status, game_id = found
            elif found is not None:
                status, game_id = 'resume', found[1]  # an earlier attempt stopped part way: same id
                conn.execute("UPDATE games SET import_state = 'pending' WHERE game_id = %s", (game_id,))
            else:
                status, game_id = 'new', _insert_new(conn, prepared)
        if status == 'dataset':
            return 'duplicate', game_id, 'Already in the database (Lichess game)'
        if status == 'ready':
            if not _same_source(mongo, game_id, move_doc['original_pgn']):
                return 'invalid', None, 'A different game has the same fingerprint; nothing was stored'
            return 'duplicate', game_id, 'You already uploaded this game'
        docs = [(mongo.game_moves, dict(move_doc, _id=game_id))]
        if analysis is not None:
            docs.append((mongo.game_analysis, dict(analysis, _id=game_id)))
        try:
            with timed('mongo'):
                for collection, document in docs:
                    importer.ensure_document(collection, document)
            with timed('pg'), conn.transaction():
                importer.write_search_rows(conn, {game_id: move_row})
                conn.execute("UPDATE games SET import_state = 'ready' WHERE game_id = %s", (game_id,))
                # The +1 for the explorer is recorded with the ready state, so the game can never be ready
                # without its count change, nor counted without being ready
                explorer.record(conn, game_id, 'upload', explorer.game_deltas(mongo, conn, [game_id], +1))
        except Exception:
            with timed('pg'):
                conn.execute("UPDATE games SET import_state = 'failed' WHERE game_id = %s AND import_state <> 'ready'",
                             (game_id,))
            raise
        explorer.drain(db)
        return 'added', game_id, None


def delete_game(db: Databases, game_id: str, user) -> str | None:
    # Hide the game, remove its MongoDB documents, then delete the SQL rows; a failure part way leaves it hidden
    # and a repeated delete finishes the job
    with writer(db) as conn:
        with timed('pg'):
            row = conn.execute('SELECT uploaded_by, content_hash, import_state, source FROM games WHERE game_id = %s',
                               (game_id,)).fetchone()
        allowed = row is not None and (user.role == 'superuser' or row[0] == user.id)
        if row is None or (not allowed and row[2] != 'ready'):
            raise ApiError(404, 'not_found', 'Game not found')
        if not allowed:
            raise ApiError(403, 'forbidden', 'Only the uploader or a superuser can delete this game')
        with upload_lock(conn, row[0] or 0, row[1]):
            with timed('pg'), conn.transaction():
                state = conn.execute('SELECT import_state FROM games WHERE game_id = %s FOR UPDATE', (game_id,)).fetchone()
                if state is None:
                    return None  # deleted meanwhile
                if state[0] == 'ready':
                    # Explorer counts lose the game once, recorded with the step that hides it; a repeated
                    # delete of a hidden game records nothing. Without MongoDB the delete does not start.
                    try:
                        explorer.record(conn, game_id, 'delete',
                                        explorer.game_deltas(db.mongo, conn, [game_id], -1))
                    except explorer.CountsUnavailable:
                        raise ApiError(503, 'unavailable', 'The game store is not reachable; try again') from None
                conn.execute("UPDATE games SET import_state = 'pending' WHERE game_id = %s", (game_id,))
            # Before the MongoDB documents go: also finishes a count change left by an interrupted request
            explorer.drain(db)
            with timed('mongo'):
                db.mongo.game_moves.delete_one({'_id': game_id})
                db.mongo.game_analysis.delete_one({'_id': game_id})
            with timed('pg'), conn.transaction():
                players = [r[0] for r in conn.execute(
                    "SELECT gp.player_id FROM game_player gp JOIN players p ON p.player_id = gp.player_id"
                    " WHERE gp.game_id = %s AND p.source = 'upload'", (game_id,))]
                # Participants, playlist entries with their notes and search rows cascade
                conn.execute('DELETE FROM games WHERE game_id = %s', (game_id,))
                conn.execute('DELETE FROM players p WHERE p.player_id = ANY(%s::int8[])'
                             ' AND NOT EXISTS (SELECT 1 FROM game_player gp WHERE gp.player_id = p.player_id)',
                             (players,))
    return row[3]


def refresh_player_totals(db: Databases) -> None:
    # Runs after the response; a dataset game's players appear in v_player_totals (migration 011) and in the
    # leaderboard view v_player_board (migration 013)
    try:
        with db.pg.connection(timeout=db.pg_wait_seconds) as conn:
            conn.autocommit = True
            try:
                conn.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_totals')
                conn.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY v_player_board')
            finally:
                conn.autocommit = False
    except Exception:
        log.exception('Refreshing v_player_totals failed; it refreshes on the next import')
