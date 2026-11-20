import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from .. import uploads
from ..db import Databases, pg_execute
from ..deps import CurrentUser, get_db, require_user
from ..timing import timed
from ..games import CARD_PROJECTION, build_summary, move_docs, summary_rows

log = logging.getLogger('chessmaster')
router = APIRouter(prefix='/api/uploads', tags=['uploads'])

LIST_MAX = 1000


class UploadBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    pgn: str = Field(min_length=1, max_length=uploads.MAX_BYTES)
    dryRun: bool = False


def summaries(db: Databases, ids: list[str], user_id: int) -> dict[str, dict]:
    with db.transaction() as conn:
        rows = summary_rows(conn, ids)
    docs = move_docs(db, list(rows), CARD_PROJECTION)
    return {game_id: build_summary(row, docs.get(game_id), user_id) for game_id, row in rows.items()}


@router.post('')
def upload(body: UploadBody, db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    # Parse and validate every game before taking a database connection
    prepared_games = [uploads.prepare(game, raw, user.id) for game, raw in uploads.split_records(body.pgn)]
    results, seen = [], set()
    with uploads.writer(db) as conn:
        for index, (prepared, message) in enumerate(prepared_games):
            if prepared is None:
                results.append({'index': index, 'status': 'invalid', 'message': message})
                continue
            digest = prepared[0]['content_hash']
            if body.dryRun:
                # Nothing is stored: report what an upload would do
                if digest in seen:
                    results.append({'index': index, 'status': 'duplicate', 'message': 'Repeated in this upload'})
                    continue
                seen.add(digest)
                with timed('pg'), conn.transaction():
                    found = uploads.existing_copy(conn, prepared, user.id)
                if found is not None and found[0] in ('dataset', 'ready'):
                    message = 'Already in the database (Lichess game)' if found[0] == 'dataset' else 'You already uploaded this game'
                    results.append({'index': index, 'status': 'duplicate', 'message': message, 'gameId': found[1]})
                else:
                    results.append({'index': index, 'status': 'ok'})
                continue
            try:
                status, game_id, message = uploads.store(db, conn, prepared, user.id)
            except uploads.importer.ImportConflict as error:
                status, game_id, message = 'invalid', None, str(error)
            except uploads.ApiError:
                raise
            except Exception:
                # Report it per game so games already stored are still reported; resending is safe
                log.exception('Upload of game %s failed', index)
                status, game_id, message = 'invalid', None, 'Not stored because of a server error; try again'
            entry = {'index': index, 'status': status, 'gameId': game_id}
            if message:
                entry['message'] = message
            results.append(entry)
    cards = summaries(db, [r['gameId'] for r in results if r.get('gameId')], user.id)
    for entry in results:
        game_id = entry.pop('gameId', None)
        if game_id in cards:
            entry['game'] = cards[game_id]
    return {'results': results}


@router.get('')
def my_uploads(db: Databases = Depends(get_db), user: CurrentUser = Depends(require_user)):
    with db.transaction() as conn:
        ids = [row['game_id'] for row in pg_execute(
            conn, "SELECT game_id FROM games WHERE uploaded_by = %s AND source = 'upload' AND import_state = 'ready'"
                  ' ORDER BY imported_at DESC, game_id DESC LIMIT %s', (user.id, LIST_MAX)).fetchall()]
    cards = summaries(db, ids, user.id)
    return [cards[game_id] for game_id in ids if game_id in cards]
