import base64
import binascii
import json
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from psycopg import errors as pg_errors
from pymongo.errors import ExecutionTimeout

from .chess_rules import speed_sql
from .db import pg_execute, pg_one
from .errors import ApiError
from .timing import timed
from .moves import (POSITION_EARLY_PLIES, TOKEN_MAX_PLIES, move_token, normalise_san, parse_fen_position,
                    parse_line, position_hash)

PAGE_DEFAULT = 8
PAGE_MAX = 50
COUNT_CAP = 10_000
STATEMENT_TIMEOUT = '5s'

RESULTS = {'1-0', '0-1', '1/2-1/2', '*'}
TIME_CLASSES = {'bullet', 'blitz', 'rapid', 'classical'}
SORTS = {'newest', 'rating', 'shortest', 'longest'}
LENGTH_SORTS = {'shortest': 'ASC', 'longest': 'DESC'}
SIDES = {'either', 'white', 'black'}
RATING_OF = {'avg', 'white', 'black'}

FILTER_KEYS = {
    'player', 'side', 'opponent', 'opening', 'ecoFrom', 'ecoTo', 'ratingMin', 'ratingMax',
    'ratingOf', 'dateFrom', 'dateTo', 'timeClass', 'timeControl', 'result', 'analysed', 'uploaded',
    'line', 'turn', 'turnColor', 'turnMove', 'fen', 'movesMin', 'movesMax', 'endedBy', 'text', 'exact',
}
PAGE_KEYS = {'sort', 'limit', 'cursor'}
ECO_RE = re.compile(r'^[A-E][0-9]{0,2}$')
NOTATION_RE = re.compile(r'^([0-9]{1,5}\+[0-9]{1,3}|-)$')
RATING_LIMIT = 4000
NAME_MAX = 100
CURSOR_MAX = 512

# Top rated method choice. The walk follows the rating index from the top and is fastest when
# matches appear early. It is skipped when at least WALK_SKIP_LIMIT rows provably cannot match,
# and cancelled after WALK_BUDGET otherwise, falling back to collect (matching games, then sort)
WALK_SKIP_LIMIT = 50_000
WALK_BUDGET = '500ms'
# Length sorts walk game_move_tokens_length the same way; a walk past LENGTH_WALK_BUDGET means matches are
# sparse in length order, so the matching games are collected and sorted instead
LENGTH_WALK_BUDGET = '200ms'
# A first page whose exact total is at most this collects and sorts directly (rating and length sorts)
SMALL_TOTAL_MAX = 2_000
COLLECT_SORTS = {'rating', 'shortest', 'longest'}
# The cursor asks the next page to collect only when collecting this page was quick; a broad search that
# collected once (a cold walk past its budget) goes back to walking
COLLECT_STICKY_MS = 200
# Move filters use game_move_tokens (migration 006). Pages collect token matches through the GIN index
# when there are at most MOVE_GIN_MAX of them; otherwise the planner walks the sort order instead
MOVE_GIN_MAX = 20_000
TURN_MAX = (TOKEN_MAX_PLIES + 1) // 2
MOVES_EXISTS = ('EXISTS (SELECT 1 FROM game_move_tokens mt WHERE mt.game_id = g.game_id'
                ' AND mt.tokens @> %(move_tokens)s::int4[])')
MOVES_GIN = ('g.game_id = ANY(ARRAY(SELECT mt.game_id FROM game_move_tokens mt'
             ' WHERE mt.tokens @> %(move_tokens)s::int4[]))')
# Position filter: game_positions (migration 007) holds the positions after plies 0 to 20 and the final
# position; games reaching the position only later come from MongoDB (position_ply_lookup) as an id list
POSITIONS_EXISTS = ('EXISTS (SELECT 1 FROM game_positions gpos WHERE gpos.game_id = g.game_id'
                    ' AND gpos.hashes @> ARRAY[%(position)s::int8])')
POSITIONS_GIN = ('g.game_id = ANY(ARRAY(SELECT gpos.game_id FROM game_positions gpos'
                 ' WHERE gpos.hashes @> ARRAY[%(position)s::int8]) || %(position_late)s::text[])')
POSITIONS_OR_LATE = f'({POSITIONS_EXISTS} OR g.game_id = ANY(%(position_late)s::text[]))'
# Game length: full moves = ceil(plies / 2), from game_move_tokens.ply_count (every ready game has a row)
MOVES_LIMIT = 10_000
LENGTH_EXISTS = ('EXISTS (SELECT 1 FROM game_move_tokens ml WHERE ml.game_id = g.game_id'
                 ' AND ml.ply_count BETWEEN %(ply_low)s AND %(ply_high)s)')
LENGTH_COLLECT = ('g.game_id = ANY(ARRAY(SELECT ml.game_id FROM game_move_tokens ml'
                  ' WHERE ml.ply_count BETWEEN %(ply_low)s AND %(ply_high)s))')
# Free text: games where either player's username starts with the text or the opening name contains it,
# the union of the search box suggestions. At most MOVE_GIN_MAX candidate games are collected by id;
# otherwise one OR condition, whose player part PostgreSQL runs once as a hashed subplan
TEXT_MIN = 2
TEXT_COLLECT = ('g.game_id = ANY(ARRAY(SELECT tp.game_id FROM game_player tp WHERE tp.player_id = ANY(%(text_players)s::int8[])'
                ' UNION SELECT tg.game_id FROM games tg WHERE tg.opening_id = ANY(%(text_openings)s::int8[])))')
