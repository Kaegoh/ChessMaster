# Endgame classification (database/importer/endgames.py), no database needed
import io
import random

import chess
import chess.pgn
import pytest

from app import endgames as api
from app.endgames import rules
from app.uploads import importer


def classify(placement: str) -> dict | None:
    return rules.classify(chess.Board(placement + ' w - - 0 1'))


# One position per family; the type is the stronger side first
FAMILY_CASES = [
    ('8/8/8/4k3/8/8/8/4K3', 'Pawn endgame', 'K v K'),
    ('8/5p2/8/4k3/8/8/PP6/4K3', 'Pawn endgame', 'KPP v KP'),
    ('8/8/8/4k3/8/8/8/Q3K3', 'Pieces v lone king', 'KQ v K'),
    ('8/8/8/4k3/8/8/P7/1BN1K3', 'Pieces v lone king', 'KBNP v K'),
    ('8/5p2/8/4k3/8/8/8/R3K3', 'Pieces v pawns', 'KR v KP'),
    ('8/5ppp/8/4k3/8/8/8/2N1K3', 'Pieces v pawns', 'KPPP v KN'),
    ('3q4/5p2/8/4k3/8/8/P7/Q3K3', 'Queen endgame', 'KQP v KQP'),
    ('3r4/5p2/8/4k3/8/8/8/Q3K3', 'Queen v rook', 'KQ v KRP'),
    ('3rr3/8/8/4k3/8/8/8/Q3K3', 'Queen v rook', 'KRR v KQ'),
    ('3b4/8/8/4k3/8/8/8/Q3K3', 'Queen v minor piece', 'KQ v KB'),
    ('3bn3/8/8/4k3/8/8/8/Q3K3', 'Queen v minor piece', 'KQ v KBN'),
    ('3qb3/8/8/4k3/8/8/8/Q3K3', 'Queen and pieces', 'KQB v KQ'),
    ('3rb3/8/8/4k3/8/8/8/Q3K3', 'Queen and pieces', 'KQ v KRB'),
    ('3qn3/8/8/4k3/8/8/8/R3K3', 'Queen and pieces', 'KQN v KR'),
    ('3r4/5p2/8/4k3/8/8/PP6/R3K3', 'Rook endgame', 'KRPP v KRP'),
    ('3rr3/8/8/4k3/8/8/8/R3K3', 'Rook endgame', 'KRR v KR'),
    ('3b4/8/8/4k3/8/8/8/R3K3', 'Rook v minor piece', 'KR v KB'),
    ('3nn3/8/8/4k3/8/8/8/R3K3', 'Rook v minor piece', 'KNN v KR'),
    ('3rb3/8/8/4k3/8/8/8/R3K3', 'Rook and minor pieces', 'KRB v KR'),
    ('3rb3/8/8/4k3/8/8/8/RN2K3', 'Rook and minor pieces', 'KRB v KRN'),
    ('3b4/8/8/4k3/8/8/8/RN2K3', 'Rook and minor pieces', 'KRN v KB'),
    # c8 is a light square, c1 a dark one, d1 a light one
    ('2b5/5p2/8/4k3/8/8/8/2B1K3', 'Opposite-coloured bishops', 'KBP v KB'),
    ('2b5/5p2/8/4k3/8/8/8/3BK3', 'Same-coloured bishops', 'KBP v KB'),
    ('3n4/8/8/4k3/8/8/8/2N1K3', 'Knight endgame', 'KN v KN'),
    ('3nn3/8/8/4k3/8/8/8/2N1K3', 'Knight endgame', 'KNN v KN'),
    ('3n4/8/8/4k3/8/8/8/2B1K3', 'Bishop v knight', 'KB v KN'),
    ('3n4/8/8/4k3/8/8/8/1BB1K3', 'Minor piece endgame', 'KBB v KN'),
    ('2bn4/8/8/4k3/8/8/8/2B1K3', 'Minor piece endgame', 'KBN v KB'),
    ('2bb4/8/8/4k3/8/8/8/2B1K3', 'Minor piece endgame', 'KBB v KB'),
]


@pytest.mark.parametrize('placement, family, kind', FAMILY_CASES)
def test_family_and_type(placement, family, kind):
    value = classify(placement)
    assert (value['family'], value['type']) == (family, kind)


def test_every_family_is_covered_and_named_once():
    assert {case[1] for case in FAMILY_CASES} == set(rules.FAMILIES)
    assert len(set(rules.FAMILIES)) == len(rules.FAMILIES) == 15


@pytest.mark.parametrize('placement, family, kind', FAMILY_CASES)
def test_colours_do_not_matter(placement, family, kind):
    # The same position with colours swapped: same family and type, signatures exchanged
    board = chess.Board(placement + ' w - - 0 1')
    value, swapped = rules.classify(board), rules.classify(board.mirror())
    assert (swapped['family'], swapped['type']) == (family, kind)
    assert (swapped['white'], swapped['black']) == (value['black'], value['white'])


