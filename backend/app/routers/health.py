from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from ..db import Databases, pg_one
from ..deps import get_db
from ..timing import timed

router = APIRouter(prefix='/api', tags=['health'])


@router.get('/health')
def health(db: Databases = Depends(get_db)):
    # Report each store separately so a stopped server is easy to spot
    status = {}
    try:
        with db.transaction() as conn:
            pg_one(conn, 'SELECT 1 AS ok')
        status['postgres'] = 'ok'
    except Exception:
        status['postgres'] = 'unavailable'
    try:
        with timed('mongo'):
            db.mongo.command('ping')
        status['mongo'] = 'ok'
    except Exception:
        status['mongo'] = 'unavailable'
    code = 200 if all(value == 'ok' for value in status.values()) else 503
    return JSONResponse(status, status_code=code)