TEXT_OR = ('(g.opening_id = ANY(%(text_openings)s::int8[]) OR g.game_id IN'
           ' (SELECT tp.game_id FROM game_player tp WHERE tp.player_id = ANY(%(text_players)s::int8[])))')
# Pages walk a sort order, so they check each visited game's two players instead (the hashed form above
# made the planner materialise every matching game for the walk: 0.8 to 3.8 s per page on 1M). The int8[]
# casts match game_player.player_id, so the id list is hashed rather than scanned for every probed row
TEXT_OR_PROBE = ('(g.opening_id = ANY(%(text_openings)s::int8[]) OR EXISTS (SELECT 1 FROM game_player tp'
                 ' WHERE tp.game_id = g.game_id AND tp.player_id = ANY(%(text_players)s::int8[])))')
# How a game ended, the same rule as the card label (chess_rules.ended_by), from games.result,
# games.termination and game_endings.ends_in_mate (migration 009; every ready game has a row). One EXISTS
# holds every selected label: separate EXISTS joined by OR cannot become a join (2.9 s on 1M)
ENDED_BY = {'checkmate', 'resignation', 'time', 'draw', 'other'}
_DECISIVE = "g.result IN ('1-0', '0-1')"
ENDED_BY_TERMS = {
    'draw': "g.result = '1/2-1/2'",
    'checkmate': f'({_DECISIVE} AND e.ends_in_mate)',
    'time': f"({_DECISIVE} AND NOT e.ends_in_mate AND g.termination = 'Time forfeit')",
    'resignation': f"({_DECISIVE} AND NOT e.ends_in_mate AND g.termination = 'Normal')",
    # Termination can be NULL (uploads without the header), so IS DISTINCT FROM rather than NOT IN
    'other': (f"(g.result = '*' OR ({_DECISIVE} AND NOT e.ends_in_mate"
              " AND g.termination IS DISTINCT FROM 'Normal' AND g.termination IS DISTINCT FROM 'Time forfeit'))"),
}
# Conditions that already require a game_move_tokens row, so length sorts need no phase 2
TOKEN_ROW_PARTS = {MOVES_EXISTS, MOVES_GIN, LENGTH_EXISTS, LENGTH_COLLECT}
LATE_INDEX = 'position_ply_lookup'
LATE_MAX = 20_000
LATE_MS = 1000
RATING_KEY = '(SELECT max(r.rating) FROM game_player r WHERE r.game_id = g.game_id)'

# One participant row per game carries the higher rating; white wins ties
TOP_RATED_ROW = (
    'gp.rating IS NOT NULL AND NOT EXISTS (SELECT 1 FROM game_player o'
    ' WHERE o.game_id = gp.game_id AND o.color <> gp.color'
    " AND (o.rating > gp.rating OR (o.rating = gp.rating AND o.color = 'white')))"
)


def _invalid(message: str) -> ApiError:
    return ApiError(422, 'validation', message)


@dataclass
class GameFilters:
    player: str | None = None
    side: str = 'either'
    opponent: str | None = None
    exact: bool = False  # player and opponent match the whole username instead of a prefix
    opening: str | None = None
    eco_lo: str | None = None
    eco_hi: str | None = None
    rating_min: int | None = None
    rating_max: int | None = None
    rating_of: str = 'avg'
    date_from: datetime | None = None
    date_to: datetime | None = None  # exclusive
    time_classes: list[str] | None = None
    time_control: str | None = None
    results: list[str] | None = None
    analysed: bool | None = None
    uploaded: bool | None = None
    move_tokens: list[int] | None = None  # line and turn filters, one token per ply
    position: str | None = None  # fen filter: stored four-field position key
    ended_by: list[str] | None = None
    text: str | None = None
    moves_min: int | None = None  # full moves
    moves_max: int | None = None
    position_late: list[str] | None = None  # games reaching it only after ply 20, set by late_position_ids


@dataclass
class PageRequest:
    filters: GameFilters
    sort: str = 'newest'
    limit: int = PAGE_DEFAULT
    cursor: dict | None = None


@dataclass
class Where:
    parts: list[str] = field(default_factory=lambda: ["g.import_state = 'ready'"])
    params: dict = field(default_factory=dict)

    def add(self, fragment: str, **params) -> None:
        self.parts.append(fragment)
        self.params.update(params)

    def sql(self) -> str:
        return ' AND '.join(self.parts)


# Parsing

def _single(params, key: str) -> str | None:
    values = params.getlist(key)
    if len(values) > 1:
        raise _invalid(f'{key}: give one value')
    value = values[0].strip() if values else ''
    if '\x00' in value:
        # PostgreSQL text cannot hold NUL
        raise _invalid(f'{key}: invalid character')
    return value or None


def _name(value: str | None, key: str) -> str | None:
    if value is not None and len(value) > NAME_MAX:
        raise _invalid(f'{key}: at most {NAME_MAX} characters')
    return value


def _choice(value: str | None, key: str, allowed: set, default: str) -> str:
    if value is None:
        return default
    if value not in allowed:
        raise _invalid(f'{key}: must be one of {", ".join(sorted(allowed))}')
    return value


def _choices(value: str | None, key: str, allowed: set) -> list[str] | None:
    if value is None:
        return None
    items = sorted({item.strip() for item in value.split(',') if item.strip()})
    bad = [item for item in items if item not in allowed]
    if bad or not items:
        raise _invalid(f'{key}: values must be from {", ".join(sorted(allowed))}')
    return items


