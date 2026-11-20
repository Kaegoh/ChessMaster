from datetime import datetime, timezone

import chess
import pytest
from starlette.datastructures import QueryParams

from app import search
from app.chess_rules import ended_by, final_position
from app.errors import ApiError


def parse(query: str):
    return search.parse_page_request(QueryParams(query))


def error_of(query: str) -> ApiError:
    with pytest.raises(ApiError) as caught:
        parse(query)
    return caught.value


def test_eco_bounds_cover_blocks():
    assert search.eco_bounds('C5', None) == ('C50', 'C59')
    assert search.eco_bounds('B20', None) == ('B20', 'B20')
    assert search.eco_bounds('B21', 'C5') == ('B21', 'C59')
    assert search.eco_bounds(None, 'A1') == ('A00', 'A19')
    assert search.eco_bounds('C', None) == ('C00', 'C99')
    assert search.eco_bounds(None, None) == (None, None)


@pytest.mark.parametrize('query', ['ecoFrom=Z1', 'ecoFrom=C500', 'ecoFrom=C6&ecoTo=C5'])
def test_eco_rejects_bad_input(query):
    assert error_of(query).status == 422


def test_defaults():
    req = parse('')
    assert (req.sort, req.limit, req.cursor) == ('newest', 8, None)
    assert req.filters == search.GameFilters()


def test_parses_all_filters():
    req = parse(
        'player=Alice&side=white&opponent=bob&opening=Sicilian&ecoFrom=b2&ratingMin=1500'
        '&ratingMax=2000&ratingOf=black&dateFrom=2025-01-02&dateTo=2025-01-03'
        '&timeClass=blitz,bullet&timeControl=180%2B0&result=1-0,1/2-1/2&analysed=true'
        '&uploaded=false&sort=rating&limit=20'
    )
    f = req.filters
    assert (f.player, f.side, f.opponent, f.opening) == ('Alice', 'white', 'bob', 'Sicilian')
    assert (f.eco_lo, f.eco_hi) == ('B20', 'B29')
    assert (f.rating_min, f.rating_max, f.rating_of) == (1500, 2000, 'black')
    assert f.date_from == datetime(2025, 1, 2, tzinfo=timezone.utc)
    assert f.date_to == datetime(2025, 1, 4, tzinfo=timezone.utc)
    assert f.time_classes == ['blitz', 'bullet']
    assert f.time_control == '180+0'
    assert f.results == ['1-0', '1/2-1/2']
    assert (f.analysed, f.uploaded) == (True, False)
    assert (req.sort, req.limit) == ('rating', 20)


def test_exact_flag_parses():
    assert parse('player=a&exact=true').filters.exact is True
    assert parse('opponent=a&exact=false').filters.exact is False
    assert parse('player=a').filters.exact is False


def test_blank_values_are_ignored():
    assert parse('player=&opening=%20%20').filters == search.GameFilters()


@pytest.mark.parametrize('sort', ['shortest', 'longest'])
def test_length_sorts_parse(sort):
    assert parse(f'sort={sort}').sort == sort


def test_length_cursor_rejects_negative_key():
    from app.search import encode_cursor
    assert error_of('sort=shortest&cursor=' + encode_cursor('shortest', 1, -1, 'g1')).status == 422
    assert error_of('sort=longest&cursor=' + encode_cursor('shortest', 1, 3, 'g1')).status == 422


@pytest.mark.parametrize(
    'query',
    [
        'colour=white', 'side=red', 'sort=oldest', 'limit=0', 'limit=51', 'limit=x',
        'ratingMin=-1', 'ratingMin=4001', 'ratingMin=2000&ratingMax=1000', 'ratingOf=max',
        'dateFrom=2025-1-2', 'dateFrom=2025-02-30', 'dateFrom=2025-01-05&dateTo=2025-01-04',
        'timeClass=ultrabullet', 'timeClass=,', 'timeControl=3+2min', 'result=white',
        'analysed=yes', 'player=a&player=b', 'player=' + 'x' * 101,
        'exact=true', 'exact=true&opening=x', 'player=a&exact=yes',
    ],
)
def test_rejects_invalid_values(query):
    err = error_of(query)
    assert (err.status, err.code) == (422, 'validation')


