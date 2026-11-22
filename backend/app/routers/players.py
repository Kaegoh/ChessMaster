import re

from fastapi import APIRouter, Depends, Request

from .. import analysis
from ..chess_rules import speed_sql
from ..db import Databases, pg_execute, pg_one
from ..deps import CurrentUser, get_db, optional_user
from ..errors import ApiError
from ..games import CARD_PROJECTION, _iso, build_summary, move_docs, summary_rows

router = APIRouter(prefix='/api', tags=['players'])

PREFIX_MAX = 30
LIST_DEFAULT = 25
LIST_MAX = 100
SUGGEST = 4
SUGGEST_MIN = 2
HISTORY_MAX = 2000
OPENINGS = 8
RECENT = 8
USERNAME = re.compile(r'[A-Za-z0-9_-]{1,30}')

# Lichess keeps a separate ultrabullet rating, so player pages split it out of bullet (estimated seconds under 30)
TIME_CLASS = (f"CASE WHEN tc.base_seconds + 40 * tc.increment_seconds < 30 THEN 'ultrabullet'"
              f" ELSE {speed_sql('tc')} END")


def _single(request: Request, name: str, allowed: set[str], max_length: int | None = PREFIX_MAX) -> str:
    unknown = set(request.query_params) - allowed
    if unknown:
        raise ApiError(422, 'validation', f'Unknown parameter: {sorted(unknown)[0]}')
    for key in allowed:
        if len(request.query_params.getlist(key)) > 1:
            raise ApiError(422, 'validation', f'{key}: give it once')
    value = request.query_params.get(name, '').strip()
    if '\x00' in value:
        raise ApiError(422, 'validation', f'{name}: invalid character')
    if max_length is not None and len(value) > max_length:
        raise ApiError(422, 'validation', f'{name}: at most {max_length} characters')
    return value


def _num(value) -> float | None:
    # numeric columns arrive as Decimal
    return None if value is None else float(value)


def _params(request: Request, allowed: set[str]) -> dict[str, str]:
    # Every parameter at most once, none unknown, no NUL
    unknown = set(request.query_params) - allowed
    if unknown:
        raise ApiError(422, 'validation', f'Unknown parameter: {sorted(unknown)[0]}')
    out = {}
    for key in allowed:
        values = request.query_params.getlist(key)
        if len(values) > 1:
            raise ApiError(422, 'validation', f'{key}: give it once')
        if values:
            if '\x00' in values[0]:
                raise ApiError(422, 'validation', f'{key}: invalid character')
            out[key] = values[0].strip()
    return out


def _choice(params: dict, name: str, allowed: tuple[str, ...], default: str | None) -> str | None:
    value = params.get(name)
    if value is None or value == '':
        return default
    if value not in allowed:
        raise ApiError(422, 'validation', f"{name}: one of {', '.join(allowed)}")
    return value


def _int(params: dict, name: str, low: int, high: int, default: int) -> int:
    raw = params.get(name)
    if raw is None or raw == '':
        return default
    if not re.fullmatch(r'[0-9]{1,6}', raw) or not low <= int(raw) <= high:
        raise ApiError(422, 'validation', f'{name}: {low} to {high}')
    return int(raw)


def _prefix_pattern(prefix: str) -> str:
    # Literal prefix: LIKE wildcards typed by the user are escaped
    return prefix.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def _ranked(conn, prefix: str, limit: int) -> list[dict]:
    # v_player_totals (migration 011): most games first, ties by name
    where, params = '', {'limit': limit}
    if prefix:
        where = 'WHERE username_key LIKE lower(%(p)s)'
        params['p'] = _prefix_pattern(prefix)
    return pg_execute(conn, f'SELECT username, games, won, drew, lost, avg_rating FROM v_player_totals {where}'
                            ' ORDER BY games DESC, username_key, player_id LIMIT %(limit)s', params).fetchall()