def _rating(value: str | None, key: str) -> int | None:
    if value is None:
        return None
    if not re.fullmatch(r'[0-9]{1,4}', value) or int(value) > RATING_LIMIT:
        raise _invalid(f'{key}: whole number from 0 to {RATING_LIMIT}')
    return int(value)


def _moves(value: str | None, key: str) -> int | None:
    if value is None:
        return None
    if not re.fullmatch(r'[0-9]{1,5}', value) or int(value) > MOVES_LIMIT:
        raise _invalid(f'{key}: a whole number of moves from 0 to {MOVES_LIMIT}')
    return int(value)


def _day(value: str | None, key: str) -> date | None:
    if value is None:
        return None
    try:
        if len(value) != 10:
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise _invalid(f'{key}: use YYYY-MM-DD') from None


def _flag(value: str | None, key: str) -> bool | None:
    if value is None:
        return None
    if value not in ('true', 'false'):
        raise _invalid(f'{key}: true or false')
    return value == 'true'


def eco_bounds(eco_from: str | None, eco_to: str | None) -> tuple[str | None, str | None]:
    # A code or prefix covers its whole block, for example C5 is C50 to C59
    for key, value in (('ecoFrom', eco_from), ('ecoTo', eco_to)):
        if value is not None and not ECO_RE.match(value):
            raise _invalid(f'{key}: an ECO code or prefix such as B2 or C50')
    if eco_from is None and eco_to is None:
        return None, None
    low = (eco_from or 'A').ljust(3, '0')
    high = (eco_to or eco_from).ljust(3, '9')
    if low > high:
        raise _invalid('ecoFrom must not be after ecoTo')
    return low, high


def parse_filters(params) -> GameFilters:
    f = GameFilters()
    f.player = _name(_single(params, 'player'), 'player')
    f.side = _choice(_single(params, 'side'), 'side', SIDES, 'either')
    f.opponent = _name(_single(params, 'opponent'), 'opponent')
    f.opening = _name(_single(params, 'opening'), 'opening')
    f.exact = bool(_flag(_single(params, 'exact'), 'exact'))
    if f.exact and not (f.player or f.opponent):
        raise _invalid('exact: needs player or opponent')
    eco_from = _single(params, 'ecoFrom')
    eco_to = _single(params, 'ecoTo')
    f.eco_lo, f.eco_hi = eco_bounds(eco_from.upper() if eco_from else None, eco_to.upper() if eco_to else None)

    f.rating_min = _rating(_single(params, 'ratingMin'), 'ratingMin')
    f.rating_max = _rating(_single(params, 'ratingMax'), 'ratingMax')
    if f.rating_min is not None and f.rating_max is not None and f.rating_min > f.rating_max:
        raise _invalid('ratingMin must not be above ratingMax')
    f.rating_of = _choice(_single(params, 'ratingOf'), 'ratingOf', RATING_OF, 'avg')

    day_from = _day(_single(params, 'dateFrom'), 'dateFrom')
    day_to = _day(_single(params, 'dateTo'), 'dateTo')
    if day_from and day_to and day_from > day_to:
        raise _invalid('dateFrom must not be after dateTo')
    # Dates are UTC days; dateTo includes its whole day
    if day_from:
        f.date_from = datetime(day_from.year, day_from.month, day_from.day, tzinfo=timezone.utc)
    if day_to:
        try:
            end = day_to + timedelta(days=1)
            f.date_to = datetime(end.year, end.month, end.day, tzinfo=timezone.utc)
        except OverflowError:
            # 9999-12-31 has no next day; nothing is played after it, so there is no upper bound to apply
            f.date_to = None

    f.time_classes = _choices(_single(params, 'timeClass'), 'timeClass', TIME_CLASSES)
    f.time_control = _single(params, 'timeControl')
    if f.time_control is not None and not NOTATION_RE.match(f.time_control):
        raise _invalid('timeControl: base+increment in seconds, such as 180+0')
    f.results = _choices(_single(params, 'result'), 'result', RESULTS)
    f.analysed = _flag(_single(params, 'analysed'), 'analysed')
    f.uploaded = _flag(_single(params, 'uploaded'), 'uploaded')
    f.text = _name(_single(params, 'text'), 'text')
    if f.text is not None and len(f.text) < TEXT_MIN:
        raise _invalid(f'text: at least {TEXT_MIN} characters')
    f.ended_by = _choices(_single(params, 'endedBy'), 'endedBy', ENDED_BY)
    f.moves_min = _moves(_single(params, 'movesMin'), 'movesMin')
    f.moves_max = _moves(_single(params, 'movesMax'), 'movesMax')
    if f.moves_min is not None and f.moves_max is not None and f.moves_min > f.moves_max:
        raise _invalid('movesMin must not be above movesMax')
    f.move_tokens = _move_tokens(params)
    fen = _single(params, 'fen')
    if fen is not None:
        if len(fen) > NAME_MAX:
            raise _invalid(f'fen: at most {NAME_MAX} characters')
        f.position = parse_fen_position(fen)
    return f