def test_signatures():
    value = classify('1RBNK3/PP6/8/8/4k3/8/5ppp/3rb3')
    assert (value['white'], value['black']) == ('KRBNPP', 'KRBPPP')
    assert value['type'] == 'KRBNPP v KRBPPP'
    assert api.TYPE_RE.fullmatch(value['type'])


@pytest.mark.parametrize('white, black, expected', [
    # 13 points of pieces a side is the limit; pawns and the king do not count
    ('RRB', 'rrb', 'Rook and minor pieces'),
    ('QN', 'q', 'Queen and pieces'),
    ('QNPPPPPPPP', 'qpppppppp', 'Queen and pieces'),
    ('QR', 'q', None),          # 14 on the white side
    ('Q', 'qr', None),          # 14 on the black side
    ('RRN', 'rrbn', None),      # 13 against 16
    ('QQ', 'k', None),          # 18 after a promotion
    ('BBNN', 'bbnn', 'Minor piece endgame'),   # 12 each
    ('BBNNP', 'rrn', 'Rook and minor pieces'),  # 12 against 13
])
def test_thirteen_point_boundary(white, black, expected):
    board = chess.Board(None)
    board.set_piece_at(chess.E1, chess.Piece.from_symbol('K'))
    board.set_piece_at(chess.E8, chess.Piece.from_symbol('k'))
    free = {chess.WHITE: iter([chess.A1, chess.B1, chess.C1, chess.D1, chess.F1, chess.A2, chess.B2, chess.C2,
                               chess.D2, chess.E2, chess.F2, chess.G2, chess.H2]),
            chess.BLACK: iter([chess.A8, chess.B8, chess.C8, chess.D8, chess.F8, chess.A7, chess.B7, chess.C7,
                               chess.D7, chess.E7, chess.F7, chess.G7, chess.H7])}
    for symbol in white + black.replace('k', ''):
        piece = chess.Piece.from_symbol(symbol)
        board.set_piece_at(next(free[piece.color]), piece)
    value = rules.classify(board)
    assert (value['family'] if value else None) == expected


@pytest.mark.parametrize('white, black, kind', [
    ('KQ', 'KRR', 'KRR v KQ'),          # 10 points against 9
    ('KRP', 'KBN', 'KRP v KBN'),        # 6 each, 2 men each: rook before bishop
    ('KBN', 'KRP', 'KRP v KBN'),
    ('KR', 'KBPP', 'KBPP v KR'),        # 5 each: three men against one
    ('KB', 'KN', 'KB v KN'),
    ('KN', 'KB', 'KB v KN'),
    ('KPPP', 'KN', 'KPPP v KN'),        # 3 each: more men
    ('KRPP', 'KRPP', 'KRPP v KRPP'),
])
def test_stronger_side_first(white, black, kind):
    board = chess.Board(None)
    squares = {chess.WHITE: iter(chess.SquareSet(chess.BB_RANK_1 | chess.BB_RANK_2)),
               chess.BLACK: iter(chess.SquareSet(chess.BB_RANK_8 | chess.BB_RANK_7))}
    for color, text in ((chess.WHITE, white), (chess.BLACK, black)):
        for symbol in text:
            board.set_piece_at(next(squares[color]), chess.Piece(chess.PIECE_SYMBOLS.index(symbol.lower()), color))
    assert rules.classify(board)['type'] == kind


def last_of(fen: str, uci: str) -> dict:
    return {'position_before': ' '.join(fen.split()[:4]), 'uci': uci}


@pytest.mark.parametrize('fen, uci, kind, family', [
    # Promotion to a queen, with and without a capture; under-promotion
    ('8/4P3/8/8/8/2k5/8/4K3 w - - 0 1', 'e7e8q', 'KQ v K', 'Pieces v lone king'),
    ('3r4/4P3/8/8/8/2k5/8/4K3 w - - 0 1', 'e7d8q', 'KQ v K', 'Pieces v lone king'),
    ('8/4P3/8/8/8/2k5/7p/4K3 w - - 0 1', 'e7e8n', 'KN v KP', 'Pieces v pawns'),
    # A promotion that takes one side over the limit is no endgame
    ('8/4P3/8/8/8/2k5/8/R3K3 w - - 0 1', 'e7e8q', None, None),
    # The capture that reaches the endgame
    ('8/8/8/8/8/2k5/3q4/3QK3 w - - 0 1', 'd1d2', 'KQ v K', 'Pieces v lone king'),
    ('8/8/8/8/8/2k5/4p3/4K3 w - - 0 1', 'e1e2', 'K v K', 'Pawn endgame'),
    # En passant removes the pawn beside, not on, the target square
    ('8/8/8/3pP3/8/2k5/8/4K3 w - d6 0 1', 'e5d6', 'KP v K', 'Pawn endgame'),
    # Castling keeps the rook
    ('4k3/8/8/8/8/8/8/4K2R w K - 0 1', 'e1g1', 'KR v K', 'Pieces v lone king'),
    # Black moves last
    ('8/8/8/8/8/2k5/3p4/4K3 b - - 0 1', 'd2d1r', 'KR v K', 'Pieces v lone king'),
])
def test_final_position_from_the_last_move(fen, uci, kind, family):
    value = rules.game_endgame(fen, last_of(fen, uci))
    assert (value and value['type'], value and value['family']) == (kind, family)