@router.get('/players')
def list_players(request: Request, db: Databases = Depends(get_db)):
    prefix = _single(request, 'prefix', {'prefix', 'limit'})
    raw = request.query_params.get('limit', str(LIST_DEFAULT))
    if not re.fullmatch(r'[0-9]{1,3}', raw) or not 1 <= int(raw) <= LIST_MAX:
        raise ApiError(422, 'validation', f'limit: 1 to {LIST_MAX}')
    with db.transaction() as conn:
        rows = _ranked(conn, prefix, int(raw))
    return [{'username': r['username'], 'games': r['games'], 'won': r['won'], 'drew': r['drew'], 'lost': r['lost'],
             'avgRating': r['avg_rating']} for r in rows]


CLASSES = ('ultrabullet', 'bullet', 'blitz', 'rapid', 'classical')
# Leaderboard sort key -> column of v_player_board (migration 013); the first four have their own index
BOARD_SORT = {'games': 'games', 'rating': 'rating', 'score': 'score', 'change': 'rating_change', 'peak': 'peak',
              'avgRating': 'avg_rating', 'lastPlayed': 'last_played', 'username': 'username_key'}
BOARD_MIN_GAMES = 5
TREND_POINTS = 40
OFFSET_MAX = 10000


def _sample(values: list[int], points: int) -> list[int]:
    # Evenly spaced picks that keep the first and the last value
    if len(values) <= points:
        return values
    step = (len(values) - 1) / (points - 1)
    return [values[round(i * step)] for i in range(points)]


def _trends(conn, rows: list[dict], since) -> dict[int, list[int]]:
    # Rating lines for the rows on this page only: each player's ratings in their rating class, in playing order
    wanted = [(r['player_id'], r['rating_class']) for r in rows if r['rating_class']]
    if not wanted:
        return {}
    found = pg_execute(conn, f"""
        SELECT gp.player_id, array_agg(gp.rating ORDER BY g.played_at, g.game_id) AS ratings
        FROM unnest(%(ids)s::bigint[], %(classes)s::text[]) AS w(player_id, time_class)
        JOIN game_player gp ON gp.player_id = w.player_id
        JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready'
        JOIN time_control tc ON tc.time_control_id = g.time_control_id
        WHERE gp.rating IS NOT NULL AND g.played_at >= %(since)s AND {TIME_CLASS} = w.time_class
        GROUP BY gp.player_id""",
        {'ids': [w[0] for w in wanted], 'classes': [w[1] for w in wanted], 'since': since}).fetchall()
    return {r['player_id']: _sample(r['ratings'], TREND_POINTS) for r in found}


