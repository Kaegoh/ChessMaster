import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, Field

from .. import analysis, explorer, search, uploads
from ..db import Databases, pg_execute, pg_one
from ..deps import CurrentUser, get_db, optional_user, require_user
from ..errors import ApiError
from ..timing import timed
from .playlists import playlists_with_game
from ..games import (CARD_PROJECTION, DETAIL_PROJECTION, build_detail, build_summary, evaluations, move_docs,
                     original_pgn, summary_rows)

log = logging.getLogger('chessmaster')
router = APIRouter(prefix='/api/games', tags=['games'])

GAME_ID_MAX = 64


def _timeout() -> ApiError:
    return ApiError(503, 'query_timeout', 'The search took too long. Add more filters and try again.')


@router.get('')
def list_games(request: Request, db: Databases = Depends(get_db), user: CurrentUser | None = Depends(optional_user)):
    req = search.parse_page_request(request.query_params)
    search.late_position_ids(db.mongo, req.filters)
    try:
        with db.transaction() as conn:
            search.set_timeout(conn)
            where = search.build_where(conn, req.filters)
            if where is None:
                return {'items': [], 'total': 0 if req.cursor is None else None, 'nextCursor': None}
            # Exact total once, on the first page; computed first so length sorts can use it
            total = search.count_games(conn, where, capped=False) if req.cursor is None else None
            ids, next_cursor = search.page_ids(conn, where, req, total)
            search.time_left(conn)
            rows = summary_rows(conn, ids)
    except pg_errors.QueryCanceled:
        raise _timeout() from None
    docs = move_docs(db, ids, CARD_PROJECTION)
    user_id = user.id if user else None
    items = [build_summary(rows[game_id], docs.get(game_id), user_id) for game_id in ids if game_id in rows]
    return {'items': items, 'total': total, 'nextCursor': next_cursor}


@router.get('/count')
def count_games(request: Request, db: Databases = Depends(get_db)):
    filters = search.parse_count_request(request.query_params)
    search.late_position_ids(db.mongo, filters)
    try:
        with db.transaction() as conn:
            search.set_timeout(conn)
            where = search.build_where(conn, filters)
            n = 0 if where is None else search.count_games(conn, where, capped=True)
    except pg_errors.QueryCanceled:
        raise _timeout() from None
    capped = n > search.COUNT_CAP
    return {'total': search.COUNT_CAP if capped else n, 'capped': capped}


