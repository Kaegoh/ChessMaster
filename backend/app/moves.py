import hashlib
import re
from dataclasses import dataclass

import chess

from .errors import ApiError

# Stored SAN never carries check or annotation marks, so input is normalised the same way
SAN_RE = re.compile(
    r'^(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h](?:x[a-h])?[1-8](?:=[QRBN])?)$'
)
SUFFIX_RE = re.compile(r'[+#!?]+$')
LINE_MAX_PLIES = 200
PIECES = {'K': chess.KING, 'Q': chess.QUEEN, 'R': chess.ROOK, 'B': chess.BISHOP, 'N': chess.KNIGHT}


def _invalid(message: str) -> ApiError:
    return ApiError(422, 'validation', message)


def normalise_san(text: str) -> str:
    san = SUFFIX_RE.sub('', text.strip()).replace('0-0-0', 'O-O-O').replace('0-0', 'O-O')
    if not SAN_RE.match(san):
        raise _invalid(f'"{text}" is not a move in SAN, such as Nf6, exd5, O-O or e8=Q')
    return san


def position_key(board: chess.Board) -> str:
    # Same key as the importer: four FEN fields, en passant only when legal
    return ' '.join(board.fen(en_passant='legal').split()[:4])


def _empty_board_origins(piece: int, dest: int) -> int:
    # Squares from which the piece attacks dest on an empty board
    if piece == chess.KNIGHT:
        return chess.BB_KNIGHT_ATTACKS[dest]
    if piece == chess.KING:
        return chess.BB_KING_ATTACKS[dest]
    diag = chess.BB_DIAG_ATTACKS[dest][0]
    straight = chess.BB_RANK_ATTACKS[dest][0] | chess.BB_FILE_ATTACKS[dest][0]
    if piece == chess.BISHOP:
        return diag
    if piece == chess.ROOK:
        return straight
    return diag | straight


def uci_candidates(san: str, color: str) -> list[str]:
    # Every UCI move that could be written as this SAN by this colour in some position.
    # A superset: the query still checks the SAN, so results stay exact
    white = color == 'white'
    if san in ('O-O', 'O-O-O'):
        rank = '1' if white else '8'
        return [f'e{rank}{"g" if san == "O-O" else "c"}{rank}']
    if san[0] in PIECES:
        body = san[1:].replace('x', '')
        dest = chess.parse_square(body[-2:])
        hint = body[:-2]
        origins = []
        for square in chess.scan_forward(_empty_board_origins(PIECES[san[0]], dest)):
            name = chess.square_name(square)
            if all(ch in name for ch in hint):
                origins.append(name + body[-2:])
        return sorted(origins)
    # Pawn moves
    promo = ''
    if '=' in san:
        san, piece = san.split('=')
        promo = piece.lower()
    dest_file, dest_rank = san[-2], int(san[-1])
    step = -1 if white else 1
    if 'x' in san:
        origin_file = san[0]
        if abs(ord(origin_file) - ord(dest_file)) != 1:
            return []
        origins = [f'{origin_file}{dest_rank + step}']
    else:
        origins = [f'{dest_file}{dest_rank + step}']
        if (white and dest_rank == 4) or (not white and dest_rank == 5):
            origins.append(f'{dest_file}{dest_rank + 2 * step}')
    return sorted(o + san[-2:] + promo for o in origins if 1 <= int(o[1]) <= 8)


@dataclass(frozen=True)
class Line:
    sans: tuple[str, ...]  # canonical SAN without suffix
    ucis: tuple[str, ...]
    last_position: str  # position before the last move
    plies: int


def parse_line(text: str) -> Line:
    # Replays the line from the standard start; an illegal line is a client error
    tokens = [t for t in re.split(r'\s+', text.strip()) if t and not re.fullmatch(r'\d+\.+', t)]
    tokens = [re.sub(r'^\d+\.+', '', t) for t in tokens]
    if not tokens:
        raise _invalid('line: give at least one move')
    if len(tokens) > LINE_MAX_PLIES:
        raise _invalid(f'line: at most {LINE_MAX_PLIES} moves')
    board = chess.Board()
    sans, ucis, last_position = [], [], ''
    for token in tokens:
        san = normalise_san(token)
        try:
            move = board.parse_san(san)
        except ValueError:
            raise _invalid(f'line: {token} is not legal after {" ".join(sans) or "the start"}') from None
        last_position = position_key(board)
        sans.append(SUFFIX_RE.sub('', board.san(move)))
        ucis.append(move.uci())
        board.push(move)
    return Line(tuple(sans), tuple(ucis), last_position, len(tokens))


