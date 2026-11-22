# Endgame types, read from MongoDB game_moves.endgame (migration 006, schema_version 2).
# The label is written by the importers, the upload path and database/importer/backfill_endgames.py through
# database/importer/endgames.py; this module only reads it. A schema_version 1 document has no endgame
# field: it gets no label and is absent from the lists until the backfill upgrades it.
import base64
import binascii
import json
import re
import sys
import time
from pathlib import Path

from bson.max_key import MaxKey
from pymongo.errors import OperationFailure, PyMongoError

from .db import Databases
from .errors import ApiError
from .timing import timed

# Family names and rules shared with the importer and the backfill
IMPORTER_DIR = Path(__file__).resolve().parents[2] / 'database' / 'importer'
if str(IMPORTER_DIR) not in sys.path:
    sys.path.append(str(IMPORTER_DIR))
import endgames as rules  # noqa: E402

INDEX = 'endgame_family_type'  # {endgame.family, endgame.type, _id}, only documents with an endgame
PENDING_INDEX = 'schema_v1_pending'  # only schema_version 1 documents
TYPES_SHOWN = 12
TYPE_RE = re.compile(r'^KQ*R*B*N*P* v KQ*R*B*N*P*$')
TYPE_MAX = 40
CURSOR_MAX = 300
# The counts scan every index entry (one per game with an endgame), about 0.2 s on 1M games, so the answer
# is kept for a short time per process; an upload or delete shows in the counts within this many seconds
CACHE_SECONDS = 60


def label(doc: dict | None) -> dict | None:
    # {family, type} for a card, None when the game did not reach an endgame or the document is version 1
    value = doc.get('endgame') if doc else None
    if not isinstance(value, dict) or 'family' not in value or 'type' not in value:
        return None
    return {'family': value['family'], 'type': value['type']}


def _unavailable(error: Exception) -> ApiError:
    if isinstance(error, OperationFailure):
        # Most likely the hinted index is missing: migration 006 has not been applied
        return ApiError(503, 'unavailable', 'Endgame types are not set up on this database (MongoDB migration 006)')
    return ApiError(503, 'unavailable', 'The game store is not reachable; try again')


def counts_pipeline(types_shown: int = TYPES_SHOWN) -> list[dict]:
    # Games per (family, type) from the index alone, then per family: total, number of types, most common types.
    # The match is "family is a string" written as a range, which the index keys answer; {$exists: true} names
    # the same documents but makes MongoDB fetch each one (20 s instead of 0.2 s on 1M games)
    return [
        {'$match': {'endgame.family': {'$gte': ''}}},
        {'$group': {'_id': {'family': '$endgame.family', 'type': '$endgame.type'}, 'games': {'$sum': 1}}},
        {'$group': {
            '_id': '$_id.family',
            'games': {'$sum': '$games'},
            'typeCount': {'$sum': 1},
            'types': {'$topN': {'n': types_shown, 'sortBy': {'games': -1, '_id.type': 1},
                                'output': {'type': '$_id.type', 'games': '$games'}}},
        }},
    ]


def families(db: Databases) -> dict:
    cached = getattr(db, 'endgame_families', None)
    if cached is not None and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        with timed('mongo'):
            rows = {row['_id']: row for row in db.mongo.game_moves.aggregate(counts_pipeline(), hint=INDEX)}
            # Documents the backfill has not reached yet; 0 once it has finished
            unlabelled = db.mongo.game_moves.count_documents({'schema_version': 1}, hint=PENDING_INDEX)
    except PyMongoError as error:
        raise _unavailable(error) from None
    listed = []
    for family in rules.FAMILIES:
        row = rows.get(family)
        listed.append({'family': family, 'games': row['games'] if row else 0,
                       'typeCount': row['typeCount'] if row else 0, 'types': row['types'] if row else []})
    result = {'total': sum(item['games'] for item in listed), 'unlabelled': unlabelled, 'families': listed}
    db.endgame_families = (time.monotonic(), result)
    return result