@router.get('/leaderboard')
def leaderboard(request: Request, db: Databases = Depends(get_db)):
    # Ranked players from v_player_board: any sort, one time class, a recent period and a games minimum
    q = _params(request, {'sort', 'order', 'timeClass', 'period', 'minGames', 'prefix', 'limit', 'offset'})
    sort = _choice(q, 'sort', tuple(BOARD_SORT), 'games')
    order = _choice(q, 'order', ('asc', 'desc'), 'asc' if sort == 'username' else 'desc')
    scope = _choice(q, 'timeClass', ('all',) + CLASSES, 'all')
    period = _choice(q, 'period', ('all', '14', '7'), 'all')
    min_games = _int(q, 'minGames', BOARD_MIN_GAMES, 500, 10)
    limit = _int(q, 'limit', 1, LIST_MAX, LIST_DEFAULT)
    offset = _int(q, 'offset', 0, OFFSET_MAX, 0)
    prefix = q.get('prefix', '')
    if len(prefix) > PREFIX_MAX:
        raise ApiError(422, 'validation', f'prefix: at most {PREFIX_MAX} characters')
    where = 'scope = %(scope)s AND period = %(period)s AND games >= %(min)s'
    params = {'scope': scope, 'period': period, 'min': min_games, 'limit': limit, 'offset': offset}
    if prefix:
        where += ' AND username_key LIKE lower(%(p)s)'
        params['p'] = _prefix_pattern(prefix)
    column = BOARD_SORT[sort]
    # Players without a value (no rating, no finished game) go last whichever way the column is sorted
    direction = 'DESC NULLS LAST' if order == 'desc' else 'ASC NULLS LAST'
    with db.transaction() as conn:
        total = pg_one(conn, f'SELECT count(*) AS n FROM v_player_board WHERE {where}', params)['n']
        rows = pg_execute(conn, f'SELECT * FROM v_player_board WHERE {where}'
                                f' ORDER BY {column} {direction}, username_key, player_id'
                                ' LIMIT %(limit)s OFFSET %(offset)s', params).fetchall()
        span = pg_one(conn, 'SELECT period_from, period_to FROM v_player_board WHERE period = %s LIMIT 1', (period,))
        trends = _trends(conn, rows, span['period_from']) if rows else {}
    return {
        'total': total,
        'period': {'from': _iso(span['period_from']) if span else None, 'to': _iso(span['period_to']) if span else None},
        'items': [{
            'rank': offset + i + 1,
            'username': r['username'],
            'title': r['title'],
            'games': r['games'], 'won': r['won'], 'drew': r['drew'], 'lost': r['lost'],
            'score': _num(r['score']),
            'avgRating': r['avg_rating'],
            'ratingClass': r['rating_class'],
            'rating': r['rating'],
            'peak': r['peak'],
            'change': r['rating_change'],
            'mix': r['mix'] or [],
            'favouriteOpening': r['favourite_opening'],
            'lastPlayed': _iso(r['last_played']),
            'trend': trends.get(r['player_id'], []),
        } for i, r in enumerate(rows)],
    }


@router.get('/search/suggest')
def suggest(request: Request, db: Databases = Depends(get_db)):
    # The search box sends any text, such as a long opening name: no username can match it, so no players
    q = _single(request, 'q', {'q'}, max_length=None)
    if not SUGGEST_MIN <= len(q) <= PREFIX_MAX:
        return {'players': []}
    with db.transaction() as conn:
        rows = _ranked(conn, q, SUGGEST)
    return {'players': [{'username': r['username'], 'games': r['games']} for r in rows]}


# One player's ready games with what every section needs; finished results only count as won, drew or lost
PLAYER_GAMES = f"""
CREATE TEMP TABLE mine ON COMMIT DROP AS
SELECT g.game_id, g.played_at, g.result, g.rated, g.termination, g.analysis_available,
       gp.color, gp.rating, gp.rating_diff, gp.title_at_game AS title,
       o.name AS opening, o.eco, tc.notation AS time_control,
       {TIME_CLASS} AS time_class, op.username AS opponent, ogp.rating AS opponent_rating,
       -- Full moves from the ply count; the final position decides checkmate (migrations 008 and 009)
       ceil(mt.ply_count / 2.0)::integer AS moves, ge.ends_in_mate,
       CASE WHEN g.result = '1/2-1/2' THEN 'drew'
            WHEN (gp.color = 'white' AND g.result = '1-0') OR (gp.color = 'black' AND g.result = '0-1') THEN 'won'
            WHEN g.result IN ('1-0', '0-1') THEN 'lost' END AS outcome
FROM game_player gp
JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready'
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
LEFT JOIN opening o ON o.opening_id = g.opening_id
JOIN game_player ogp ON ogp.game_id = gp.game_id AND ogp.color <> gp.color
JOIN players op ON op.player_id = ogp.player_id
LEFT JOIN game_move_tokens mt ON mt.game_id = g.game_id
LEFT JOIN game_endings ge ON ge.game_id = g.game_id
WHERE gp.player_id = %(pid)s
"""
# The card rule of chess_rules.ended_by, in SQL so groups can count by it
ENDED_BY = ("CASE WHEN result = '1/2-1/2' THEN 'draw' WHEN result = '*' THEN 'other'"
            " WHEN ends_in_mate THEN 'checkmate' WHEN termination = 'Time forfeit' THEN 'time'"
            " WHEN termination = 'Normal' AND ends_in_mate IS FALSE THEN 'resignation' ELSE 'other' END")