def late_position_ids(mongo, f: GameFilters) -> None:
    # Games that reach the position only after ply 20; always few, since later positions are nearly unique
    if f.position is None:
        return
    flt = {'moves': {'$elemMatch': {'position_before': f.position, 'ply': {'$gte': POSITION_EARLY_PLIES + 2}}}}
    try:
        with timed('mongo'):
            ids = [d['_id'] for d in mongo.game_moves.find(flt, {'_id': 1}, hint=LATE_INDEX,
                                                          max_time_ms=LATE_MS).limit(LATE_MAX + 1)]
    except ExecutionTimeout:
        ids = None
    if ids is None or len(ids) > LATE_MAX:
        raise ApiError(503, 'query_timeout', 'This position occurs in too many games after move 10. Add filters.')
    f.position_late = sorted(ids)


def _move_tokens(params) -> list[int] | None:
    tokens = []
    line = _single(params, 'line')
    if line is not None:
        parsed = parse_line(line)
        tokens += [move_token(ply, san) for ply, san in enumerate(parsed.sans, start=1)]
    turn = (_single(params, 'turn'), _single(params, 'turnColor'), _single(params, 'turnMove'))
    if any(turn):
        if not all(turn):
            raise _invalid('turn, turnColor and turnMove: give all three')
        number, color, san = turn
        if not re.fullmatch(r'[0-9]{1,4}', number) or not 1 <= int(number) <= TURN_MAX:
            raise _invalid(f'turn: whole number from 1 to {TURN_MAX}')
        color = _choice(color, 'turnColor', {'white', 'black'}, 'white')
        ply = 2 * (int(number) - 1) + (1 if color == 'white' else 2)
        if ply > TOKEN_MAX_PLIES:
            # Tokens cover plies 1 to 1023, so move 512 exists for White only
            raise _invalid(f'turn: Black moves are searchable from 1 to {TURN_MAX - 1}')
        token = move_token(ply, normalise_san(san))
        if token not in tokens:
            tokens.append(token)
    # Never empty when set: an empty array would match every game
    return sorted(tokens) or None


def check_keys(params, allowed: set) -> None:
    for key in params.keys():
        if key not in allowed:
            raise _invalid(f'{key}: unknown parameter')


def parse_page_request(params) -> PageRequest:
    check_keys(params, FILTER_KEYS | PAGE_KEYS)
    req = PageRequest(filters=parse_filters(params))
    sort = _single(params, 'sort')
    req.sort = _choice(sort, 'sort', SORTS, 'newest')
    limit = _single(params, 'limit')
    if limit is not None:
        if not re.fullmatch(r'[0-9]{1,3}', limit) or not 1 <= int(limit) <= PAGE_MAX:
            raise _invalid(f'limit: whole number from 1 to {PAGE_MAX}')
        req.limit = int(limit)
    cursor = _single(params, 'cursor')
    if cursor is not None:
        req.cursor = decode_cursor(cursor, req.sort)
    return req


def parse_count_request(params) -> GameFilters:
    check_keys(params, FILTER_KEYS)
    return parse_filters(params)


# Cursor: opaque to the client, validated on return

def encode_cursor(sort: str, phase: int, key, game_id: str, collected: bool = False) -> str:
    # c: this page was sorted from collected matches, so the next page collects without walking first
    if isinstance(key, datetime):
        key = key.isoformat()
    data = {'s': sort, 'p': phase, 'k': key, 'i': game_id}
    if collected:
        data['c'] = 1
    raw = json.dumps(data, separators=(',', ':'))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')


def decode_cursor(token: str, sort: str) -> dict:
    bad = _invalid('cursor: invalid or from a different search')
    if len(token) > CURSOR_MAX:
        raise bad
    try:
        raw = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))
        data = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise bad from None
    if not isinstance(data, dict) or set(data) - {'c'} != {'s', 'p', 'k', 'i'} or data['s'] != sort:
        raise bad
    collect = 'c' in data
    if collect and (type(data['c']) is not int or data['c'] != 1 or data['p'] != 1 or sort not in COLLECT_SORTS):
        raise bad
    game_id = data['i']
    if not isinstance(game_id, str) or not 0 < len(game_id) <= 64 or '\x00' in game_id:
        raise bad
    phase, key = data['p'], data['k']
    # Phase 2 holds games without a sort key, ordered by game_id
    if phase == 2 and key is None:
        return {'phase': 2, 'key': None, 'id': game_id}
    if sort == 'newest':
        if phase != 1 or not isinstance(key, str):
            raise bad
        try:
            moment = datetime.fromisoformat(key)
        except ValueError:
            raise bad from None
        if moment.tzinfo is None:
            raise bad
        return {'phase': 1, 'key': moment, 'id': game_id}
    if phase != 1 or not isinstance(key, int) or isinstance(key, bool) or key < 0:
        raise bad
    return {'phase': 1, 'key': key, 'id': game_id, 'collect': collect}


# Query construction

def _player_ids(conn, prefix: str, exact: bool = False) -> list[int]:
    # Players whose username starts with prefix (or equals it when exact), case folded by PostgreSQL:
    # Lichess players through the C collation unique index on lichess_id, uploaded players by display name
    # (lichess_id NULL entries, players_username_search index)
    if exact:
        rows = pg_execute(conn, 'SELECT player_id FROM players WHERE lichess_id = lower(%(n)s)'
                                ' UNION ALL SELECT player_id FROM players'
                                ' WHERE lichess_id IS NULL AND lower(username) = lower(%(n)s)',
                          {'n': prefix}).fetchall()
        return [row['player_id'] for row in rows]
    pattern = _like_escape(prefix) + '%'
    rows = pg_execute(conn, 'SELECT player_id FROM players WHERE lichess_id LIKE lower(%(p)s)'
                            ' UNION ALL SELECT player_id FROM players'
                            ' WHERE lichess_id IS NULL AND lower(username) LIKE lower(%(p)s)',
                      {'p': pattern}).fetchall()
    return [row['player_id'] for row in rows]


