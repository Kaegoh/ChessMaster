from fastapi import APIRouter, Depends, Request

from .. import explorer
from ..db import Databases
from ..deps import CurrentUser, get_db, optional_user
from ..games import CARD_PROJECTION, build_summary, move_docs, summary_rows

router = APIRouter(prefix='/api/explorer', tags=['explorer'])


@router.get('')
def explore(request: Request, db: Databases = Depends(get_db), user: CurrentUser | None = Depends(optional_user)):
    q = explorer.parse(request.query_params)
    with db.transaction() as conn:
        result = explorer.tally(db, conn, q)
        rows = summary_rows(conn, result['top'])
    quality = explorer.move_quality(db.mongo, q.key, result['tallies'])
    docs = move_docs(db, list(rows), CARD_PROJECTION)
    cards = {g: build_summary(row, docs.get(g), user.id if user else None) for g, row in rows.items()}
    return explorer.response(q, result, cards, quality)
