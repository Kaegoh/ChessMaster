import logging
from datetime import timezone

from .chess_rules import STANDARD_START, ended_by, final_position, speed_sql
from .db import Databases, pg_execute
from .endgames import label as endgame_label
from .timing import timed

log = logging.getLogger('chessmaster')

# Names and ratings joined only for the rows being returned
SUMMARY_SQL = f"""
SELECT g.game_id, g.result, g.termination, g.played_at, g.analysis_available,
       g.uploaded_by, u.username AS uploader,
       o.eco, o.name AS opening,
       tc.notation AS time_control, {speed_sql('tc')} AS time_class,
       wp.username AS white, w.rating AS white_rating,
       bp.username AS black, b.rating AS black_rating
FROM games g
LEFT JOIN opening o ON o.opening_id = g.opening_id
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
LEFT JOIN users u ON u.user_id = g.uploaded_by
LEFT JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
LEFT JOIN players wp ON wp.player_id = w.player_id
LEFT JOIN game_player b ON b.game_id = g.game_id AND b.color = 'black'
LEFT JOIN players bp ON bp.player_id = b.player_id
WHERE g.game_id = ANY(%(ids)s) AND g.import_state = 'ready'
"""

# Only the last move is needed for a card. endgame exists on schema_version 2 documents only (migration 006)
CARD_PROJECTION = {'initial_fen': 1, 'moves': {'$slice': -1}, 'endgame': 1}
DETAIL_PROJECTION = {
    'initial_fen': 1,
    'endgame': 1,
    'moves.san': 1,
    'moves.uci': 1,
    'moves.move_number': 1,
    'moves.position_before': 1,
}


def summary_rows(conn, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    rows = pg_execute(conn, SUMMARY_SQL, {'ids': ids}).fetchall()
    return {row['game_id']: row for row in rows}


def move_docs(db: Databases, ids: list[str], projection: dict) -> dict[str, dict]:
    if not ids:
        return {}
    with timed('mongo'):
        docs = list(db.mongo.game_moves.find({'_id': {'$in': ids}}, projection))
    return {doc['_id']: doc for doc in docs}


def original_pgn(db: Databases, game_id: str) -> str | None:
    # The PGN text kept with the moves (MongoDB game_moves), None when the document or the field is missing
    with timed('mongo'):
        doc = db.mongo.game_moves.find_one({'_id': game_id}, {'original_pgn': 1})
    pgn = doc.get('original_pgn') if doc else None
    return pgn if isinstance(pgn, str) and pgn else None


def evaluations(db: Databases, game_id: str, plies: int) -> list[dict | None] | None:
    # Engine scores stored with the game (MongoDB game_analysis), one entry per ply from White's side:
    # {'cp': centipawns} or {'mate': moves to mate, negative when Black mates}, None where the source had none
    with timed('mongo'):
        doc = db.mongo.game_analysis.find_one({'_id': game_id}, {'evaluations': 1})
    if doc is None:
        log.warning('Analysed game %s has no game_analysis document', game_id)
        return None
    scores: list[dict | None] = [None] * plies
    for item in doc.get('evaluations') or []:
        ply = item.get('ply')
        if not isinstance(ply, int) or not 1 <= ply <= plies:
            continue
        if item.get('mate') is not None:
            scores[ply - 1] = {'mate': item['mate']}
        elif item.get('cp') is not None:
            scores[ply - 1] = {'cp': item['cp']}
    return scores


def _iso(moment) -> str | None:
    if moment is None:
        return None
    return moment.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def build_summary(row: dict, doc: dict | None, user_id: int | None) -> dict:
    last = None
    final_fen = None
    is_mate = None
    if doc is None:
        # A ready row must have moves; report rather than fail the whole page
        log.warning('Ready game %s has no game_moves document', row['game_id'])
    else:
        moves = doc.get('moves') or []
        last = moves[-1] if moves else None
        final_fen, is_mate = final_position(doc['initial_fen'], last)
    return {
        'id': row['game_id'],
        'white': row['white'],
        'black': row['black'],
        'whiteRating': row['white_rating'],
        'blackRating': row['black_rating'],
        'result': row['result'],
        'eco': row['eco'],
        'opening': row['opening'],
        'timeControl': row['time_control'],
        'timeClass': row['time_class'],
        'playedAt': _iso(row['played_at']),
        'termination': row['termination'],
        'endedBy': ended_by(row['result'], row['termination'], is_mate),
        'moveCount': (last['move_number'] if last else 0) if doc is not None else None,
        'finalFen': final_fen,
        'lastMove': last['uci'] if last else None,
        # {family, type} of the final position; None when it is not an endgame or the document is not labelled yet
        'endgame': endgame_label(doc),
        'hasAnalysis': row['analysis_available'],
        'uploadedBy': row['uploader'],
        'isMine': user_id is not None and row['uploaded_by'] == user_id,
    }


def build_detail(row: dict, doc: dict, user_id: int | None) -> dict:
    moves = doc.get('moves') or []
    card_doc = {'initial_fen': doc['initial_fen'], 'moves': moves[-1:], 'endgame': doc.get('endgame')}
    detail = build_summary(row, card_doc, user_id)
    detail['moves'] = [move['san'] for move in moves]
    detail['initialFen'] = None if doc['initial_fen'] == STANDARD_START else doc['initial_fen']
    return detail