def _invalid(message: str) -> ApiError:
    return ApiError(422, 'validation', message)


def _encode(family: str, exact: str | None, last_type: str, last_id: str) -> str:
    raw = json.dumps({'f': family, 't': exact, 'k': last_type, 'i': last_id}, separators=(',', ':'))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')


def _decode(token: str, family: str, exact: str | None) -> tuple[str, str]:
    bad = _invalid('cursor: invalid or from a different list')
    if len(token) > CURSOR_MAX:
        raise bad
    try:
        data = json.loads(base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise bad from None
    if not isinstance(data, dict) or set(data) != {'f', 't', 'k', 'i'} or data['f'] != family or data['t'] != exact:
        raise bad
    last_type, last_id = data['k'], data['i']
    if not isinstance(last_type, str) or not TYPE_RE.fullmatch(last_type) or len(last_type) > TYPE_MAX:
        raise bad
    if not isinstance(last_id, str) or not 0 < len(last_id) <= 64 or '\x00' in last_id:
        raise bad
    if exact is not None and last_type != exact:
        raise bad
    return last_type, last_id


def parse(params, page_default: int, page_max: int) -> tuple[str, str | None, tuple[str, str] | None, int]:
    for key in params.keys():
        if key not in ('family', 'type', 'cursor', 'limit'):
            raise _invalid(f'{key}: unknown parameter')
    for key in ('family', 'type', 'cursor', 'limit'):
        if len(params.getlist(key)) > 1:
            raise _invalid(f'{key}: given more than once')
    family = params.get('family')
    if family not in rules.FAMILIES:
        raise _invalid('family: one of ' + ', '.join(rules.FAMILIES))
    exact = params.get('type')
    if exact is not None and (len(exact) > TYPE_MAX or not TYPE_RE.fullmatch(exact)):
        raise _invalid('type: two material signatures such as "KRPP v KRP"')
    limit = params.get('limit')
    if limit is None:
        size = page_default
    elif not re.fullmatch(r'[0-9]{1,3}', limit) or not 1 <= int(limit) <= page_max:
        raise _invalid(f'limit: whole number from 1 to {page_max}')
    else:
        size = int(limit)
    token = params.get('cursor')
    return family, exact, None if token is None else _decode(token, family, exact), size


def page_ids(db: Databases, family: str, exact: str | None, after: tuple[str, str] | None,
             limit: int) -> tuple[list[str], int | None, str | None]:
    # Ids in index order (type, then game id) between two index keys, so a page costs limit + 2 index
    # entries wherever it starts. The exact total comes with the first page only, as in GET /api/games.
    # The same type can occur in two families (bishops on like or unlike squares), so both are in the key
    match = {'endgame.family': family}
    if exact is not None:
        match['endgame.type'] = exact
    low = {'endgame.family': family, 'endgame.type': after[0] if after else exact or '', '_id': after[1] if after else ''}
    high = {'endgame.family': family, 'endgame.type': exact if exact is not None else MaxKey(), '_id': MaxKey()}
    try:
        with timed('mongo'):
            total = db.mongo.game_moves.count_documents(match, hint=INDEX) if after is None else None
            # The two keys bound the scan, so no filter is needed and the ids come from the index keys alone.
            # min is inclusive: the cursor's own entry is read again and dropped
            rows = list(db.mongo.game_moves.find({}, {'_id': 1, 'endgame.type': 1}, hint=INDEX, min=low, max=high)
                        .limit(limit + 2))
    except PyMongoError as error:
        raise _unavailable(error) from None
    if after is not None:
        rows = [row for row in rows if (row['endgame']['type'], row['_id']) != after]
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = _encode(family, exact, rows[-1]['endgame']['type'], rows[-1]['_id'])
    return [row['_id'] for row in rows], total, next_cursor