def test_game_without_moves_has_no_endgame():
    assert rules.game_endgame('8/8/8/4k3/8/8/8/R3K3 w - - 0 1', None) is None
    assert rules.game_endgame(chess.STARTING_FEN, None) is None
    # The start position itself is far over the limit
    assert rules.classify(chess.Board()) is None


def test_last_move_shortcut_equals_full_replay():
    # 300 random games played to the end or 160 plies: the board from the stored position before the last
    # move plus that move equals the board from replaying every move, and so does the label
    rng = random.Random(2003)
    labelled = 0
    for _ in range(300):
        board = chess.Board()
        last = None
        for _ in range(rng.randrange(1, 160)):
            moves = list(board.legal_moves)
            if not moves:
                break
            move = rng.choice(moves)
            last = {'position_before': ' '.join(board.fen(en_passant='legal').split()[:4]), 'uci': move.uci()}
            board.push(move)
        short = rules.final_board(chess.STARTING_FEN, last)
        assert short.board_fen() == board.board_fen()
        assert rules.classify(short) == rules.classify(board)
        labelled += rules.classify(board) is not None
    assert labelled > 20


def test_label_reads_both_document_versions():
    value = classify('3r4/5p2/8/4k3/8/8/PP6/R3K3')
    assert api.label({'schema_version': 2, 'endgame': value}) == {'family': 'Rook endgame', 'type': 'KRPP v KRP'}
    assert api.label({'schema_version': 2, 'endgame': None}) is None
    assert api.label({'schema_version': 1}) is None  # not upgraded yet
    assert api.label(None) is None


HEADERS = ('[Event "Rated Blitz game"]\n[Site "https://lichess.org/tstAbc12"]\n[White "tst_white"]\n'
           '[Black "tst_black"]\n[Result "{result}"]\n[UTCDate "2025.01.02"]\n[UTCTime "10:00:00"]\n')


def prepared(movetext: str, result: str, fen: str | None = None):
    raw = HEADERS.format(result=result) + (f'[SetUp "1"]\n[FEN "{fen}"]\n' if fen else '') + f'\n{movetext} {result}\n'
    game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
    return importer.prepare(game, raw)


def test_importer_writes_version_2_documents():
    middle = prepared('1. e4 e5 2. Nf3 Nc6', '1/2-1/2')[4]
    assert middle['schema_version'] == 2 and middle['endgame'] is None
    ending = prepared('1. Rh3+ Kd4 2. Rh2', '1/2-1/2', '8/8/8/8/8/4k3/4p3/4K2R w - - 0 1')[4]
    assert ending['schema_version'] == 2
    assert ending['endgame'] == {'family': 'Pieces v pawns', 'type': 'KR v KP', 'white': 'KR', 'black': 'KP'}
    # The stored value is what the backfill computes from the last move alone
    assert ending['endgame'] == rules.game_endgame(ending['initial_fen'], ending['moves'][-1])
    empty = prepared('', '1-0', '8/8/8/8/8/4k3/4p3/4K2R w - - 0 1')[4]
    assert empty['moves'] == [] and empty['schema_version'] == 2 and empty['endgame'] is None
    # The analysis document keeps its own version
    assert prepared('1. e4 { [%eval 0.2] } e5 { [%eval 0.1] }', '1-0')[5]['schema_version'] == 1


def test_importer_accepts_a_stored_version_1_document():
    # Re-importing a game whose document the backfill has not upgraded yet is not a conflict
    new = prepared('1. Rh3+ Kd4 2. Rh2', '1/2-1/2', '8/8/8/8/8/4k3/4p3/4K2R w - - 0 1')[4]
    old = {key: value for key, value in new.items() if key != 'endgame'} | {'schema_version': 1}
    assert importer.same_document(new, new) and importer.same_document(old, new)
    assert not importer.same_document(dict(old, original_pgn='other'), new)
    assert not importer.same_document(dict(new, endgame=None), new)
    assert not importer.same_document(dict(old, endgame=None), new)