# Percent with one decimal: a win is 1, a draw one half; NULL without a finished game
SCORE = ("round(100.0 * (count(*) FILTER (WHERE outcome = 'won') + count(*) FILTER (WHERE outcome = 'drew') / 2.0)"
         " / nullif(count(outcome), 0), 1)")
# Longest run of consecutive wins: gaps and islands. Numbering every game and numbering the wins give a
# constant difference inside an unbroken run of wins, so that difference names the run.
STREAK = """
SELECT count(*) AS games, min(played_at) AS first, max(played_at) AS last
FROM (SELECT played_at, outcome,
             row_number() OVER (ORDER BY played_at, game_id)
             - row_number() OVER (PARTITION BY outcome ORDER BY played_at, game_id) AS run
      FROM mine WHERE outcome IS NOT NULL AND played_at IS NOT NULL) numbered
WHERE outcome = 'won'
GROUP BY run
ORDER BY games DESC, first
LIMIT 1
"""
# Finished games only, so games = won + drew + lost (Levl's opening rule); the page total counts unfinished too
REC = ("count(outcome) AS games, count(*) FILTER (WHERE outcome = 'won') AS won,"
       " count(*) FILTER (WHERE outcome = 'drew') AS drew, count(*) FILTER (WHERE outcome = 'lost') AS lost")


def _rec(row: dict) -> dict:
    return {'games': row['games'], 'won': row['won'], 'drew': row['drew'], 'lost': row['lost']}


def _load(conn, username: str) -> dict:
    # Fills the transaction's temp table `mine` with the player's games; 404 for an unknown or gameless player
    if not USERNAME.fullmatch(username):
        raise ApiError(404, 'not_found', 'Player not found')
    # Lichess players by their id (lowercase username); uploaded players are never merged, so have no page
    found = pg_one(conn, "SELECT player_id, username FROM players WHERE lichess_id = lower(%s) AND source = 'lichess'",
                   (username,))
    if found is None:
        raise ApiError(404, 'not_found', 'Player not found')
    pg_execute(conn, PLAYER_GAMES, {'pid': found['player_id']})
    return found


def _summary(conn) -> dict:
    # Figures for the profile's summary panel, each one aggregate over the player's games
    s = pg_one(conn, f"""
        SELECT round(avg(opponent_rating))::integer AS avg_opponent,
               count(outcome) FILTER (WHERE opponent_rating > rating) AS higher_games,
               count(*) FILTER (WHERE outcome = 'won' AND opponent_rating > rating) AS higher_won,
               round(avg(moves) FILTER (WHERE outcome IS NOT NULL), 1) AS moves_all,
               round(avg(moves) FILTER (WHERE outcome = 'won'), 1) AS moves_won,
               round(avg(moves) FILTER (WHERE outcome = 'lost'), 1) AS moves_lost,
               count(DISTINCT (played_at AT TIME ZONE 'UTC')::date) AS active_days
        FROM mine""")
    streak = pg_one(conn, STREAK)
    best = pg_one(conn, "SELECT opponent, opponent_rating, time_class, game_id, played_at FROM mine"
                        " WHERE outcome = 'won' AND opponent_rating IS NOT NULL"
                        ' ORDER BY opponent_rating DESC, played_at, game_id LIMIT 1')
    busiest = pg_one(conn, "SELECT (played_at AT TIME ZONE 'UTC')::date AS day, count(*) AS games FROM mine"
                           ' WHERE played_at IS NOT NULL GROUP BY 1 ORDER BY games DESC, day LIMIT 1')
    endings = {side: {'checkmate': 0, 'resignation': 0, 'time': 0, 'other': 0} for side in ('won', 'lost')}
    for r in pg_execute(conn, f"SELECT outcome, {ENDED_BY} AS ended, count(*) AS games FROM mine"
                              " WHERE outcome IN ('won', 'lost') GROUP BY 1, 2"):
        endings[r['outcome']][r['ended']] += r['games']
    return {
        'avgOpponent': s['avg_opponent'],
        'vsHigher': {'games': s['higher_games'], 'won': s['higher_won']},
        'longestWinStreak': ({'games': streak['games'], 'from': _iso(streak['first']), 'to': _iso(streak['last'])}
                             if streak else None),
        'avgMoves': {'all': _num(s['moves_all']), 'won': _num(s['moves_won']), 'lost': _num(s['moves_lost'])},
        'bestWin': ({'opponent': best['opponent'], 'rating': best['opponent_rating'], 'timeClass': best['time_class'],
                     'gameId': best['game_id'], 'playedAt': _iso(best['played_at'])} if best else None),
        'busiestDay': {'day': busiest['day'].isoformat(), 'games': busiest['games']} if busiest else None,
        'activeDays': s['active_days'],
        'endings': endings,
    }