def _like_escape(text: str) -> str:
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _like_contains(text: str) -> str:
    return f'%{_like_escape(text)}%'


def _text_ids(conn, text: str) -> tuple[list[int], list[int]]:
    # Players by username prefix and openings by name, both case folded by PostgreSQL so they agree on
    # non-ASCII text
    players = _player_ids(conn, text)
    openings = pg_one(conn, 'SELECT array_agg(opening_id) AS ids FROM opening WHERE name ILIKE %(t)s',
                      {'t': _like_contains(text)})
    return players, openings['ids'] or []


def _opening_ids(conn, f: GameFilters) -> list[int]:
    conds, params = [], {}
    if f.opening:
        conds.append('name ILIKE %(opening)s')
        params['opening'] = _like_contains(f.opening)
    if f.eco_lo:
        conds.append('eco BETWEEN %(eco_lo)s AND %(eco_hi)s')
        params.update(eco_lo=f.eco_lo, eco_hi=f.eco_hi)
    row = pg_one(conn, f'SELECT array_agg(opening_id) AS ids FROM opening WHERE {" AND ".join(conds)}', params)
    return row['ids'] or []


def _time_control_ids(conn, f: GameFilters) -> list[int]:
    conds, params = [], {}
    if f.time_classes:
        conds.append(f'{speed_sql("tc")} = ANY(%(classes)s)')
        params['classes'] = f.time_classes
    if f.time_control:
        conds.append('tc.notation = %(notation)s')
        params['notation'] = f.time_control
    row = pg_one(
        conn, f'SELECT array_agg(time_control_id) AS ids FROM time_control tc WHERE {" AND ".join(conds)}', params
    )
    return row['ids'] or []


def build_where(conn, f: GameFilters) -> Where | None:
    # Returns None when a lookup proves no game can match
    w = Where()
    if f.move_tokens:
        # Two moves on the same ply cannot both match
        plies = [t >> 21 for t in f.move_tokens]
        if len(set(plies)) != len(plies):
            return None
        w.add(MOVES_EXISTS, move_tokens=f.move_tokens)
    if f.ended_by:
        _add_ended_by(w, set(f.ended_by))
    if f.moves_min is not None or f.moves_max is not None:
        # ceil(p / 2) >= m exactly when p >= 2m - 1, and ceil(p / 2) <= M when p <= 2M
        low = max(2 * f.moves_min - 1, 0) if f.moves_min is not None else 0
        high = 2 * f.moves_max if f.moves_max is not None else 2 * MOVES_LIMIT
        w.add(LENGTH_EXISTS, ply_low=low, ply_high=high)
    if f.position is not None:
        if f.position_late is None:
            raise RuntimeError('late_position_ids must run before build_where')
        early = position_hash(f.position)
        if not f.position_late:
            w.add(POSITIONS_EXISTS, position=early)
        elif _gin_matches(conn, 'game_positions', 'hashes', [early], 'int8') + len(f.position_late) <= MOVE_GIN_MAX:
            w.add(POSITIONS_GIN, position=early, position_late=f.position_late)
        else:
            w.add(POSITIONS_OR_LATE, position=early, position_late=f.position_late)

    pids = oids = None
    if f.player:
        pids = _player_ids(conn, f.player, f.exact)
        if not pids:
            return None
    if f.opponent:
        oids = _player_ids(conn, f.opponent, f.exact)
        if not oids:
            return None
    side = '' if f.side == 'either' else ' AND me.color = %(side)s'
    if pids is not None and oids is not None:
        w.add(
            'EXISTS (SELECT 1 FROM game_player me JOIN game_player op'
            ' ON op.game_id = me.game_id AND op.color <> me.color'
            ' WHERE me.game_id = g.game_id AND me.player_id = ANY(%(pids)s::int8[])'
            f'{side} AND op.player_id = ANY(%(oids)s::int8[]))',
            pids=pids, oids=oids, side=f.side,
        )
    elif pids is not None or oids is not None:
        # Opponent alone means that player on either side
        ids = pids if pids is not None else oids
        side = side if pids is not None else ''
        w.add(
            'EXISTS (SELECT 1 FROM game_player me'
            f' WHERE me.game_id = g.game_id AND me.player_id = ANY(%(pids)s::int8[]){side})',
            pids=ids, side=f.side,
        )

    if f.opening or f.eco_lo:
        ids = _opening_ids(conn, f)
        if not ids:
            return None
        w.add('g.opening_id = ANY(%(opening_ids)s)', opening_ids=ids)

    if f.time_classes or f.time_control:
        ids = _time_control_ids(conn, f)
        if not ids:
            return None
        w.add('g.time_control_id = ANY(%(tc_ids)s)', tc_ids=ids)

    # After the lookups that can prove no game matches, so those exits skip the text queries
    if f.text is not None:
        players, openings = _text_ids(conn, f.text)
        if not players and not openings:
            return None
        params = {'text_players': players, 'text_openings': openings}
        # UNION ALL stops at the cap; it can count a game twice, which only affects the method choice
        n = pg_one(conn, 'SELECT count(*) AS n FROM (SELECT tp.game_id FROM game_player tp'
                         ' WHERE tp.player_id = ANY(%(text_players)s::int8[]) UNION ALL SELECT tg.game_id FROM games tg'
                         ' WHERE tg.opening_id = ANY(%(text_openings)s::int8[]) LIMIT %(cap)s) s',
                   dict(params, cap=MOVE_GIN_MAX + 1))['n']
        w.add(TEXT_COLLECT if n <= MOVE_GIN_MAX else TEXT_OR, **params)
    if f.rating_min is not None or f.rating_max is not None:
        low = f.rating_min if f.rating_min is not None else 0
        high = f.rating_max if f.rating_max is not None else RATING_LIMIT
        if f.rating_of == 'avg':
            # Average of both ratings in range, written as a join of the two rows so no
            # per game aggregate runs; sum bounds are exact for integer ratings
            w.add(
                'EXISTS (SELECT 1 FROM game_player rw JOIN game_player rb'
                " ON rb.game_id = rw.game_id AND rb.color = 'black'"
                " WHERE rw.game_id = g.game_id AND rw.color = 'white'"
                ' AND rw.rating + rb.rating BETWEEN %(r_sum_low)s AND %(r_sum_high)s)',
                r_sum_low=2 * low, r_sum_high=2 * high,
            )
        else:
            w.add(
                'EXISTS (SELECT 1 FROM game_player r WHERE r.game_id = g.game_id'
                ' AND r.color = %(r_color)s AND r.rating BETWEEN %(r_low)s AND %(r_high)s)',
                r_color=f.rating_of, r_low=low, r_high=high,
            )

    if f.date_from:
        w.add('g.played_at >= %(date_from)s', date_from=f.date_from)
    if f.date_to:
        w.add('g.played_at < %(date_to)s', date_to=f.date_to)
    if f.results:
        w.add('g.result = ANY(%(results)s)', results=f.results)
    if f.analysed is not None:
        w.add('g.analysis_available = %(analysed)s', analysed=f.analysed)
    if f.uploaded is True:
        w.add('g.uploaded_by IS NOT NULL')
    elif f.uploaded is False:
        w.add('g.uploaded_by IS NULL')
    return w


