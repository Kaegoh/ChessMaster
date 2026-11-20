import chess
import pytest

from app.errors import ApiError
from app.moves import normalise_san, parse_fen_position, parse_line, position_key, uci_candidates


@pytest.mark.parametrize('text, san', [
    ('Nf6', 'Nf6'), ('Nf6+', 'Nf6'), ('Qh4#', 'Qh4'), ('e4!?', 'e4'), ('0-0', 'O-O'), ('0-0-0+', 'O-O-O'),
    ('exd5', 'exd5'), ('e8=Q+', 'e8=Q'), ('Ngf3', 'Ngf3'), ('R1e2', 'R1e2'), ('Qh4xe1', 'Qh4xe1'),
])
def test_normalise_san(text, san):
    assert normalise_san(text) == san


@pytest.mark.parametrize('text', ['', 'Nf9', 'Pe4', 'e4e5', 'Kxx1', 'O-O-O-O', 'nf3', 'e8=K'])
def test_normalise_san_rejects(text):
    with pytest.raises(ApiError):
        normalise_san(text)


def test_candidates_cover_known_moves():
    assert uci_candidates('O-O', 'white') == ['e1g1']
    assert uci_candidates('O-O-O', 'black') == ['e8c8']
    assert uci_candidates('e4', 'white') == ['e2e4', 'e3e4']
    assert uci_candidates('e5', 'black') == ['e6e5', 'e7e5']
    assert uci_candidates('exd5', 'white') == ['e4d5']
    assert uci_candidates('exd6', 'white') == ['e5d6']  # also en passant
    assert uci_candidates('e8=Q', 'white') == ['e7e8q']
    assert uci_candidates('dxe1=N', 'black') == ['d2e1n']
    assert set(uci_candidates('Nf6', 'black')) == {'d5f6', 'd7f6', 'e4f6', 'e8f6', 'g4f6', 'g8f6', 'h5f6', 'h7f6'}
    assert uci_candidates('Ngf6', 'black') == ['g4f6', 'g8f6']
    assert uci_candidates('N4f6', 'black') == ['e4f6', 'g4f6']
    assert len(uci_candidates('Qd4', 'white')) == 27
    assert uci_candidates('axc3', 'white') == []


def test_candidates_contain_every_legal_move_in_random_games():
    import random
    rng = random.Random(7)
    for _ in range(300):
        board = chess.Board()
        for _ in range(rng.randint(1, 120)):
            moves = list(board.legal_moves)
            if not moves:
                break
            move = rng.choice(moves)
            san = normalise_san(board.san(move))
            color = 'white' if board.turn else 'black'
            assert move.uci() in uci_candidates(san, color), (board.fen(), san)
            board.push(move)


def test_parse_line():
    line = parse_line('1. e4 c5 2. Nf3+ d6')
    assert line.sans == ('e4', 'c5', 'Nf3', 'd6')
    assert line.ucis == ('e2e4', 'c7c5', 'g1f3', 'd7d6')
    assert line.plies == 4
    board = chess.Board()
    for u in line.ucis[:-1]:
        board.push_uci(u)
    assert line.last_position == position_key(board)
    assert parse_line('f3 e5 g4 Qh4#').sans[-1] == 'Qh4'


@pytest.mark.parametrize('text', ['', 'e4 e4', 'Nf6', 'e4 ' * 41])
def test_parse_line_rejects(text):
    with pytest.raises(ApiError):
        parse_line(text)


def test_position_key_includes_only_legal_en_passant():
    board = chess.Board()
    board.push_san('e4')
    assert position_key(board) == 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -'
    assert parse_fen_position('rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1') == position_key(board)
    with pytest.raises(ApiError):
        parse_fen_position('not a fen')


def test_san_code_is_unique_for_every_legal_san():
    import random
    from app.moves import san_code
    rng = random.Random(11)
    seen = {}
    for _ in range(400):
        board = chess.Board()
        for _ in range(rng.randint(1, 150)):
            moves = list(board.legal_moves)
            if not moves:
                break
            for move in moves:
                san = normalise_san(board.san(move))
                code = san_code(san)
                assert 0 <= code < 2 ** 21
                assert seen.setdefault(code, san) == san
            board.push(rng.choice(moves))


def test_move_token_layout_and_range():
    from app.moves import move_token, san_code
    assert move_token(1, 'e4') == (1 << 21) | san_code('e4')
    assert move_token(1023, 'O-O-O') < 2 ** 31
    assert move_token(3, 'Nf6') != move_token(4, 'Nf6')
    with pytest.raises(ValueError):
        move_token(1024, 'e4')
    with pytest.raises(ValueError):
        move_token(0, 'e4')


def test_game_tokens():
    from app.moves import game_tokens, move_token
    ucis = ['f2f3', 'e7e5', 'g2g4', 'd8h4']
    assert game_tokens(chess.STARTING_FEN, ucis) == [
        move_token(1, 'f3'), move_token(2, 'e5'), move_token(3, 'g4'), move_token(4, 'Qh4')]
    assert game_tokens(chess.STARTING_FEN, []) == []
    assert game_tokens('8/8/8/8/8/8/8/K6k w - - 0 1', ['a1a2']) is None


def test_backend_and_importer_tokens_agree():
    # The importer writes the tokens and the backend queries them, so both copies must agree
    import importlib.util
    import random
    from pathlib import Path
    from app.moves import POSITION_EARLY_PLIES, game_positions, game_tokens, position_key
    path = Path(__file__).resolve().parents[2] / 'database' / 'importer' / 'move_tokens.py'
    spec = importlib.util.spec_from_file_location('importer_move_tokens', path)
    importer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(importer)
    rng = random.Random(5)
    for _ in range(300):
        board = chess.Board()
        for _ in range(rng.randint(0, 200)):
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rng.choice(moves))
        ucis = [m.uci() for m in board.move_stack]
        assert game_tokens(chess.STARTING_FEN, ucis) == importer.game_tokens(chess.STARTING_FEN, ucis)
        replay = chess.Board()
        keys = []
        for move in board.move_stack:
            keys.append(position_key(replay))
            replay.push(move)
        final = position_key(replay)
        assert game_positions(keys, final) == importer.game_positions(keys, final)
        assert len(game_positions(keys, final)) <= POSITION_EARLY_PLIES + 2