def test_count_request_rejects_paging_keys():
    with pytest.raises(ApiError):
        search.parse_count_request(QueryParams('cursor=abc'))


def test_cursor_round_trip_newest():
    moment = datetime(2025, 1, 5, 10, 0, 1, 250000, tzinfo=timezone.utc)
    token = search.encode_cursor('newest', 1, moment, 'abc123')
    assert parse(f'cursor={token}').cursor == {'phase': 1, 'key': moment, 'id': 'abc123'}


def test_cursor_round_trip_rating_and_phase_two():
    token = search.encode_cursor('rating', 1, 2500, 'g1')
    assert parse(f'sort=rating&cursor={token}').cursor == {'phase': 1, 'key': 2500, 'id': 'g1', 'collect': False}
    token = search.encode_cursor('rating', 2, None, 'g2')
    assert parse(f'sort=rating&cursor={token}').cursor == {'phase': 2, 'key': None, 'id': 'g2'}


@pytest.mark.parametrize(
    'token',
    [
        'not base64 !!',
        search.encode_cursor('rating', 1, 2500, 'g1'),  # other sort
        search.encode_cursor('newest', 1, '2025-01-05T10:00:00', 'g1'),  # naive time
        search.encode_cursor('newest', 1, 'yesterday', 'g1'),
        search.encode_cursor('newest', 3, None, 'g1'),
        search.encode_cursor('newest', 1, datetime(2025, 1, 1, tzinfo=timezone.utc), ''),
        'x' * 600,
    ],
)
def test_cursor_rejects_tampering(token):
    err = error_of(f'cursor={token}')
    assert (err.status, err.code) == (422, 'validation')


def test_rating_cursor_rejects_non_integer_key():
    token = search.encode_cursor('rating', 1, True, 'g1')
    assert error_of(f'sort=rating&cursor={token}').status == 422


def _last_move(san_moves: list[str]) -> dict:
    board = chess.Board()
    for san in san_moves[:-1]:
        board.push_san(san)
    before = ' '.join(board.fen(en_passant='legal').split()[:4])
    return {'position_before': before, 'uci': board.parse_san(san_moves[-1]).uci()}


def test_final_position_and_mate():
    fen, mate = final_position(chess.STARTING_FEN, _last_move(['f3', 'e5', 'g4', 'Qh4#']))
    assert fen == 'rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR'
    assert mate is True
    fen, mate = final_position(chess.STARTING_FEN, _last_move(['e4', 'e5', 'Nf3']))
    assert mate is False
    fen, mate = final_position(chess.STARTING_FEN, None)
    assert fen == chess.Board().board_fen() and mate is False


@pytest.mark.parametrize(
    'result, termination, mate, expected',
    [
        ('1/2-1/2', 'Normal', False, 'draw'),
        ('1/2-1/2', 'Time forfeit', False, 'draw'),
        ('0-1', 'Normal', True, 'checkmate'),
        ('1-0', 'Time forfeit', False, 'time'),
        ('1-0', 'Normal', False, 'resignation'),
        ('1-0', 'Normal', None, 'other'),
        ('1-0', 'Abandoned', False, 'other'),
        ('*', 'Unterminated', False, 'other'),
    ],
)
def test_ended_by(result, termination, mate, expected):
    assert ended_by(result, termination, mate) == expected


MOVE_ERRORS = [
    'turn=3', 'turn=3&turnColor=white', 'turnMove=Nf6&turnColor=black', 'turn=0&turnColor=white&turnMove=e4',
    'turn=513&turnColor=white&turnMove=e4', 'turn=x&turnColor=white&turnMove=e4',
    'turn=3&turnColor=red&turnMove=e4', 'turn=3&turnColor=white&turnMove=Zz9', 'line=e4%20e4',
    'line=Nf6', 'line=' + '%20'.join(['Nf3', 'Nf6', 'Ng1', 'Ng8'] * 51), 'line=e4&line=d4',
]


