# Endgame type of a game's final position, stored as game_moves.endgame (MongoDB migration 006, schema_version 2).
# One definition shared by the importers (import_lichess.prepare), the backfill (backfill_endgames.py) and the
# backend (backend/app/endgames.py validates family names against FAMILIES), so every writer labels alike.
#
# Endgame (Speelman's definition): each side has at most 13 points of pieces, counting Q 9, R 5, B 3, N 3 and
# not counting the king or pawns. Any other final position, and a game without moves, has endgame: null.
#
# Stored value: {family, type, white, black}
#   white, black  material signature of each side: K, then Q R B N in that order, then one P per pawn ("KRPP")
#   type          both signatures, stronger side first, so colours do not matter ("KRPP v KRP").
#                 Stronger: more points (Q 9, R 5, B 3, N 3, P 1); then more men; then the larger count of
#                 queens, rooks, bishops, knights, pawns compared in that order
#   family        one of FAMILIES, decided by the pieces only (pawns are ignored except in the first three rows).
#                 First matching row wins:
#     neither side has a piece                                   Pawn endgame (includes bare kings)
#     one side has pieces, the other only its king               Pieces v lone king
#     one side has pieces, the other only king and pawns         Pieces v pawns
#     -- both sides have pieces; a queen is on the board --
#     both sides have only queens                                Queen endgame
#     one side only queens, the other only rooks                 Queen v rook
#     one side only queens, the other only bishops and knights   Queen v minor piece
#     any other material with a queen                            Queen and pieces
#     -- no queen; a rook is on the board --
#     both sides have only rooks                                 Rook endgame
#     one side only rooks, the other only bishops and knights    Rook v minor piece
#     any other material with a rook                             Rook and minor pieces
#     -- only bishops and knights --
#     one bishop each, on squares of different colours           Opposite-coloured bishops
#     one bishop each, on squares of the same colour             Same-coloured bishops
#     both sides have only knights                               Knight endgame
#     one bishop against one knight                              Bishop v knight
#     anything else (bishop pair v knight, ...)                  Minor piece endgame
import chess

SCHEMA_VERSION = 2
PIECE_LIMIT = 13  # Speelman: points of pieces per side, king and pawns not counted
POINTS = {chess.QUEEN: 9, chess.ROOK: 5, chess.BISHOP: 3, chess.KNIGHT: 3, chess.PAWN: 1}
_ORDER = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)
_LETTER = {chess.QUEEN: 'Q', chess.ROOK: 'R', chess.BISHOP: 'B', chess.KNIGHT: 'N', chess.PAWN: 'P'}

# Display order: by the heaviest piece on the board
FAMILIES = (
    'Pawn endgame',
    'Pieces v lone king',
    'Pieces v pawns',
    'Queen endgame',
    'Queen v rook',
    'Queen v minor piece',
    'Queen and pieces',
    'Rook endgame',
    'Rook v minor piece',
    'Rook and minor pieces',
    'Opposite-coloured bishops',
    'Same-coloured bishops',
    'Knight endgame',
    'Bishop v knight',
    'Minor piece endgame',
)


def _counts(board, color):
    # (queens, rooks, bishops, knights, pawns)
    return tuple(chess.popcount(board.pieces_mask(piece, color)) for piece in _ORDER)


def signature(counts):
    return 'K' + ''.join(_LETTER[piece] * n for piece, n in zip(_ORDER, counts))


def _strength(counts):
    return sum(POINTS[piece] * n for piece, n in zip(_ORDER, counts)), sum(counts), counts


def _family(board, white, black):
    wq, wr, wb, wn, wp = white
    bq, br, bb, bn, bp = black
    white_pieces, black_pieces = wq + wr + wb + wn, bq + br + bb + bn
    if not white_pieces and not black_pieces:
        return 'Pawn endgame'
    if not white_pieces or not black_pieces:
        return 'Pieces v pawns' if (bp if white_pieces else wp) else 'Pieces v lone king'
    # What each side's pieces are: only queens, only rooks, only minor pieces, or a mixture
    kinds = []
    for q, r, minor in ((wq, wr, wb + wn), (bq, br, bb + bn)):
        kinds.append('Q' if not r + minor else 'R' if not q + minor else 'm' if not q + r else 'x')
    pair = set(kinds)
    if wq + bq:
        if pair == {'Q'}:
            return 'Queen endgame'
        if pair == {'Q', 'R'}:
            return 'Queen v rook'
        if pair == {'Q', 'm'}:
            return 'Queen v minor piece'
        return 'Queen and pieces'
    if wr + br:
        if pair == {'R'}:
            return 'Rook endgame'
        if pair == {'R', 'm'}:
            return 'Rook v minor piece'
        return 'Rook and minor pieces'
    if (wb, wn, bb, bn) == (1, 0, 1, 0):
        light = chess.BB_LIGHT_SQUARES
        same = bool(board.pieces_mask(chess.BISHOP, chess.WHITE) & light) \
            == bool(board.pieces_mask(chess.BISHOP, chess.BLACK) & light)
        return 'Same-coloured bishops' if same else 'Opposite-coloured bishops'
    if not wb and not bb:
        return 'Knight endgame'
    if (wb + wn, bb + bn) == (1, 1):
        return 'Bishop v knight'
    return 'Minor piece endgame'


def classify(board):
    # The endgame value for a position, or None when either side has more than PIECE_LIMIT points of pieces
    white, black = _counts(board, chess.WHITE), _counts(board, chess.BLACK)
    for q, r, b, n, _ in (white, black):
        if 9 * q + 5 * r + 3 * (b + n) > PIECE_LIMIT:
            return None
    first, second = (white, black) if _strength(white) >= _strength(black) else (black, white)
    return {
        'family': _family(board, white, black),
        'type': f'{signature(first)} v {signature(second)}',
        'white': signature(white),
        'black': signature(black),
    }


def final_board(initial_fen, last_move):
    # Board after the last move: the stored position before it plus that one move, no replay.
    # last_move is the last element of game_moves.moves ({position_before, uci}), None for a game without moves
    if last_move is None:
        return chess.Board(initial_fen)
    board = chess.Board(last_move['position_before'] + ' 0 1')
    board.push(chess.Move.from_uci(last_move['uci']))
    return board


def game_endgame(initial_fen, last_move):
    # What a version 2 game_moves document stores in endgame
    if last_move is None:
        return None
    return classify(final_board(initial_fen, last_move))
