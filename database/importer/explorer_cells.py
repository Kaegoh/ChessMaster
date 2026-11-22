# Explorer counts for the MongoDB collection explorer_buckets (MongoDB migration 003).
# The builder (build_explorer.py) and the backend (explorer endpoint, upload, edit and delete) both count
# through these functions, so precomputed and live counts follow one rule.
#
# A game reaches the positions before plies 1 to 21 and its final position: the same set as the
# PostgreSQL table game_positions, so a position's game count equals the /games?fen= total.
# Bucket document: _id {p: position key or '*' for all games, b: rating band}, with
#   cells: {"m|t|a|r": {m, t, a, r, n, w, d, l}}  exact rating sum r, read only for partly covered bands
#   sums:  {"m|t|a": {m, t, a, n, w, d, l}}       the same counts rolled up over r
# Keyed objects let the backend apply changes with plain atomic $inc updates (MongoDB migration 004).
# m next move (UCI) or None for the position itself (each game once), t time class or None,
# a analysed, n games, w white wins, d draws, l black wins.
# Head document: _id {p, b: 'head'}, games: count at build time. It marks a precomputed position.
import chess

EARLY_PLIES = 21
BAND_WIDTH = 200  # rating sum, so 100 points of average rating
NO_BAND = -1
SCOPE = '*'
HEAD = 'head'
RESULT_SLOT = {'1-0': 1, '1/2-1/2': 2, '0-1': 3}


def time_class(base, increment):
    # Lichess speed rule as in backend/app/chess_rules.py speed_sql; ultrabullet counts as bullet
    if base is None:
        return None
    estimate = base + 40 * increment
    if estimate < 180:
        return 'bullet'
    if estimate < 480:
        return 'blitz'
    if estimate < 1500:
        return 'rapid'
    return 'classical'


def band(rating_sum):
    return NO_BAND if rating_sum is None else rating_sum // BAND_WIDTH


def position_key(board):
    return ' '.join(board.fen(en_passant='legal').split()[:4])


def final_key(initial_fen, last):
    # Position after the last move, rebuilt from the stored position before it
    if last is None:
        return position_key(chess.Board(initial_fen))
    board = chess.Board(last['position_before'] + ' 0 1')
    board.push_uci(last['uci'])
    return position_key(board)


def reached(early, final):
    # {position: set of next moves} for a game's early moves [(position_before, uci)] and final position
    positions = {}
    for key, uci in early[:EARLY_PLIES]:
        positions.setdefault(key, set()).add(uci)
    positions.setdefault(final, set())
    return positions


def add_game(acc, positions, meta, sign=1, keep=None, scope=True):
    # Adds one game's counts to acc {(p, b): {(m, t, a, r): [n, w, d, l]}}.
    # meta = (result, time class, rating sum or None, analysed); keep limits the positions counted.
    result, klass, rating_sum, analysed = meta
    slot = RESULT_SLOT.get(result)
    b = band(rating_sum)

    def bump(p, m):
        counts = acc.setdefault((p, b), {}).setdefault((m, klass, analysed, rating_sum), [0, 0, 0, 0])
        counts[0] += sign
        if slot is not None:
            counts[slot] += sign

    if scope:
        bump(SCOPE, None)
    for p, moves in positions.items():
        if keep is not None and p not in keep:
            continue
        bump(p, None)
        for m in moves:
            bump(p, m)
    return acc


def _part(value):
    if value is None:
        return '-'
    if isinstance(value, bool):
        return '1' if value else '0'
    return str(value)


def cell_key(m, t, a, r=None, rolled=False):
    parts = (m, t, a) if rolled else (m, t, a, r)
    return '|'.join(_part(v) for v in parts)


def _rolled(cells):
    # {(m, t, a, r): counts} summed over r into {(m, t, a): counts}
    sums = {}
    for (m, t, a, _), counts in cells.items():
        total = sums.setdefault((m, t, a), [0, 0, 0, 0])
        for i, value in enumerate(counts):
            total[i] += value
    return sums


def documents(acc):
    # Bucket documents from accumulated counts, with empty cells left out
    docs = []
    for (p, b), cells in acc.items():
        kept = {k: v for k, v in cells.items() if v[0] != 0}
        if not kept:
            continue
        docs.append({'_id': {'p': p, 'b': b},
                     'cells': {cell_key(*k): {'m': k[0], 't': k[1], 'a': k[2], 'r': k[3],
                                              'n': n, 'w': w, 'd': d, 'l': l}
                               for k, (n, w, d, l) in sorted(kept.items(), key=lambda item: str(item[0]))},
                     'sums': {cell_key(*k, rolled=True): {'m': k[0], 't': k[1], 'a': k[2], 'n': n, 'w': w, 'd': d, 'l': l}
                              for k, (n, w, d, l) in _rolled(kept).items()}})
    return docs


def update_doc(cells):
    # One atomic update applying signed deltas {(m, t, a, r): [n, w, d, l]} to a bucket document (upsert creates
    # it): $inc the counts, $set the dimension fields. Cells that reach zero stay with n = 0 until a rebuild
    inc, fields = {}, {}
    for prefix, rows, rolled in (('cells', cells, False), ('sums', _rolled(cells), True)):
        for k, counts in rows.items():
            if not any(counts):
                continue
            path = f'{prefix}.{cell_key(*k, rolled=rolled)}'
            for name, value in zip(('n', 'w', 'd', 'l'), counts):
                inc[f'{path}.{name}'] = value
            for name, value in zip(('m', 't', 'a', 'r'), k):
                fields[f'{path}.{name}'] = value
    return {'$inc': inc, '$set': fields} if inc else None


def decrement_guard(update):
    # Filter conditions so a decrement applies only while every lowered count stays at zero or above;
    # stale buckets (games never counted) then leave the document unchanged instead of going negative
    return {path: {'$gte': -value} for path, value in update['$inc'].items() if value < 0}