def _add_ended_by(w: Where, labels: set[str]) -> None:
    # Fixed SQL fragments only; labels are validated against ENDED_BY
    decisive_labels = {'checkmate', 'resignation', 'time', 'other'}
    if labels == ENDED_BY:
        return
    if labels == {'draw'}:
        w.add(ENDED_BY_TERMS['draw'])
    elif decisive_labels <= labels:
        # Every decisive and unfinished game, no mate flag needed
        w.add("g.result IN ('1-0', '0-1', '*')")
    else:
        terms = ' OR '.join(ENDED_BY_TERMS[label] for label in sorted(labels))
        w.add(f'EXISTS (SELECT 1 FROM game_endings e WHERE e.game_id = g.game_id AND ({terms}))')


_UNIT_MS = {'ms': 1, 's': 1000, 'min': 60_000, 'h': 3_600_000}
# When the current search must be finished (time.monotonic seconds); one per request
_deadline: ContextVar[float | None] = ContextVar('search_deadline', default=None)


def _ms(setting: str) -> int:
    # '500ms', '5s', '1h' as PostgreSQL writes them
    match = re.fullmatch(r'(\d+)(ms|s|min|h)', setting)
    if not match:
        raise ValueError(f'Unknown duration: {setting}')
    return int(match.group(1)) * _UNIT_MS[match.group(2)]


def set_timeout(conn) -> None:
    # Starts the clock for one search. STATEMENT_TIMEOUT is the budget for the whole request: a search runs
    # several statements (count, walk or collect, a second phase, the card rows), and each is given only the
    # time the earlier ones left, so the request as a whole cannot run past the limit.
    _deadline.set(time.monotonic() + _ms(STATEMENT_TIMEOUT) / 1000)
    time_left(conn)


def time_left(conn, cap: str | None = None) -> None:
    # Limits the next statements to what remains of the request's budget, or to cap if that is shorter.
    # With nothing left it raises the same error a cancelled statement would.
    deadline = _deadline.get()
    remaining = _ms(STATEMENT_TIMEOUT) if deadline is None else int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        raise pg_errors.QueryCanceled('search time budget used up')
    if cap is not None:
        remaining = min(remaining, _ms(cap))
    conn.execute(f'SET LOCAL statement_timeout = {max(1, remaining)}')


def count_games(conn, w: Where, capped: bool) -> int:
    time_left(conn)
    if capped:
        sql = f'SELECT count(*) AS n FROM (SELECT 1 FROM games g WHERE {w.sql()} LIMIT {COUNT_CAP + 1}) c'
    else:
        sql = f'SELECT count(*) AS n FROM games g WHERE {w.sql()}'
    return pg_one(conn, sql, w.params)['n']


def rating_method(conn, f: GameFilters) -> tuple[str, int | None]:
    # Returns the method and, for the walk, the highest rating a match can have
    if f.rating_max is None or f.rating_of != 'avg':
        return 'walk', None
    # Average at most H means the higher rating is at most 2H minus the lowest rating stored
    lowest = pg_one(conn, 'SELECT min(rating) AS lo FROM game_player')['lo']
    if lowest is None:
        return 'walk', None
    ceiling = 2 * f.rating_max - lowest
    row = pg_one(
        conn,
        'SELECT count(*) AS n FROM (SELECT 1 FROM game_player WHERE rating > %(ceiling)s LIMIT %(cap)s) s',
        {'ceiling': ceiling, 'cap': WALK_SKIP_LIMIT},
    )
    if row['n'] >= WALK_SKIP_LIMIT:
        return 'collect', None
    return 'walk', ceiling