@router.get('/players/{username}')
def player(username: str, db: Databases = Depends(get_db), user: CurrentUser | None = Depends(optional_user)):
    with db.transaction() as conn:
        found = _load(conn, username)
        total = pg_one(conn, f'SELECT count(*) AS played, {REC}, min(played_at) AS first, max(played_at) AS last,'
                             ' max(rating) AS peak,'
                             # The title at the latest game that reported one
                             ' (array_agg(title ORDER BY played_at DESC, game_id DESC) FILTER (WHERE title IS NOT NULL))[1] AS title'
                             ' FROM mine')
        if total['played'] == 0:
            raise ApiError(404, 'not_found', 'Player not found')
        # Position by number of games in the ranked list (v_player_totals); 1 is the most active player
        rank = pg_one(conn, 'SELECT count(*) + 1 AS rank FROM v_player_totals WHERE games > %s', (total['played'],))
        summary = _summary(conn)
        latest = pg_one(conn, 'SELECT rating FROM mine WHERE rating IS NOT NULL'
                              ' ORDER BY played_at DESC NULLS LAST, game_id DESC LIMIT 1')
        by_class = pg_execute(conn, "SELECT coalesce(time_class, 'unknown') AS time_class, count(*) AS games"
                                    ' FROM mine GROUP BY 1 ORDER BY games DESC, 1').fetchall()
        by_colour = {r['color']: _rec(r) for r in pg_execute(conn, f'SELECT color, {REC} FROM mine GROUP BY color')}
        # Rated, finished games with a known time, rating and speed, as in Levl's rating history query
        history = pg_execute(conn, "SELECT * FROM (SELECT time_class, played_at, rating, opponent, game_id,"
                                   " outcome, opponent_rating, rating_diff FROM mine"
                                   " WHERE rated IS TRUE AND result <> '*' AND played_at IS NOT NULL"
                                   ' AND rating IS NOT NULL AND time_class IS NOT NULL'
                                   ' ORDER BY played_at DESC, game_id DESC LIMIT %s) newest'
                                   ' ORDER BY played_at, game_id', (HISTORY_MAX,)).fetchall()
        # Opening family: the name before the first colon, as Lichess names variations
        openings = pg_execute(conn, f"SELECT btrim(split_part(opening, ':', 1)) AS family, color, {REC} FROM mine"
                                    ' WHERE opening IS NOT NULL GROUP BY 1, 2'
                                    ' ORDER BY games DESC, family, color LIMIT %s', (OPENINGS,)).fetchall()
        recent_ids = [r['game_id'] for r in pg_execute(
            conn, 'SELECT game_id FROM mine ORDER BY played_at DESC NULLS LAST, game_id DESC LIMIT %s', (RECENT,))]
        rows = summary_rows(conn, recent_ids)
    docs = move_docs(db, recent_ids, CARD_PROJECTION)
    empty = {'games': 0, 'won': 0, 'drew': 0, 'lost': 0}
    return {
        'username': found['username'],
        'title': total['title'],
        'rank': rank['rank'],
        **_rec(total),
        'games': total['played'],
        'firstPlayed': _iso(total['first']),
        'lastPlayed': _iso(total['last']),
        'peakRating': total['peak'],
        'latestRating': latest['rating'] if latest else None,
        'byTimeClass': [{'timeClass': r['time_class'], 'games': r['games']} for r in by_class],
        'byColour': {'white': by_colour.get('white', empty), 'black': by_colour.get('black', empty)},
        'ratingHistory': [{'timeClass': r['time_class'], 'playedAt': _iso(r['played_at']), 'rating': r['rating'],
                           'opponent': r['opponent'], 'gameId': r['game_id'], 'outcome': r['outcome'],
                           'opponentRating': r['opponent_rating'], 'ratingDiff': r['rating_diff']} for r in history],
        'summary': summary,
        'openings': [dict(_rec(r), opening=r['family'], colour=r['color']) for r in openings],
        'recentGames': [build_summary(rows[i], docs.get(i), user.id if user else None) for i in recent_ids if i in rows],
    }


