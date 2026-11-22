# Move search tokens for game_move_tokens (migration 006) and position hashes for game_positions (007)
# Token = ply << 21 | SAN code. The SAN code is computed from the SAN itself, so every machine and
# importer produces the same value. 21 bits:
# piece (3) | disambiguation file (4) | disambiguation rank (4) | capture (1) | destination (6) | promotion (3)
# backend/app/moves.py keeps an identical copy; backend/tests/test_moves.py checks that both agree.
import hashlib
import re

import chess

TOKEN_SAN_BITS = 21
TOKEN_MAX_PLIES = 1023  # ply << 21 must stay inside int4
_PIECE_CODE = {'P': 0, 'N': 1, 'B': 2, 'R': 3, 'Q': 4, 'K': 5}
_CASTLE_CODE = {'O-O': 6, 'O-O-O': 7}
_PROMO_CODE = {'': 0, 'N': 1, 'B': 2, 'R': 3, 'Q': 4}
_MOVE_RE = re.compile(r'^([KQRBN]?)([a-h]?)([1-8]?)(x?)([a-h][1-8])(?:=([QRBN]))?$')
_SUFFIX_RE = re.compile(r'[+#!?]+$')


def san_code(san):
    # san without check marks
    if san in _CASTLE_CODE:
        return _CASTLE_CODE[san] << 18
    match = _MOVE_RE.match(san)
    if not match:
        raise ValueError(f'Not a move in SAN: {san}')
    piece, hint_file, hint_rank, capture, dest, promo = match.groups()
    code = _PIECE_CODE[piece or 'P']
    code = (code << 4) | (ord(hint_file) - ord('a') + 1 if hint_file else 0)
    code = (code << 4) | (int(hint_rank) if hint_rank else 0)
    code = (code << 1) | (1 if capture else 0)
    code = (code << 6) | chess.parse_square(dest)
    code = (code << 3) | _PROMO_CODE[promo or '']
    return code


def move_token(ply, san):
    if not 1 <= ply <= TOKEN_MAX_PLIES:
        raise ValueError('Ply outside the token range')
    return (ply << TOKEN_SAN_BITS) | san_code(san)


def game_tokens(initial_fen, ucis):
    # Tokens from canonical SAN by replay; None when the game does not start from the standard position
    if initial_fen != chess.STARTING_FEN:
        return None
    board = chess.Board()
    tokens = []
    for ply, uci in enumerate(ucis[:TOKEN_MAX_PLIES], start=1):
        move = chess.Move.from_uci(uci)
        tokens.append(move_token(ply, _SUFFIX_RE.sub('', board.san(move))))
        board.push(move)
    return tokens


# Position search hashes for game_positions (migration 007)
POSITION_EARLY_PLIES = 20  # positions after plies 0 to 20 are stored; later ones are found in MongoDB


def position_hash(key):
    # 64-bit hash of the four-field position key (en passant only when legal), as a signed int8
    return int.from_bytes(hashlib.blake2b(key.encode(), digest_size=8).digest(), 'big', signed=True)


def game_positions(keys_before, final_key):
    # keys_before: position before each move; final_key: position after the last move
    keys = list(keys_before[:POSITION_EARLY_PLIES + 1]) + [final_key]
    return sorted({position_hash(key) for key in keys})