def _phase_rows(conn, w: Where, sort: str, phase: int, cursor: dict | None, limit: int,
                method: str = 'walk', ceiling: int | None = None) -> list[dict]:
    params = dict(w.params, lim=limit)
    after = ''
    if phase == 1 and sort == 'newest':
        # Dated games, walking the date index backwards
        if cursor:
            after = ' AND (g.played_at, g.game_id) < (%(c_key)s, %(c_id)s)'
            params.update(c_key=cursor['key'], c_id=cursor['id'])
        sql = (
            f'SELECT g.game_id, g.played_at AS sort_key FROM games g WHERE {w.sql()}'
            f' AND g.played_at IS NOT NULL{after}'
            ' ORDER BY g.played_at DESC, g.game_id DESC LIMIT %(lim)s'
        )
    elif phase == 1 and sort in LENGTH_SORTS:
        # Game length (plies), walking game_move_tokens_length forwards (shortest) or backwards (longest);
        # ties by game_id in the same direction, so one index scan serves the order
        direction = LENGTH_SORTS[sort]
        if cursor:
            after = f" AND (mt.ply_count, mt.game_id) {'>' if direction == 'ASC' else '<'} (%(c_key)s, %(c_id)s)"
            params.update(c_key=cursor['key'], c_id=cursor['id'])
        if 'ply_low' in params:
            # A length filter bounds the index scan directly
            after += ' AND mt.ply_count BETWEEN %(ply_low)s AND %(ply_high)s'
        order = f' ORDER BY mt.ply_count {direction}, mt.game_id {direction} LIMIT %(lim)s'
        if method == 'collect':
            sql = (
                f'WITH m AS MATERIALIZED (SELECT g.game_id FROM games g WHERE {w.sql()})'
                ' SELECT mt.game_id, mt.ply_count AS sort_key FROM m'
                f' JOIN game_move_tokens mt ON mt.game_id = m.game_id WHERE true{after}{order}'
            )
        else:
            sql = ('SELECT mt.game_id, mt.ply_count AS sort_key FROM game_move_tokens mt'
                   f' JOIN games g ON g.game_id = mt.game_id WHERE {w.sql()}{after}{order}')
    elif phase == 1 and method == 'collect':
        # Same order and cursor as the walk, computed over the matching games only
        if cursor:
            after = ' AND (s.sort_key, s.game_id) < (%(c_key)s, %(c_id)s)'
            params.update(c_key=cursor['key'], c_id=cursor['id'])
        sql = (
            f'SELECT s.game_id, s.sort_key FROM (SELECT g.game_id, {RATING_KEY} AS sort_key'
            f' FROM games g WHERE {w.sql()}) s WHERE s.sort_key IS NOT NULL{after}'
            ' ORDER BY s.sort_key DESC, s.game_id DESC LIMIT %(lim)s'
        )
    elif phase == 1:
        # Rated games, walking the rating index from the top
        if cursor:
            after = ' AND (gp.rating, gp.game_id) < (%(c_key)s, %(c_id)s)'
            params.update(c_key=cursor['key'], c_id=cursor['id'])
        if ceiling is not None:
            after += ' AND gp.rating <= %(ceiling)s'
            params['ceiling'] = ceiling
        sql = (
            'SELECT gp.game_id, gp.rating AS sort_key FROM game_player gp'
            f' JOIN games g ON g.game_id = gp.game_id WHERE {w.sql()} AND {TOP_RATED_ROW}{after}'
            ' ORDER BY gp.rating DESC, gp.game_id DESC LIMIT %(lim)s'
        )
    else:
        # Games without a sort key come last, by game_id
        if sort == 'newest':
            missing = 'g.played_at IS NULL'
        elif sort in LENGTH_SORTS:
            # Should stay empty: every ready game has a token row (backfill completeness check).
            # The matching games are collected first so the check is a primary key probe per game,
            # not an anti join over every game
            if cursor:
                params['c_id'] = cursor['id']
            after = ' AND m.game_id < %(c_id)s' if cursor else ''
            sql = (
                f'WITH m AS MATERIALIZED (SELECT g.game_id FROM games g WHERE {w.sql()})'
                ' SELECT m.game_id, NULL AS sort_key FROM m WHERE NOT EXISTS'
                f' (SELECT 1 FROM game_move_tokens mt WHERE mt.game_id = m.game_id){after}'
                ' ORDER BY m.game_id DESC LIMIT %(lim)s'
            )
            rows = pg_execute(conn, sql, params).fetchall()
            for row in rows:
                row['phase'] = phase
            return rows
        else:
            missing = 'NOT EXISTS (SELECT 1 FROM game_player r WHERE r.game_id = g.game_id AND r.rating IS NOT NULL)'
        if cursor:
            after = ' AND g.game_id < %(c_id)s'
            params['c_id'] = cursor['id']
        sql = (
            f'SELECT g.game_id, NULL AS sort_key FROM games g WHERE {w.sql()}'
            f' AND {missing}{after} ORDER BY g.game_id DESC LIMIT %(lim)s'
        )
    rows = pg_execute(conn, sql, params).fetchall()
    for row in rows:
        row['phase'] = phase
    return rows