@router.get('/players/{username}/games')
def player_games(username: str, request: Request, db: Databases = Depends(get_db)):
    # The player's games as table rows, newest first, with figures over everything the filters match
    q = _params(request, {'outcome', 'colour', 'timeClass', 'limit', 'offset'})
    outcome = _choice(q, 'outcome', ('won', 'drew', 'lost'), None)
    colour = _choice(q, 'colour', ('white', 'black'), None)
    time_class = _choice(q, 'timeClass', CLASSES, None)
    limit = _int(q, 'limit', 1, LIST_MAX, 20)
    offset = _int(q, 'offset', 0, OFFSET_MAX, 0)
    where, params = ['TRUE'], {'limit': limit, 'offset': offset}
    for column, value in (('outcome', outcome), ('color', colour), ('time_class', time_class)):
        if value is not None:
            where.append(f'{column} = %({column})s')
            params[column] = value
    cond = ' AND '.join(where)
    with db.transaction() as conn:
        _load(conn, username)
        s = pg_one(conn, f"""
            SELECT count(*) AS games, count(*) FILTER (WHERE outcome = 'won') AS won,
                   count(*) FILTER (WHERE outcome = 'drew') AS drew, count(*) FILTER (WHERE outcome = 'lost') AS lost,
                   {SCORE} AS score,
                   round(avg(opponent_rating))::integer AS avg_opponent,
                   round(avg(moves) FILTER (WHERE outcome IS NOT NULL), 1) AS avg_moves,
                   count(*) FILTER (WHERE outcome = 'won' AND ends_in_mate) AS mates_given,
                   count(*) FILTER (WHERE outcome = 'lost' AND ends_in_mate) AS mates_taken,
                   count(*) FILTER (WHERE outcome = 'won' AND opponent_rating > rating) AS upsets
            FROM mine WHERE {cond}""", params)
        rows = pg_execute(conn, f'SELECT *, {ENDED_BY} AS ended FROM mine WHERE {cond}'
                                ' ORDER BY played_at DESC NULLS LAST, game_id DESC'
                                ' LIMIT %(limit)s OFFSET %(offset)s', params).fetchall()
    return {
        'total': s['games'],
        'summary': {'games': s['games'], 'won': s['won'], 'drew': s['drew'], 'lost': s['lost'],
                    'score': _num(s['score']), 'avgOpponent': s['avg_opponent'], 'avgMoves': _num(s['avg_moves']),
                    'checkmatesGiven': s['mates_given'], 'checkmatesTaken': s['mates_taken'], 'upsets': s['upsets']},
        'items': [{
            'id': r['game_id'], 'playedAt': _iso(r['played_at']), 'colour': r['color'],
            'opponent': r['opponent'], 'opponentRating': r['opponent_rating'],
            'rating': r['rating'], 'ratingDiff': r['rating_diff'],
            'outcome': r['outcome'], 'result': r['result'], 'eco': r['eco'], 'opening': r['opening'],
            'timeControl': r['time_control'], 'timeClass': r['time_class'], 'moves': r['moves'],
            'endedBy': r['ended'], 'hasAnalysis': r['analysis_available'],
        } for r in rows],
    }


