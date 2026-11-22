from fastapi import APIRouter, Depends, Request

from .. import endgames, search
from ..db import Databases
from ..deps import CurrentUser, get_db, optional_user
from ..games import CARD_PROJECTION, build_summary, move_docs, summary_rows

router = APIRouter(prefix='/api/endgames', tags=['endgames'])


@router.get('')
def list_families(request: Request, db: Databases = Depends(get_db)):
    # Every family with its game count and most common exact types: one MongoDB aggregation over the
    # endgame index (app/endgames.py), kept for a minute
    search.check_keys(request.query_params, set())
    return endgames.families(db)


@router.get('/games')
def list_games(request: Request, db: Databases = Depends(get_db), user: CurrentUser | None = Depends(optional_user)):
    # One page of a family or of one exact type. MongoDB picks the ids from the endgame index; the cards
    # are then built exactly as for GET /api/games (PostgreSQL record + MongoDB last move)
    family, exact, after, limit = endgames.parse(request.query_params, search.PAGE_DEFAULT, search.PAGE_MAX)
    ids, total, next_cursor = endgames.page_ids(db, family, exact, after, limit)
    with db.transaction() as conn:
        rows = summary_rows(conn, ids)
    docs = move_docs(db, ids, CARD_PROJECTION)
    user_id = user.id if user else None
    items = [build_summary(rows[game_id], docs.get(game_id), user_id) for game_id in ids if game_id in rows]
    return {'items': items, 'total': total, 'nextCursor': next_cursor}