@pytest.mark.parametrize('query', MOVE_ERRORS)
def test_move_filter_validation(query):
    from starlette.datastructures import QueryParams
    from app import search
    from app.errors import ApiError
    with pytest.raises(ApiError) as caught:
        search.parse_filters(QueryParams(query))
    assert caught.value.status == 422


def test_move_tokens_combine_and_dedupe():
    from starlette.datastructures import QueryParams
    from app import search
    from app.moves import move_token
    f = search.parse_filters(QueryParams('line=e4%20e5&turn=1&turnColor=white&turnMove=e4'))
    assert f.move_tokens == [move_token(1, 'e4'), move_token(2, 'e5')]
    f = search.parse_filters(QueryParams('turn=3&turnColor=black&turnMove=Nf6%2B'))
    assert f.move_tokens == [move_token(6, 'Nf6')]
    assert search.parse_filters(QueryParams('')).move_tokens is None
    # Two different moves on one ply cannot match: no query is run
    f = search.parse_filters(QueryParams('line=e4%20e5&turn=1&turnColor=white&turnMove=d4'))
    assert search.build_where(None, f) is None


@pytest.mark.parametrize('query', ['movesMin=-1', 'movesMin=1.5', 'movesMax=abc', 'movesMax=10001',
                                   'movesMin=5&movesMax=4', 'movesMin=1&movesMin=2'])
def test_length_filter_validation(query):
    assert error_of(query).status == 422


def test_length_filter_parses_full_moves():
    f = parse('movesMin=0&movesMax=10000').filters
    assert (f.moves_min, f.moves_max) == (0, 10000)


@pytest.mark.parametrize('query', ['ratingMin=%C2%B2', 'turn=%C2%B2&turnColor=white&turnMove=e4', 'limit=%D9%A3',
                                   'player=a%00b', 'movesMin=1%00'])
def test_non_ascii_digits_and_nul_are_rejected(query):
    assert error_of(query).status == 422


def test_cursor_with_nul_id_is_rejected():
    from app.search import encode_cursor
    assert error_of('sort=shortest&cursor=' + encode_cursor('shortest', 1, 5, 'a\x00b')).status == 422


@pytest.mark.parametrize('query', ['endedBy=mate', 'endedBy=draw,resigned', 'endedBy=draw&endedBy=time'])
def test_ended_by_validation(query):
    assert error_of(query).status == 422


def test_ended_by_parses_list():
    assert parse('endedBy=time,%20draw,time').filters.ended_by == ['draw', 'time']


def test_collect_flag_in_cursor():
    from app.search import encode_cursor
    assert parse('sort=rating&cursor=' + encode_cursor('rating', 1, 2000, 'g1', True)).cursor['collect'] is True
    assert parse('sort=shortest&cursor=' + encode_cursor('shortest', 1, 4, 'g1')).cursor['collect'] is False
    # Only on phase 1 of the sorts that can collect
    assert error_of('sort=rating&cursor=' + encode_cursor('rating', 2, None, 'g1', True)).status == 422
    assert error_of('sort=newest&cursor=' + encode_cursor('newest', 1, '2025-01-01T00:00:00+00:00', 'g1', True)).status == 422


def test_collect_flag_must_be_integer_one():
    import base64
    import json
    for value in (True, 1.0, 2):
        raw = json.dumps({'s': 'rating', 'p': 1, 'k': 5, 'i': 'g1', 'c': value}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        assert error_of(f'sort=rating&cursor={token}').status == 422


@pytest.mark.parametrize('query', ['text=a', 'text=%20b%20', 'text=' + 'x' * 101, 'text=ab&text=cd'])
def test_text_validation(query):
    assert error_of(query).status == 422


def test_text_parses():
    assert parse('text=%20Magnus%20').filters.text == 'Magnus'
