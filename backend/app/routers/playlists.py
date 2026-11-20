from fastapi import APIRouter, Depends, Request, Response
from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, Field

from ..db import Databases, pg_execute, pg_one
from ..deps import CurrentUser, get_db, require_user
from ..errors import ApiError
from ..games import CARD_PROJECTION, _iso, build_summary, move_docs, summary_rows

router = APIRouter(prefix='/api/playlists', tags=['playlists'])

NAME_MAX = 100
NOTE_MAX = 2000
DESCRIPTION_MAX = 500
OPENINGS = 3
CONTAINING_MAX = 100
COLUMNS = 'playlist_id, user_id, name, description, created_at, updated_at'
PREVIEW = 3
GAME_ID_MAX = 64


class NameBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=NAME_MAX + 50)


class CreateBody(NameBody):
    gameId: str | None = Field(default=None, min_length=1, max_length=GAME_ID_MAX)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX + 50)


class EditBody(BaseModel):
    # Rename, change the description, or both; a blank description clears it
    model_config = ConfigDict(extra='forbid')
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX + 50)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX + 50)


class NoteBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    note: str | None = Field(default=None, max_length=NOTE_MAX)


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > NAME_MAX or '\x00' in cleaned:
        raise ApiError(422, 'validation', f'name: 1 to {NAME_MAX} characters')
    return cleaned