def parse_fen_position(text: str) -> str:
    # Accepts a full FEN or its first four fields; returns the stored position key
    fields = text.strip().split()
    if len(fields) == 4:
        fields += ['0', '1']
    if len(fields) != 6:
        raise _invalid('fen: give a FEN position')
    try:
        board = chess.Board(' '.join(fields))
    except ValueError:
        raise _invalid('fen: not a valid FEN position') from None
    if not board.is_valid():
        raise _invalid('fen: not a legal position')
    return position_key(board)


# Move tokens for game_move_tokens (migration 006): identical to database/importer/move_tokens.py,
# checked by tests/test_moves.py. Token = ply << 21 | SAN code computed from the SAN itself. 21 bits:
# piece (3) | disambiguation file (4) | disambiguation rank (4) | capture (1) | destination (6) | promotion (3)
TOKEN_SAN_BITS = 21
TOKEN_MAX_PLIES = 1023  # ply << 21 must stay inside int4
_PIECE_CODE = {'P': 0, 'N': 1, 'B': 2, 'R': 3, 'Q': 4, 'K': 5}
_CASTLE_CODE = {'O-O': 6, 'O-O-O': 7}
_PROMO_CODE = {'': 0, 'N': 1, 'B': 2, 'R': 3, 'Q': 4}
_MOVE_RE = re.compile(r'^([KQRBN]?)([a-h]?)([1-8]?)(x?)([a-h][1-8])(?:=([QRBN]))?$')


def san_code(san: str) -> int:
    # san must already be normalised (no check marks)
    if san in _CASTLE_CODE:
        return _CASTLE_CODE[san] << 18
    match = _MOVE_RE.match(san)
    if not match:
        raise _invalid(f'"{san}" is not a move in SAN')
    piece, hint_file, hint_rank, capture, dest, promo = match.groups()
    code = _PIECE_CODE[piece or 'P']
    code = (code << 4) | (ord(hint_file) - ord('a') + 1 if hint_file else 0)
    code = (code << 4) | (int(hint_rank) if hint_rank else 0)
    code = (code << 1) | (1 if capture else 0)
    code = (code << 6) | chess.parse_square(dest)
    code = (code << 3) | _PROMO_CODE[promo or '']
    return code


def move_token(ply: int, san: str) -> int:
    if not 1 <= ply <= TOKEN_MAX_PLIES:
        raise ValueError('ply outside the token range')
    return (ply << TOKEN_SAN_BITS) | san_code(san)


def game_tokens(initial_fen: str, ucis: list[str]) -> list[int] | None:
    # Canonical SAN by replay; None for games that do not start from the standard position
    if initial_fen != chess.STARTING_FEN:
        return None
    board = chess.Board()
    tokens = []
    for ply, uci in enumerate(ucis[:TOKEN_MAX_PLIES], start=1):
        move = chess.Move.from_uci(uci)
        tokens.append(move_token(ply, SUFFIX_RE.sub('', board.san(move))))
        board.push(move)
    return tokens


# Position search hashes for game_positions (migration 007)
POSITION_EARLY_PLIES = 20  # positions after plies 0 to 20 are stored; later ones are found in MongoDB


def position_hash(key: str) -> int:
    # 64-bit hash of the four-field position key (en passant only when legal), as a signed int8
    return int.from_bytes(hashlib.blake2b(key.encode(), digest_size=8).digest(), 'big', signed=True)


def game_positions(keys_before: list[str], final_key: str) -> list[int]:
    # keys_before: position before each move; final_key: position after the last move
    keys = list(keys_before[:POSITION_EARLY_PLIES + 1]) + [final_key]
    return sorted({position_hash(key) for key in keys})