def _collect_rows(conn, w: Where, sort: str, cursor: dict | None, want: int) -> list[dict]:
    time_left(conn)
    started = time.perf_counter()
    rows = _phase_rows(conn, w, sort, 1, cursor, want, 'collect')
    sticky = (time.perf_counter() - started) * 1000 < COLLECT_STICKY_MS
    for row in rows:
        row['collected'] = sticky
    return rows


def _length_rows(conn, w: Where, sort: str, cursor: dict | None, want: int, total: int | None) -> list[dict]:
    if (total is not None and total <= SMALL_TOTAL_MAX) or (cursor and cursor.get('collect')):
        # Known small or sparse result (first page total, or the previous page collected): collect directly
        return _collect_rows(conn, w, sort, cursor, want)
    try:
        # Savepoint so a cancelled walk leaves the transaction usable
        with conn.transaction():
            time_left(conn, LENGTH_WALK_BUDGET)
            rows = _phase_rows(conn, w, sort, 1, cursor, want)
        time_left(conn)
        return rows
    except pg_errors.QueryCanceled:
        return _collect_rows(conn, w, sort, cursor, want)


def _top_rated_rows(conn, w: Where, req: PageRequest, cursor: dict | None, want: int,
                    total: int | None = None) -> list[dict]:
    if (total is not None and total <= SMALL_TOTAL_MAX) or (cursor and cursor.get('collect')):
        # Known small or sparse result (first page total, or the previous page collected): collect directly
        return _collect_rows(conn, w, 'rating', cursor, want)
    method, ceiling = rating_method(conn, req.filters)
    if method == 'walk':
        try:
            # Savepoint so a cancelled walk leaves the transaction usable
            with conn.transaction():
                time_left(conn, WALK_BUDGET)
                rows = _phase_rows(conn, w, 'rating', 1, cursor, want, 'walk', ceiling)
            time_left(conn)
            return rows
        except pg_errors.QueryCanceled:
            pass
    return _collect_rows(conn, w, 'rating', cursor, want)


def _gin_matches(conn, table: str, column: str, values: list[int], kind: str) -> int:
    # Matches through the GIN index, counted up to MOVE_GIN_MAX + 1
    row = pg_one(conn, f'SELECT count(*) AS n FROM (SELECT 1 FROM {table} WHERE {column} @> %(v)s::{kind}[]'
                       ' LIMIT %(cap)s) s', {'v': values, 'cap': MOVE_GIN_MAX + 1})
    return row['n']


def _move_page_where(conn, w: Where) -> Where:
    # Few matches: collect them through the GIN index, so the planner cannot walk the sort order
    parts = list(w.parts)
    params = dict(w.params)
    if MOVES_EXISTS in parts and _gin_matches(conn, 'game_move_tokens', 'tokens', params['move_tokens'],
                                              'int4') <= MOVE_GIN_MAX:
        parts[parts.index(MOVES_EXISTS)] = MOVES_GIN
    if LENGTH_EXISTS in parts:
        row = pg_one(conn, 'SELECT count(*) AS n FROM (SELECT 1 FROM game_move_tokens WHERE ply_count'
                           ' BETWEEN %(lo)s AND %(hi)s LIMIT %(cap)s) s',
                     {'lo': params['ply_low'], 'hi': params['ply_high'], 'cap': MOVE_GIN_MAX + 1})
        if row['n'] <= MOVE_GIN_MAX:
            parts[parts.index(LENGTH_EXISTS)] = LENGTH_COLLECT
    if TEXT_OR in parts:
        parts[parts.index(TEXT_OR)] = TEXT_OR_PROBE
    if POSITIONS_EXISTS in parts and _gin_matches(conn, 'game_positions', 'hashes', [params['position']],
                                                  'int8') <= MOVE_GIN_MAX:
        parts[parts.index(POSITIONS_EXISTS)] = POSITIONS_GIN
        params['position_late'] = []
    return Where(parts, params)


def page_ids(conn, w: Where, req: PageRequest, total: int | None = None) -> tuple[list[str], str | None]:
    # total: the exact total when the caller already has it (first page), used to pick the length method
    # Fetch one extra row to know whether another page exists
    time_left(conn)
    w = _move_page_where(conn, w)
    want = req.limit + 1
    cursor = req.cursor
    rows = []
    if cursor is None or cursor['phase'] == 1:
        if req.sort == 'rating':
            rows = _top_rated_rows(conn, w, req, cursor, want, total)
        elif req.sort in LENGTH_SORTS:
            rows = _length_rows(conn, w, req.sort, cursor, want, total)
        else:
            time_left(conn)
            rows = _phase_rows(conn, w, req.sort, 1, cursor, want)
    skip_phase2 = req.sort in LENGTH_SORTS and not TOKEN_ROW_PARTS.isdisjoint(w.parts)
    # Phase 2 only adds games without a sort key. On a first page whose exact total is already in hand,
    # finding that many games in phase 1 proves there are none, so the filter is not evaluated a third time.
    if cursor is None and total is not None and len(rows) >= total:
        skip_phase2 = True
    if len(rows) < want and not skip_phase2:
        time_left(conn)
        cursor2 = cursor if cursor and cursor['phase'] == 2 else None
        rows += _phase_rows(conn, w, req.sort, 2, cursor2, want - len(rows))
    next_cursor = None
    if len(rows) > req.limit:
        rows = rows[: req.limit]
        last = rows[-1]
        next_cursor = encode_cursor(req.sort, last['phase'], last['sort_key'], last['game_id'],
                                    last.get('collected', False))
    return [row['game_id'] for row in rows], next_cursor