# Grouping key and the extra columns each breakdown adds; every column name is a constant, never user text
BREAKDOWNS = {
    'opening': {
        'key': "btrim(split_part(opening, ':', 1))",
        'where': "opening IS NOT NULL AND btrim(split_part(opening, ':', 1)) <> ''",
        'extra': "count(*) FILTER (WHERE color = 'white') AS as_white, count(*) FILTER (WHERE color = 'black') AS as_black",
        'order': 'games DESC, key',
    },
    'opponent': {
        'key': 'opponent',
        'where': 'TRUE',
        # Their rating at the latest meeting
        'extra': '(array_agg(opponent_rating ORDER BY played_at DESC NULLS LAST, game_id DESC))[1] AS opponent_rating',
        'order': 'games DESC, key',
    },
    'timeControl': {
        'key': "coalesce(time_control, '-')",
        'where': 'TRUE',
        'extra': ('max(time_class) AS time_class, max(rating) AS peak,'
                  ' (array_agg(rating ORDER BY played_at DESC NULLS LAST, game_id DESC)'
                  ' FILTER (WHERE rating IS NOT NULL))[1] AS latest_rating,'
                  f" count(*) FILTER (WHERE outcome = 'lost' AND {ENDED_BY} = 'time') AS losses_on_time"),
        'order': 'games DESC, key',
    },
    'day': {
        'key': "to_char(played_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')",
        'where': 'played_at IS NOT NULL',
        'extra': 'array_agg(time_class) FILTER (WHERE time_class IS NOT NULL) AS classes',
        'order': 'key DESC',
    },
}
BREAKDOWN_MAX = 1000


def _by_frequency(values: list[str] | None) -> list[str]:
    counts: dict[str, int] = {}
    for value in values or []:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts, key=lambda k: (-counts[k], k))


@router.get('/players/{username}/breakdown')
def player_breakdown(username: str, request: Request, db: Databases = Depends(get_db)):
    # The player's games grouped one way: by opening family, opponent, time control or UTC day
    q = _params(request, {'by'})
    by = _choice(q, 'by', tuple(BREAKDOWNS), None)
    if by is None:
        raise ApiError(422, 'validation', f"by: one of {', '.join(BREAKDOWNS)}")
    spec = BREAKDOWNS[by]
    with db.transaction() as conn:
        _load(conn, username)
        rows = pg_execute(conn, f"""
            SELECT {spec['key']} AS key, count(*) AS games,
                   count(*) FILTER (WHERE outcome = 'won') AS won, count(*) FILTER (WHERE outcome = 'drew') AS drew,
                   count(*) FILTER (WHERE outcome = 'lost') AS lost, {SCORE} AS score,
                   round(avg(opponent_rating))::integer AS avg_opponent,
                   round(avg(moves) FILTER (WHERE outcome IS NOT NULL), 1) AS avg_moves,
                   sum(rating_diff)::integer AS rating_change, max(played_at) AS last_played, {spec['extra']}
            FROM mine WHERE {spec['where']}
            GROUP BY 1 ORDER BY {spec['order']} LIMIT {BREAKDOWN_MAX}""").fetchall()
    return {'by': by, 'items': [{
        'key': r['key'], 'games': r['games'], 'won': r['won'], 'drew': r['drew'], 'lost': r['lost'],
        'score': _num(r['score']), 'avgOpponent': r['avg_opponent'], 'avgMoves': _num(r['avg_moves']),
        'ratingChange': r['rating_change'], 'lastPlayed': _iso(r['last_played']),
        'asWhite': r.get('as_white'), 'asBlack': r.get('as_black'),
        'opponentRating': r.get('opponent_rating'),
        'timeClass': r.get('time_class'), 'latestRating': r.get('latest_rating'), 'peak': r.get('peak'),
        'lossesOnTime': r.get('losses_on_time'),
        'timeClasses': _by_frequency(r['classes']) if by == 'day' else None,
    } for r in rows]}