def _clean_description(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = text.strip()
    if len(cleaned) > DESCRIPTION_MAX or '\x00' in cleaned:
        raise ApiError(422, 'validation', f'description: at most {DESCRIPTION_MAX} characters')
    return cleaned or None


def _clean_note(note: str | None) -> str | None:
    if note is None:
        return None
    if '\x00' in note:
        raise ApiError(422, 'validation', 'note: invalid character')
    # An empty or blank note clears it
    return note if note.strip() else None


def _playlist_id(raw: str) -> int:
    # Ids are positive bigints; anything else cannot name a playlist
    if not raw.isascii() or not raw.isdigit() or len(raw) > 18:
        raise ApiError(404, 'not_found', 'Playlist not found')
    return int(raw)


def _owned(conn, playlist_id: int, user: CurrentUser, lock: bool = False) -> dict:
    # Owner or superuser; anyone else gets 404 so other users' playlists are not revealed
    row = pg_one(conn, f'SELECT {COLUMNS} FROM playlist WHERE playlist_id = %s'
                       + (' FOR UPDATE' if lock else ''), (playlist_id,))
    if row is None or (row['user_id'] != user.id and user.role != 'superuser'):
        raise ApiError(404, 'not_found', 'Playlist not found')
    return row


def _ready_game(conn, game_id: str) -> None:
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game not found')
    # Share lock: the game cannot be deleted while it is being added
    row = pg_one(conn, "SELECT 1 FROM games WHERE game_id = %s AND import_state = 'ready' FOR SHARE", (game_id,))
    if row is None:
        raise ApiError(404, 'not_found', 'Game not found')


def _playlist_out(row: dict) -> dict:
    return {'id': str(row['playlist_id']), 'name': row['name'], 'description': row['description'] or '',
            'createdAt': _iso(row['created_at']), 'updatedAt': _iso(row['updated_at'])}


def _summaries(db: Databases, rows: dict[str, dict], ids: list[str], user_id: int) -> dict[str, dict]:
    # Game cards for ids in rows, with one MongoDB fetch for all of them
    docs = move_docs(db, ids, CARD_PROJECTION)
    return {game_id: build_summary(rows[game_id], docs.get(game_id), user_id) for game_id in ids if game_id in rows}


def _name_taken() -> ApiError:
    return ApiError(409, 'playlist_name_taken', 'You already have a playlist with this name')


@router.get('')
def list_playlists(db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    with db.transaction() as conn:
        playlists = pg_execute(conn, """
            SELECT p.playlist_id, p.user_id, p.name, p.description, p.created_at, p.updated_at,
                   count(pg.game_id) AS game_count,
                   count(pg.note) AS note_count,
                   count(*) FILTER (WHERE g.result = '1-0') AS white,
                   count(*) FILTER (WHERE g.result = '1/2-1/2') AS draws,
                   count(*) FILTER (WHERE g.result = '0-1') AS black,
                   (array_agg(pg.game_id ORDER BY pg.added_at DESC, pg.game_id)
                        FILTER (WHERE pg.game_id IS NOT NULL))[1:%(preview)s] AS preview
            FROM playlist p
            LEFT JOIN playlist_game pg ON pg.playlist_id = p.playlist_id
            LEFT JOIN games g ON g.game_id = pg.game_id
            WHERE p.user_id = %(user)s
            GROUP BY p.playlist_id ORDER BY p.created_at DESC, p.playlist_id DESC
        """, {'user': user.id, 'preview': PREVIEW}).fetchall()
        # Most saved opening families of each playlist: ranked inside the playlist with a window function
        families = pg_execute(conn, """
            SELECT playlist_id, family, games FROM (
                SELECT pg.playlist_id, btrim(split_part(o.name, ':', 1)) AS family, count(*) AS games,
                       row_number() OVER (PARTITION BY pg.playlist_id
                                          ORDER BY count(*) DESC, btrim(split_part(o.name, ':', 1))) AS place
                FROM playlist p
                JOIN playlist_game pg ON pg.playlist_id = p.playlist_id
                JOIN games g ON g.game_id = pg.game_id
                JOIN opening o ON o.opening_id = g.opening_id
                WHERE p.user_id = %(user)s
                GROUP BY pg.playlist_id, 2
            ) ranked WHERE place <= %(top)s ORDER BY playlist_id, place
        """, {'user': user.id, 'top': OPENINGS}).fetchall()
        ids = sorted({game_id for p in playlists for game_id in (p['preview'] or [])})
        rows = summary_rows(conn, ids)
    cards = _summaries(db, rows, ids, user.id)
    openings: dict[int, list[dict]] = {}
    for f in families:
        openings.setdefault(f['playlist_id'], []).append({'name': f['family'], 'games': f['games']})
    return [dict(_playlist_out(p), gameCount=p['game_count'], noteCount=p['note_count'],
                 results={'white': p['white'], 'draws': p['draws'], 'black': p['black']},
                 openings=openings.get(p['playlist_id'], []),
                 preview=[cards[game_id] for game_id in (p['preview'] or []) if game_id in cards]) for p in playlists]


@router.get('/containing')
def playlists_containing(request: Request, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    # For a page of games: which of the user's playlists each one is in, so rows can show a filled bookmark
    if set(request.query_params) - {'gameIds'} or len(request.query_params.getlist('gameIds')) != 1:
        raise ApiError(422, 'validation', 'gameIds: one comma separated list')
    ids = [part for part in request.query_params['gameIds'].split(',') if part]
    if not 1 <= len(ids) <= CONTAINING_MAX or any(len(i) > GAME_ID_MAX or '\x00' in i for i in ids):
        raise ApiError(422, 'validation', f'gameIds: 1 to {CONTAINING_MAX} game ids')
    with db.transaction() as conn:
        rows = pg_execute(conn, 'SELECT pg.game_id, pg.playlist_id FROM playlist p JOIN playlist_game pg'
                                ' ON pg.playlist_id = p.playlist_id WHERE p.user_id = %s AND pg.game_id = ANY(%s)'
                                ' ORDER BY pg.playlist_id', (user.id, ids)).fetchall()
    saved: dict[str, list[str]] = {}
    for r in rows:
        saved.setdefault(r['game_id'], []).append(str(r['playlist_id']))
    return saved


@router.post('', status_code=201)
def create_playlist(body: CreateBody, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    name = _clean_name(body.name)
    description = _clean_description(body.description)
    try:
        with db.transaction() as conn:
            row = pg_one(conn, 'INSERT INTO playlist (user_id, name, description) VALUES (%s, %s, %s)'
                               f' RETURNING {COLUMNS}', (user.id, name, description))
            if body.gameId is not None:
                _ready_game(conn, body.gameId)
                pg_execute(conn, 'INSERT INTO playlist_game (playlist_id, game_id) VALUES (%s, %s)',
                           (row['playlist_id'], body.gameId))
    except pg_errors.UniqueViolation:
        raise _name_taken() from None
    return _playlist_out(row)


@router.get('/{playlist_id}')
def get_playlist(playlist_id: str, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    pid = _playlist_id(playlist_id)
    with db.transaction() as conn:
        row = _owned(conn, pid, user)
        items = pg_execute(conn, 'SELECT game_id, note, added_at FROM playlist_game WHERE playlist_id = %s'
                                 ' ORDER BY added_at DESC, game_id', (pid,)).fetchall()
        ids = [item['game_id'] for item in items]
        rows = summary_rows(conn, ids)
    cards = _summaries(db, rows, ids, user.id)
    return dict(_playlist_out(row), items=[
        {'game': cards[item['game_id']], 'note': item['note'] or '', 'addedAt': _iso(item['added_at'])}
        for item in items if item['game_id'] in cards])


@router.patch('/{playlist_id}')
def rename_playlist(playlist_id: str, body: EditBody, db: Databases = Depends(get_db),
                    user: CurrentUser = Depends(require_user)):
    pid = _playlist_id(playlist_id)
    given = body.model_fields_set
    if not given or ('name' in given and body.name is None):
        raise ApiError(422, 'validation', 'Give a name, a description or both')
    try:
        with db.transaction() as conn:
            current = _owned(conn, pid, user, lock=True)
            name = _clean_name(body.name) if 'name' in given else current['name']
            description = (_clean_description(body.description or '') if 'description' in given
                           else current['description'])
            row = pg_one(conn, 'UPDATE playlist SET name = %s, description = %s WHERE playlist_id = %s'
                               f' RETURNING {COLUMNS}', (name, description, pid))
    except pg_errors.UniqueViolation:
        raise _name_taken() from None
    return _playlist_out(row)


@router.delete('/{playlist_id}', status_code=204)
def delete_playlist(playlist_id: str, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    pid = _playlist_id(playlist_id)
    with db.transaction() as conn:
        _owned(conn, pid, user, lock=True)
        # Entries and their notes go with the playlist (ON DELETE CASCADE); games are untouched
        pg_execute(conn, 'DELETE FROM playlist WHERE playlist_id = %s', (pid,))
    return Response(status_code=204)


@router.put('/{playlist_id}/games/{game_id}')
def put_entry(playlist_id: str, game_id: str, body: NoteBody | None = None, db: Databases = Depends(get_db),
              user: CurrentUser = Depends(require_user)):
    pid = _playlist_id(playlist_id)
    note_given = body is not None and 'note' in body.model_fields_set
    note = _clean_note(body.note) if note_given else None
    with db.transaction() as conn:
        _owned(conn, pid, user, lock=True)
        _ready_game(conn, game_id)
        # Adds the game, or updates the note of an existing entry; an omitted note keeps the stored one
        item = pg_one(conn, """
            INSERT INTO playlist_game (playlist_id, game_id, note) VALUES (%(p)s, %(g)s, %(note)s)
            ON CONFLICT (playlist_id, game_id) DO UPDATE
                SET note = CASE WHEN %(given)s THEN EXCLUDED.note ELSE playlist_game.note END
            RETURNING game_id, note, added_at
        """, {'p': pid, 'g': game_id, 'note': note, 'given': note_given})
        rows = summary_rows(conn, [game_id])
    card = _summaries(db, rows, [game_id], user.id)[game_id]
    return {'game': card, 'note': item['note'] or '', 'addedAt': _iso(item['added_at'])}


@router.delete('/{playlist_id}/games/{game_id}', status_code=204)
def delete_entry(playlist_id: str, game_id: str, db: Databases = Depends(get_db),
                 user: CurrentUser = Depends(require_user)):
    pid = _playlist_id(playlist_id)
    if not 0 < len(game_id) <= GAME_ID_MAX or '\x00' in game_id:
        raise ApiError(404, 'not_found', 'Game is not in this playlist')
    with db.transaction() as conn:
        _owned(conn, pid, user, lock=True)
        # Removes only this membership and its note, never the game
        gone = pg_one(conn, 'DELETE FROM playlist_game WHERE playlist_id = %s AND game_id = %s RETURNING 1',
                      (pid, game_id))
    if gone is None:
        raise ApiError(404, 'not_found', 'Game is not in this playlist')
    return Response(status_code=204)


def playlists_with_game(conn, game_id: str, user: CurrentUser) -> list[str]:
    rows = pg_execute(conn, 'SELECT p.playlist_id FROM playlist p JOIN playlist_game pg'
                            ' ON pg.playlist_id = p.playlist_id WHERE p.user_id = %s AND pg.game_id = %s'
                            ' ORDER BY p.playlist_id', (user.id, game_id)).fetchall()
    return [str(row['playlist_id']) for row in rows]