@router.get('/{game_id}/playlists')
def game_playlists(game_id: str, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    # The signed-in user's playlists that contain the game
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game not found')
    with db.transaction() as conn:
        if not summary_rows(conn, [game_id]):
            raise ApiError(404, 'not_found', 'Game not found')
        return playlists_with_game(conn, game_id, user)


@router.get('/{game_id}/pgn')
def game_pgn(game_id: str, db: Databases = Depends(get_db)):
    # The PGN as imported or submitted; later edits to an upload's SQL record are not in it
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game not found')
    with db.transaction() as conn:
        if not summary_rows(conn, [game_id]):
            raise ApiError(404, 'not_found', 'Game not found')
    pgn = original_pgn(db, game_id)
    if pgn is None:
        log.error('Ready game %s has no stored PGN', game_id)
        raise ApiError(404, 'not_found', 'PGN not found for this game')
    # Ids are letters and digits; anything else is replaced so the header stays valid
    name = ''.join(c if c.isascii() and (c.isalnum() or c in '-_') else '_' for c in game_id)
    return Response(pgn.encode('utf-8'), headers={
        'Content-Type': 'application/x-chess-pgn; charset=utf-8',
        'Content-Disposition': f'attachment; filename="{name}.pgn"',
    })


@router.get('/{game_id}/analysis')
def game_analysis(game_id: str, db: Databases = Depends(get_db)):
    # Move judgements, accuracy, ACPL and time per move, computed by one MongoDB aggregation (app/analysis.py).
    # A game with neither engine scores nor clocks returns the same shape with nulls, not an error
    _check_game_id(game_id)
    with db.transaction() as conn:
        if not summary_rows(conn, [game_id]):
            raise ApiError(404, 'not_found', 'Game not found')
    return analysis.game_analysis(db, game_id)


@router.get('/{game_id}')
def get_game(game_id: str, db: Databases = Depends(get_db), user: CurrentUser | None = Depends(optional_user)):
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game not found')
    with db.transaction() as conn:
        rows = summary_rows(conn, [game_id])
    row = rows.get(game_id)
    if row is None:
        raise ApiError(404, 'not_found', 'Game not found')
    doc = move_docs(db, [game_id], DETAIL_PROJECTION).get(game_id)
    if doc is None:
        log.error('Ready game %s has no game_moves document', game_id)
        raise ApiError(500, 'data_inconsistent', 'The moves for this game are missing')
    detail = build_detail(row, doc, user.id if user else None)
    # Only analysed games have scores; the flag saves a MongoDB lookup for the other nine in ten
    detail['evaluations'] = evaluations(db, game_id, len(detail['moves'])) if row['analysis_available'] else None
    return detail


class EditBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    white: str | None = Field(default=None, max_length=uploads.NAME_MAX + 50)
    black: str | None = Field(default=None, max_length=uploads.NAME_MAX + 50)
    result: Literal['1-0', '0-1', '1/2-1/2', '*'] | None = None
    playedAt: datetime | None = None


def _clean_name(field: str, value: str | None) -> str:
    # Same rule as upload: '?' and '-' mean unknown in PGN, so they are not names
    name = (value or '').strip()
    if name in ('', '?', '-') or len(name) > uploads.NAME_MAX or not name.isprintable():
        raise ApiError(422, 'validation', f'{field}: 1 to {uploads.NAME_MAX} printable characters')
    return name


def _check_game_id(game_id: str) -> None:
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game not found')


@router.patch('/{game_id}')
def edit_game(game_id: str, body: EditBody, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    # Corrects the SQL record of an upload; the uploaded PGN in MongoDB stays as submitted
    _check_game_id(game_id)
    given = body.model_fields_set
    if not given:
        raise ApiError(422, 'validation', 'Nothing to change')
    names = {color: _clean_name(color, getattr(body, color)) for color in ('white', 'black') if color in given}
    if 'result' in given and body.result is None:
        raise ApiError(422, 'validation', 'result: required when given')
    if body.playedAt is not None:
        if body.playedAt.tzinfo is None:
            raise ApiError(422, 'validation', 'playedAt: include a time zone, for example Z')
        if not uploads.importer.UPLOAD_EARLIEST <= body.playedAt <= datetime.now(timezone.utc) + timedelta(days=1):
            raise ApiError(422, 'validation', 'playedAt: between the year 1000 and today')
    with db.transaction() as conn:
        row = pg_one(conn, 'SELECT source, uploaded_by, import_state FROM games WHERE game_id = %s FOR UPDATE',
                     (game_id,))
        if row is None or row['import_state'] != 'ready':
            raise ApiError(404, 'not_found', 'Game not found')
        if user.role != 'superuser' and row['uploaded_by'] != user.id:
            raise ApiError(403, 'forbidden', 'Only the uploader or a superuser can edit this game')
        if row['source'] != 'upload':
            # Dataset players are shared by many games, so their records are not edited per game
            raise ApiError(403, 'forbidden', 'Only uploaded games can be edited')
        deltas = None
        if 'result' in given:
            mate = pg_one(conn, 'SELECT ends_in_mate FROM game_endings WHERE game_id = %s', (game_id,))
            if mate is not None and mate['ends_in_mate']:
                with timed('mongo'):
                    doc = db.mongo.game_moves.find_one({'_id': game_id}, {'moves': {'$slice': -1}})
                if not doc or not doc.get('moves'):
                    raise ApiError(500, 'data_inconsistent', 'The moves for this game are missing')
                winner = '1-0' if doc['moves'][-1]['color'] == 'white' else '0-1'
                if body.result != winner:
                    raise ApiError(422, 'validation', f'result: the game ends in checkmate, so it must be {winner}')
            # Explorer counts move from the old result to the new one. The move is recorded in this
            # transaction and applied after it commits, so a failed commit changes neither database
            deltas = explorer.game_deltas(db.mongo, conn, [game_id], -1)
            if deltas is not None:
                deltas = explorer.game_deltas(db.mongo, conn, [game_id], +1, deltas, result=body.result)
            try:
                explorer.record(conn, game_id, 'edit', deltas)
            except explorer.CountsUnavailable:
                raise ApiError(503, 'unavailable', 'The game store is not reachable; try again') from None
            pg_execute(conn, 'UPDATE games SET result = %s WHERE game_id = %s', (body.result, game_id))
        if 'playedAt' in given:
            pg_execute(conn, 'UPDATE games SET played_at = %s WHERE game_id = %s', (body.playedAt, game_id))
        for color, name in names.items():
            # Each upload has its own player rows, so renaming touches only this game
            pg_execute(conn, "UPDATE players p SET username = %s FROM game_player gp WHERE gp.game_id = %s"
                             " AND gp.color = %s AND gp.player_id = p.player_id AND p.source = 'upload'",
                       (name, game_id, color))
        rows = summary_rows(conn, [game_id])
    if 'result' in given:
        explorer.drain(db)
    doc = move_docs(db, [game_id], CARD_PROJECTION).get(game_id)
    return build_summary(rows[game_id], doc, user.id)


@router.delete('/{game_id}', status_code=204)
def delete_game(game_id: str, background: BackgroundTasks, db: Databases = Depends(get_db),
                user: CurrentUser = Depends(require_user)):
    _check_game_id(game_id)
    source = uploads.delete_game(db, game_id, user)
    if source is not None and source != 'upload':
        # A superuser removed a dataset game: the player list totals change
        background.add_task(uploads.refresh_player_totals, db)
    return Response(status_code=204)