# The player's analysed games, newest first: PostgreSQL knows the colour, the date, the result and the opponent
ANALYSED_GAMES = f"""
SELECT g.game_id, g.played_at, g.result, gp.color, {TIME_CLASS} AS time_class,
       op.username AS opponent, ogp.rating AS opponent_rating
FROM game_player gp
JOIN games g ON g.game_id = gp.game_id AND g.import_state = 'ready' AND g.analysis_available
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
JOIN game_player ogp ON ogp.game_id = gp.game_id AND ogp.color <> gp.color
JOIN players op ON op.player_id = ogp.player_id
WHERE gp.player_id = %(pid)s
ORDER BY g.played_at DESC NULLS LAST, g.game_id DESC
LIMIT %(limit)s
"""


@router.get('/players/{username}/analysis')
def player_analysis(username: str, db: Databases = Depends(get_db)):
    # Move quality over the player's analysed games. PostgreSQL lists the games and the player's colour in
    # each; one MongoDB aggregation over game_analysis computes every figure (app/analysis.py)
    if not USERNAME.fullmatch(username):
        raise ApiError(404, 'not_found', 'Player not found')
    with db.transaction() as conn:
        found = pg_one(conn, "SELECT player_id, username FROM players WHERE lichess_id = lower(%s)"
                             " AND source = 'lichess'", (username,))
        if found is None:
            raise ApiError(404, 'not_found', 'Player not found')
        totals = pg_one(conn, "SELECT count(*) AS games, count(*) FILTER (WHERE g.analysis_available) AS analysed"
                              " FROM game_player gp JOIN games g ON g.game_id = gp.game_id"
                              " AND g.import_state = 'ready' WHERE gp.player_id = %s", (found['player_id'],))
        if totals['games'] == 0:
            raise ApiError(404, 'not_found', 'Player not found')
        rows = pg_execute(conn, ANALYSED_GAMES, {'pid': found['player_id'],
                                                 'limit': analysis.PLAYER_GAMES_MAX}).fetchall()
    result = analysis.player_analysis(db, [{'id': r['game_id'], 'colour': r['color'], 'timeClass': r['time_class']}
                                           for r in rows])
    per_game = result.pop('games')

    def game_row(r: dict) -> dict:
        white_won = r['result'] == '1-0'
        outcome = ('drew' if r['result'] == '1/2-1/2' else None if r['result'] not in ('1-0', '0-1')
                   else 'won' if white_won == (r['color'] == 'white') else 'lost')
        return {'gameId': r['game_id'], 'playedAt': _iso(r['played_at']), 'colour': r['color'],
                'timeClass': r['time_class'], 'result': r['result'], 'outcome': outcome, 'opponent': r['opponent'],
                'opponentRating': r['opponent_rating'], **per_game[r['game_id']]}

    # Oldest first, for the trend chart; games whose evaluations judge none of the player's moves are left out
    series = [game_row(r) for r in reversed(rows) if r['game_id'] in per_game]
    by_id = {g['gameId']: g for g in series}
    return {
        'username': found['username'],
        'totalGames': totals['games'],
        'analysedGames': totals['analysed'],
        'gamesLimit': analysis.PLAYER_GAMES_MAX,
        # True when the player has more analysed games than were read: the figures cover the newest gamesLimit
        'limited': totals['analysed'] > len(rows),
        **result,
        'best': by_id.get(result['best']['gameId']) if result['best'] else None,
        'worst': by_id.get(result['worst']['gameId']) if result['worst'] else None,
        'series': series,
    }
