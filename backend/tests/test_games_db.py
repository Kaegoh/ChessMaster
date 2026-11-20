import hashlib
import os
from datetime import datetime, timezone

import chess
import psycopg
import pytest
from pymongo import MongoClient

from app import search
from app.chess_rules import speed_sql
from app.moves import game_positions, game_tokens, position_key

MONGO_URI = os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017')
MONGO_DB = os.environ.get('CHESSMASTER_TEST_MONGO_DB', 'chessmaster_backend_test')
PASSWORD = 'correct horse battery'


def at(day: int, hour: int = 12) -> datetime:
    return datetime(2025, 1, day, hour, tzinfo=timezone.utc)


# Ruy Lopez closed, 24 plies: reaches past the first 20 plies (moves 11 and 12)
RUY_24 = 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Na5 Bc2 c5 d4 Qc7 Nbd2 cxd4'.split()

# (id, white, white rating, black, black rating, result, termination, opening, control,
#  played, analysed, state, moves)
GAMES = [
    ('tstG01', 'tst_alice', 2000, 'tst_bob', 1800, '0-1', 'Normal', 'B20', '180+0', at(5), True, 'ready',
     ['f3', 'e5', 'g4', 'Qh4#']),
    ('tstG02', 'tst_bob', 2100, 'tst_carol', 2300, '1-0', 'Normal', 'B22', '60+0', at(6), False, 'ready',
     ['e4', 'e5', 'Nf3']),
    ('tstG03', 'tst_carol', 2500, 'tst_alice', 2400, '0-1', 'Time forfeit', 'C50', '600+5', at(7, 9), False,
     'ready', ['d4', 'd5']),
    ('tstG04', 'tst_alice', 1500, 'tst_carol', None, '1/2-1/2', 'Normal', 'C55', '1800+0', at(7, 20), False,
     'ready', RUY_24),
    ('tstG05', 'tst_dave', None, 'tst_bob', None, '*', 'Unterminated', None, None, None, False, 'ready', []),
    ('tstG06', 'tst_bob', 2300, 'tst_dave', 2300, '1-0', 'Normal', 'C50', '180+0', at(8), False, 'ready',
     ['e4', 'c5']),
    ('tstG07', 'tst_alice', 2900, 'tst_bob', 2900, '1-0', 'Normal', 'C50', '180+0', at(9), False, 'pending',
     ['e4']),
]
UPLOAD_ID = 'tstG08'
READY = ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06', UPLOAD_ID]
OPENINGS = {'B20': 'Tst Sicilian Defense', 'B22': 'Tst Sicilian Alapin', 'C50': 'Tst Italian Game',
            'C55': 'Tst Two Knights'}
CONTROLS = {'180+0': (180, 0), '60+0': (60, 0), '600+5': (600, 5), '1800+0': (1800, 0)}


def moves_doc(game_id: str, sans: list[str]) -> dict:
    board = chess.Board()
    moves = []
    for ply, san in enumerate(sans, start=1):
        move = board.parse_san(san)
        moves.append({
            'ply': ply,
            'move_number': board.fullmove_number,
            'color': 'white' if board.turn else 'black',
            'san': san.rstrip('+#'),  # stored SAN never carries check marks
            'uci': move.uci(),
            'position_before': ' '.join(board.fen(en_passant='legal').split()[:4]),
        })
        board.push(move)
    return {
        '_id': game_id,
        'schema_version': 1,
        'content_hash': hashlib.sha256(game_id.encode()).hexdigest(),
        'initial_fen': chess.STARTING_FEN,
        'original_pgn': ' '.join(sans) or '*',
        'moves': moves,
    }


def key_after(sans: list[str]) -> str:
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return position_key(board)


def insert_tokens(conn, doc: dict) -> None:
    # Search rows as the importers write them: move tokens and position hashes
    ucis = [m['uci'] for m in doc['moves']]
    conn.execute('INSERT INTO game_move_tokens (game_id, ply_count, tokens) VALUES (%s, %s, %s)',
                 (doc['_id'], len(ucis), game_tokens(doc['initial_fen'], ucis)))
    sans = [m['san'] for m in doc['moves']]
    conn.execute('INSERT INTO game_positions (game_id, hashes) VALUES (%s, %s)',
                 (doc['_id'], game_positions([m['position_before'] for m in doc['moves']], key_after(sans))))
    board = chess.Board(doc['initial_fen'])
    for m in doc['moves']:
        board.push_uci(m['uci'])
    conn.execute('INSERT INTO game_endings (game_id, ends_in_mate) VALUES (%s, %s)', (doc['_id'], board.is_checkmate()))
    conn.execute("INSERT INTO game_rating_sums (game_id, rating_sum) SELECT w.game_id, w.rating + b.rating"
                 " FROM game_player w JOIN game_player b ON b.game_id = w.game_id AND b.color = 'black'"
                 " WHERE w.color = 'white' AND w.game_id = %s", (doc['_id'],))


def _cleanup(conn, mongo, created_controls):
    conn.execute("DELETE FROM games WHERE game_id LIKE 'tst%'")
    conn.execute("DELETE FROM players WHERE username LIKE 'tst\\_%' OR username LIKE 'Tst %'")
    conn.execute("DELETE FROM opening WHERE name LIKE 'Tst %'")
    if created_controls:
        conn.execute('DELETE FROM time_control WHERE time_control_id = ANY(%s)', (created_controls,))
    conn.execute("DELETE FROM users WHERE username LIKE 'tst\\_up\\_%'")
    mongo.game_moves.delete_many({'_id': {'$regex': '^tst'}})
    mongo.game_analysis.delete_many({'_id': {'$regex': '^tst'}})
    # Leaves no test players in the player totals view
    conn.execute('REFRESH MATERIALIZED VIEW v_player_totals')


@pytest.fixture(scope='module')
def games_data(test_dsn):
    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    mongo = mongo_client[MONGO_DB]
    created_controls = []
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        _cleanup(conn, mongo, [])
        if conn.execute("SELECT count(*) FROM games WHERE game_id NOT LIKE 'tst%'").fetchone()[0]:
            pytest.skip('Test database holds other games; search results would not be isolated')
        with conn.transaction():
            players = {}
            for name in sorted({g[1] for g in GAMES} | {g[3] for g in GAMES}):
                players[name] = conn.execute(
                    "INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s)"
                    ' RETURNING player_id', (name, name)).fetchone()[0]
            players['Tst Uploaded White'] = conn.execute(
                "INSERT INTO players (source, username) VALUES ('upload', 'Tst Uploaded White') RETURNING player_id"
            ).fetchone()[0]
            openings = {eco: conn.execute('INSERT INTO opening (eco, name) VALUES (%s, %s) RETURNING opening_id',
                                          (eco, name)).fetchone()[0] for eco, name in OPENINGS.items()}
            controls = {}
            for notation, (base, inc) in CONTROLS.items():
                row = conn.execute(
                    'INSERT INTO time_control (notation, base_seconds, increment_seconds) VALUES (%s, %s, %s)'
                    ' ON CONFLICT (notation) DO NOTHING RETURNING time_control_id', (notation, base, inc)).fetchone()
                if row:
                    created_controls.append(row[0])
                controls[notation] = conn.execute(
                    'SELECT time_control_id FROM time_control WHERE notation = %s', (notation,)).fetchone()[0]
            for (gid, white, wr, black, br, result, term, eco, tc, played, analysed, state, sans) in GAMES:
                conn.execute(
                    'INSERT INTO games (game_id, source, result, termination, played_at, opening_id,'
                    ' time_control_id, import_state, content_hash, analysis_available)'
                    " VALUES (%s, 'lichess', %s, %s, %s, %s, %s, %s, %s, %s)",
                    (gid, result, term, played, openings.get(eco), controls.get(tc), state,
                     hashlib.sha256(gid.encode()).hexdigest(), analysed))
                for color, name, rating in (('white', white, wr), ('black', black, br)):
                    conn.execute('INSERT INTO game_player (game_id, color, player_id, rating) VALUES (%s, %s, %s, %s)',
                                 (gid, color, players[name], rating))
            for gid, *_, sans in GAMES:
                insert_tokens(conn, moves_doc(gid, sans))
        mongo.game_moves.insert_many([moves_doc(g[0], g[12]) for g in GAMES] + [moves_doc(UPLOAD_ID, ['e4'])])
        # tstG01 is the analysed game: ply 2 has no evaluation and the last one is a mate score for Black
        mongo.game_analysis.insert_one({
            '_id': 'tstG01', 'schema_version': 1, 'content_hash': hashlib.sha256(b'tstG01').hexdigest(),
            'source': 'pgn', 'score_perspective': 'white',
            'evaluations': [{'ply': 3, 'mate': -1}, {'ply': 1, 'cp': -25}]})
        yield {'conn': conn, 'players': players, 'controls': controls}
        _cleanup(conn, mongo, created_controls)
    mongo_client.close()


@pytest.fixture
def uploader(client, games_data, make_username):
    # A signed in user who owns one uploaded game
    name = 'tst_up_' + make_username()[4:12]
    assert client.post('/api/auth/register', json={'username': name, 'password': PASSWORD}).status_code == 201
    conn = games_data['conn']
    user_id = conn.execute('SELECT user_id FROM users WHERE username = %s', (name,)).fetchone()[0]
    with conn.transaction():
        conn.execute(
            'INSERT INTO games (game_id, source, result, termination, played_at, uploaded_by, import_state,'
            " content_hash, analysis_available) VALUES (%s, 'upload', '1-0', NULL, %s, %s, 'ready', %s, false)",
            (UPLOAD_ID, at(4), user_id, hashlib.sha256(UPLOAD_ID.encode()).hexdigest()))
        conn.execute("INSERT INTO game_player (game_id, color, player_id) VALUES (%s, 'white', %s)",
                     (UPLOAD_ID, games_data['players']['Tst Uploaded White']))
        conn.execute("INSERT INTO game_player (game_id, color, player_id, rating) VALUES (%s, 'black', %s, 1700)",
                     (UPLOAD_ID, games_data['players']['tst_dave']))
        insert_tokens(conn, moves_doc(UPLOAD_ID, ['e4']))
    yield name
    client.post('/api/auth/logout')
    conn.execute('DELETE FROM games WHERE game_id = %s', (UPLOAD_ID,))
    conn.execute('DELETE FROM users WHERE user_id = %s', (user_id,))


def walk(client, query: str, limit: int) -> list[str]:
    # Follow every cursor and return ids in order
    ids, cursor, first = [], None, True
    while True:
        url = f'/api/games?limit={limit}' + (f'&{query}' if query else '') + (f'&cursor={cursor}' if cursor else '')
        body = client.get(url).json()
        assert (body['total'] is not None) == first
        first = False
        ids += [item['id'] for item in body['items']]
        cursor = body['nextCursor']
        if cursor is None:
            return ids


def ids_for(client, query: str) -> list[str]:
    body = client.get(f'/api/games?limit=50&{query}').json()
    assert body['total'] == len(body['items']), body
    count = client.get(f'/api/games/count?{query}').json()
    assert count == {'total': body['total'], 'capped': False}
    return sorted(item['id'] for item in body['items'])


def test_speed_rule(db_conn):
    rows = db_conn.execute(
        f'SELECT tc.n, {speed_sql("tc")} FROM (VALUES (1, 15, 0), (2, 60, 0), (3, 120, 1), (4, 180, 0),'
        ' (5, 300, 3), (6, 480, 0), (7, 600, 22), (8, 1500, 0), (9, NULL, NULL))'
        ' tc(n, base_seconds, increment_seconds) ORDER BY tc.n').fetchall()
    assert [row[1] for row in rows] == ['bullet', 'bullet', 'bullet', 'blitz', 'blitz', 'rapid', 'rapid',
                                        'classical', None]


@pytest.mark.parametrize('limit', [1, 2, 3, 50])
def test_newest_order_across_pages(client, uploader, limit):
    expected = ['tstG06', 'tstG04', 'tstG03', 'tstG02', 'tstG01', UPLOAD_ID, 'tstG05']
    assert walk(client, '', limit) == expected


@pytest.mark.parametrize('limit', [1, 2, 3, 50])
def test_rating_order_across_pages(client, uploader, limit):
    # Higher rating per game, ties by id descending, unrated last
    expected = ['tstG03', 'tstG06', 'tstG02', 'tstG01', UPLOAD_ID, 'tstG04', 'tstG05']
    assert walk(client, 'sort=rating', limit) == expected


def test_first_page_total_excludes_pending(client, uploader):
    body = client.get('/api/games?limit=2').json()
    assert body['total'] == len(READY)
    assert client.get('/api/games/count').json() == {'total': len(READY), 'capped': False}


@pytest.mark.parametrize(
    'query, expected',
    [
        ('player=tst_alice', ['tstG01', 'tstG03', 'tstG04']),
        ('player=TST_ALICE', ['tstG01', 'tstG03', 'tstG04']),
        ('player=tst_alice&side=white', ['tstG01', 'tstG04']),
        ('player=tst_alice&side=black', ['tstG03']),
        ('player=tst_alice&opponent=tst_carol', ['tstG03', 'tstG04']),
        ('player=tst_alice&opponent=tst_carol&side=black', ['tstG03']),
        ('opponent=tst_dave', ['tstG05', 'tstG06']),
        ('player=Tst%20Uploaded%20White', []),
        ('player=tst_nobody', []),
        ('player=tst_a', ['tstG01', 'tstG03', 'tstG04']),  # username prefix
        ('player=TST_C', ['tstG02', 'tstG03', 'tstG04']),
        ('player=tst', ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06']),
        ('player=tst_a&opponent=tst_c&side=white', ['tstG04']),
        ('opponent=tst_d&side=white', ['tstG05', 'tstG06']),  # opponent alone means that player on either side
        ('player=tst%25', []),  # % is literal
        ('player=lice', []),  # inside a name, not a prefix
        ('player=tst_a&exact=true', []),  # exact: the whole username
        ('player=TST_ALICE&exact=true', ['tstG01', 'tstG03', 'tstG04']),
        ('player=tst_alice&opponent=tst_c&exact=true', []),
        ('player=tst_alice&opponent=tst_carol&exact=true', ['tstG03', 'tstG04']),
        ('opponent=tst_dave&exact=true', ['tstG05', 'tstG06']),
        ('player=tst_a&exact=false', ['tstG01', 'tstG03', 'tstG04']),
        ('player=tst_%25&exact=true', []),
        ('opening=sicilian', ['tstG01', 'tstG02']),
        ('opening=100%25', []),
        ('ecoFrom=C5', ['tstG03', 'tstG04', 'tstG06']),
        ('ecoFrom=B21&ecoTo=C50', ['tstG02', 'tstG03', 'tstG06']),
        ('opening=italian&ecoFrom=C5', ['tstG03', 'tstG06']),
        ('timeClass=blitz', ['tstG01', 'tstG06']),
        ('timeClass=bullet,classical', ['tstG02', 'tstG04']),
        ('timeControl=600%2B5', ['tstG03']),
        ('timeControl=600%2B5&timeClass=blitz', []),
        ('result=1/2-1/2', ['tstG04']),
        ('result=1-0,0-1', ['tstG01', 'tstG02', 'tstG03', 'tstG06']),
        ('analysed=true', ['tstG01']),
        ('ratingMin=2300&ratingOf=black', ['tstG02', 'tstG03', 'tstG06']),
        ('ratingMin=2300', ['tstG03', 'tstG06']),
        ('ratingMax=1900', ['tstG01']),
        ('ratingMin=1900&ratingMax=2200&ratingOf=white', ['tstG01', 'tstG02']),
        ('dateFrom=2025-01-07&dateTo=2025-01-07', ['tstG03', 'tstG04']),
        ('dateFrom=2025-01-08', ['tstG06']),
        ('dateTo=2025-01-05', ['tstG01']),
        ('player=tst_bob&timeClass=blitz&result=1-0', ['tstG06']),
    ],
)
def test_filters(client, games_data, query, expected):
    assert ids_for(client, query) == expected


def test_upload_filters_and_ownership(client, uploader):
    assert ids_for(client, 'uploaded=true') == [UPLOAD_ID]
    assert UPLOAD_ID not in ids_for(client, 'uploaded=false')
    assert ids_for(client, 'player=Tst%20Uploaded%20White') == [UPLOAD_ID]
    assert ids_for(client, 'player=tst%20uploaded%20white&exact=true') == [UPLOAD_ID]
    assert ids_for(client, 'player=Tst%20Uploaded&exact=true') == []
    card = client.get(f'/api/games/{UPLOAD_ID}').json()
    assert (card['uploadedBy'], card['isMine'], card['whiteRating']) == (uploader, True, None)
    client.post('/api/auth/logout')
    assert client.get(f'/api/games/{UPLOAD_ID}').json()['isMine'] is False


def test_card_fields(client, games_data):
    items = {item['id']: item for item in client.get('/api/games?limit=50').json()['items']}
    mate = items['tstG01']
    assert mate['white'] == 'tst_alice' and mate['blackRating'] == 1800
    assert (mate['eco'], mate['opening']) == ('B20', 'Tst Sicilian Defense')
    assert (mate['timeControl'], mate['timeClass']) == ('180+0', 'blitz')
    assert (mate['endedBy'], mate['moveCount'], mate['lastMove']) == ('checkmate', 2, 'd8h4')
    assert mate['finalFen'] == 'rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR'
    assert (mate['playedAt'], mate['hasAnalysis'], mate['uploadedBy']) == ('2025-01-05T12:00:00Z', True, None)
    assert items['tstG02']['endedBy'] == 'resignation'
    assert items['tstG03']['endedBy'] == 'time'
    assert items['tstG04']['endedBy'] == 'draw'
    empty = items['tstG05']
    assert (empty['moveCount'], empty['lastMove'], empty['endedBy']) == (0, None, 'other')
    assert (empty['finalFen'], empty['playedAt'], empty['timeClass']) == (chess.Board().board_fen(), None, None)


def test_detail(client, games_data):
    body = client.get('/api/games/tstG01').json()
    assert body['moves'] == ['f3', 'e5', 'g4', 'Qh4']
    assert body['initialFen'] is None and body['endedBy'] == 'checkmate'


def test_detail_evaluations(client, games_data):
    # One entry per ply from White's side, null where the engine gave none; null for a game without analysis
    body = client.get('/api/games/tstG01').json()
    assert body['evaluations'] == [{'cp': -25}, None, {'mate': -1}, None]
    assert client.get('/api/games/tstG02').json()['evaluations'] is None


def test_analysed_game_without_analysis_document(client, games_data):
    # The flag says analysed but the document is gone: the game still opens, without scores
    mongo = MongoClient(MONGO_URI)[MONGO_DB]
    saved = mongo.game_analysis.find_one_and_delete({'_id': 'tstG01'})
    try:
        body = client.get('/api/games/tstG01').json()
        assert body['moves'] == ['f3', 'e5', 'g4', 'Qh4'] and body['evaluations'] is None
    finally:
        mongo.game_analysis.insert_one(saved)


@pytest.mark.parametrize('game_id', ['tstG07', 'tstNONE', 'x' * 65])
def test_detail_hides_missing_and_pending(client, games_data, game_id):
    response = client.get(f'/api/games/{game_id}')
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'not_found'


def test_ready_game_without_moves_is_reported(client, games_data):
    mongo = MongoClient(MONGO_URI)[MONGO_DB]
    doc = mongo.game_moves.find_one_and_delete({'_id': 'tstG02'})
    try:
        response = client.get('/api/games/tstG02')
        assert response.status_code == 500 and response.json()['error']['code'] == 'data_inconsistent'
        item = next(i for i in client.get('/api/games?limit=50').json()['items'] if i['id'] == 'tstG02')
        assert (item['moveCount'], item['finalFen'], item['endedBy']) == (None, None, 'other')
    finally:
        mongo.game_moves.insert_one(doc)


def test_pgn_export(client, games_data):
    response = client.get('/api/games/tstG01/pgn')
    assert response.status_code == 200
    assert response.text == 'f3 e5 g4 Qh4#'
    assert response.headers['content-type'] == 'application/x-chess-pgn; charset=utf-8'
    assert response.headers['content-disposition'] == 'attachment; filename="tstG01.pgn"'
    assert 'mongo;dur=' in response.headers['server-timing']


def test_pgn_export_keeps_non_ascii_text(client, games_data):
    mongo = MongoClient(MONGO_URI)[MONGO_DB]
    text = '[White "Žofia Ångström"]\n[Black "李"]\n\n1. e4 *\n'
    mongo.game_moves.update_one({'_id': 'tstG02'}, {'$set': {'original_pgn': text}})
    try:
        response = client.get('/api/games/tstG02/pgn')
        assert response.content == text.encode('utf-8')
    finally:
        mongo.game_moves.update_one({'_id': 'tstG02'}, {'$set': {'original_pgn': 'e4 e5 Nf3'}})


def test_pgn_export_is_the_upload_as_submitted(client, uploader):
    # Editing an upload changes its SQL record only; the export needs no sign-in
    assert client.patch(f'/api/games/{UPLOAD_ID}', json={'playedAt': '2025-01-03T12:00:00Z'}).status_code == 200
    assert client.get(f'/api/games/{UPLOAD_ID}').json()['playedAt'] == '2025-01-03T12:00:00Z'
    client.post('/api/auth/logout')
    response = client.get(f'/api/games/{UPLOAD_ID}/pgn')
    assert response.status_code == 200 and response.text == 'e4'


@pytest.mark.parametrize('game_id', ['tstG07', 'tstNONE', 'x' * 65, 'a%00b'])
def test_pgn_export_hides_missing_pending_and_malformed(client, games_data, game_id):
    response = client.get(f'/api/games/{game_id}/pgn')
    assert response.status_code == 404
    assert response.json() == {'error': {'code': 'not_found', 'message': 'Game not found'}}


@pytest.mark.parametrize('change', [{'$unset': {'original_pgn': ''}}, {'$set': {'original_pgn': ''}}, None])
def test_pgn_export_without_stored_pgn_is_not_found(client, games_data, change):
    # The collection's validator requires the field, so the bad documents are written past it
    mongo = MongoClient(MONGO_URI)[MONGO_DB]
    doc = mongo.game_moves.find_one({'_id': 'tstG03'})
    if change is None:
        mongo.game_moves.delete_one({'_id': 'tstG03'})
    else:
        mongo.game_moves.update_one({'_id': 'tstG03'}, change, bypass_document_validation=True)
    try:
        response = client.get('/api/games/tstG03/pgn')
        assert response.status_code == 404
        assert response.json() == {'error': {'code': 'not_found', 'message': 'PGN not found for this game'}}
    finally:
        mongo.game_moves.replace_one({'_id': 'tstG03'}, doc, upsert=True)


def test_cursor_from_other_sort_is_rejected(client, games_data):
    cursor = client.get('/api/games?limit=1').json()['nextCursor']
    response = client.get(f'/api/games?sort=rating&cursor={cursor}')
    assert response.status_code == 422


RATING_QUERIES = [
    ('sort=rating', ['tstG03', 'tstG06', 'tstG02', 'tstG01', 'tstG04', 'tstG05']),
    ('sort=rating&ratingMax=2300', ['tstG06', 'tstG02', 'tstG01']),
    ('sort=rating&ratingMin=1900&ratingMax=2200', ['tstG02', 'tstG01']),
    ('sort=rating&ratingMax=1950', ['tstG01']),
    ('sort=rating&ratingMin=1900&ratingMax=2200&ratingOf=white', ['tstG02', 'tstG01']),
    ('sort=rating&ratingMax=2300&ratingOf=black', ['tstG06', 'tstG02', 'tstG01']),
    ('sort=rating&ratingMax=2500&timeClass=blitz', ['tstG06', 'tstG01']),
]


@pytest.mark.parametrize('method', ['auto', 'walk', 'collect'])
@pytest.mark.parametrize('limit', [1, 2, 50])
@pytest.mark.parametrize('query, expected', RATING_QUERIES)
def test_rating_methods_give_same_order(client, games_data, monkeypatch, method, limit, query, expected):
    # auto uses the real choice, including the exact ceiling on average walks
    from app import search
    if method != 'auto':
        monkeypatch.setattr(search, 'rating_method', lambda conn, f: (method, None))
    assert walk(client, query, limit) == expected


def test_slow_walk_falls_back_to_collect(client, games_data, monkeypatch):
    from app import search
    original = search._phase_rows

    def slow_walk(conn, w, sort, phase, cursor, limit, method='walk', ceiling=None):
        if sort == 'rating' and phase == 1 and method == 'walk':
            conn.execute('SELECT pg_sleep(1)')
        return original(conn, w, sort, phase, cursor, limit, method, ceiling)

    monkeypatch.setattr(search, '_phase_rows', slow_walk)
    monkeypatch.setattr(search, 'WALK_BUDGET', '20ms')
    monkeypatch.setattr(search, 'SMALL_TOTAL_MAX', -1)  # the first page must try the walk
    body = client.get('/api/games?sort=rating&limit=50').json()
    # Same order as the walk, and the exact total still runs after the cancelled savepoint
    assert [i['id'] for i in body['items']] == RATING_QUERIES[0][1]
    assert body['total'] == 6


def test_rating_method_choice(games_data, monkeypatch):
    from psycopg.rows import dict_row
    from starlette.datastructures import QueryParams
    from app import search
    conn = games_data['conn']
    conn.row_factory = dict_row
    try:
        def method(query):
            return search.rating_method(conn, search.parse_filters(QueryParams(query)))
        # Lowest fixture rating 1500; ratings above 2500 are the two 2900s of the pending game
        monkeypatch.setattr(search, 'WALK_SKIP_LIMIT', 2)
        assert method('') == ('walk', None)
        assert method('ratingMin=1000') == ('walk', None)
        assert method('ratingMax=1000&ratingOf=white') == ('walk', None)
        assert method('ratingMax=2000') == ('collect', None)
        assert method('ratingMax=2200') == ('walk', 2900)
    finally:
        conn.row_factory = psycopg.rows.tuple_row


TURN_D4 = 'turn=11&turnColor=white&turnMove=d4'
MOVE_QUERIES = [
    ('line=e4', ['tstG02', 'tstG04', 'tstG06']),
    ('line=e4%20e5', ['tstG02', 'tstG04']),
    ('line=1.%20e4%20e5%202.%20Nf3', ['tstG02', 'tstG04']),
    ('line=f3%20e5%20g4%20Qh4%23', ['tstG01']),
    ('line=e4%20c5', ['tstG06']),
    ('line=d4', ['tstG03']),
    ('line=' + '%20'.join(RUY_24), ['tstG04']),
    ('line=' + '%20'.join(RUY_24 + ['cxd4']), []),
    ('line=e4%20e5%20Nf3%20Nc6%20Bc4', []),
    ('turn=1&turnColor=white&turnMove=e4', ['tstG02', 'tstG04', 'tstG06']),
    ('turn=2&turnColor=black&turnMove=Nc6', ['tstG04']),
    ('turn=1&turnColor=black&turnMove=e5', ['tstG01', 'tstG02', 'tstG04']),
    (TURN_D4, ['tstG04']),
    ('turn=12&turnColor=black&turnMove=cxd4', ['tstG04']),
    ('turn=2&turnColor=white&turnMove=Bc4', []),
    ('turn=200&turnColor=white&turnMove=Kf2', []),
    ('line=e4%20e5&' + TURN_D4, ['tstG04']),
    ('line=e4%20e5&turn=2&turnColor=white&turnMove=Nf3', ['tstG02', 'tstG04']),
    ('line=e4%20e5%20Nf3&turn=2&turnColor=white&turnMove=Nc3', []),
    ('line=e4&timeClass=blitz', ['tstG06']),
    ('line=e4&player=tst_alice', ['tstG04']),
    ('line=e4&result=1-0', ['tstG02', 'tstG06']),
]


@pytest.mark.parametrize('query,expected', MOVE_QUERIES)
@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
def test_move_filters(client, games_data, monkeypatch, query, expected, gin_max):
    # gin_max 0 forces the planner branch of the page rule; both must give the same games
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    assert ids_for(client, query) == expected
    assert client.get(f'/api/games/count?{query}').json()['total'] == len(expected)


@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
@pytest.mark.parametrize('limit', [1, 2])
def test_move_filter_order_across_pages(client, games_data, monkeypatch, gin_max, limit):
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    assert walk(client, 'line=e4', limit) == ['tstG06', 'tstG04', 'tstG02']
    assert walk(client, 'line=e4&sort=rating', limit) == ['tstG06', 'tstG02', 'tstG04']


def test_move_filter_excludes_pending_and_tokenless_games(client, games_data):
    conn = games_data['conn']
    assert 'tstG07' not in ids_for(client, 'line=e4')
    # NULL tokens (non-standard start) never match a move filter
    conn.execute("UPDATE game_move_tokens SET tokens = NULL WHERE game_id = 'tstG02'")
    try:
        assert ids_for(client, 'line=e4') == ['tstG04', 'tstG06']
    finally:
        conn.execute("DELETE FROM game_move_tokens WHERE game_id = 'tstG02'")
        conn.execute("DELETE FROM game_positions WHERE game_id = 'tstG02'")
        conn.execute("DELETE FROM game_endings WHERE game_id = 'tstG02'")
        conn.execute("DELETE FROM game_rating_sums WHERE game_id = 'tstG02'")
        insert_tokens(conn, moves_doc('tstG02', GAMES[1][12]))


def test_move_filter_includes_uploads(client, uploader):
    assert UPLOAD_ID in ids_for(client, 'line=e4')


def fen_query(key: str) -> str:
    from urllib.parse import quote
    return 'fen=' + quote(key)


POSITION_QUERIES = [
    (key_after([]), ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06']),
    (key_after(['e4']), ['tstG02', 'tstG04', 'tstG06']),
    (key_after(['Nf3', 'e5', 'e4']), ['tstG02', 'tstG04']),  # transposition of 1. e4 e5 2. Nf3
    (key_after(['f3', 'e5', 'g4', 'Qh4']), ['tstG01']),  # final position only
    (key_after(RUY_24[:20]), ['tstG04']),  # last stored ply
    (key_after(RUY_24[:21]), ['tstG04']),  # only in MongoDB (after ply 20)
    (key_after(RUY_24[:22]), ['tstG04']),
    (key_after(RUY_24), ['tstG04']),  # final position, stored
    (key_after(['h4', 'a5']), []),
]


@pytest.mark.parametrize('key,expected', POSITION_QUERIES)
@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
def test_position_filter(client, games_data, monkeypatch, key, expected, gin_max):
    # gin_max 0 forces the planner branch and, for late positions, the OR form
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    assert ids_for(client, fen_query(key)) == expected
    assert client.get(f'/api/games/count?{fen_query(key)}').json()['total'] == len(expected)


def test_position_filter_combinations(client, games_data):
    e4 = key_after(['e4'])
    assert ids_for(client, fen_query(e4) + '&timeClass=blitz') == ['tstG06']
    assert ids_for(client, fen_query(e4) + '&line=e4%20e5') == ['tstG02', 'tstG04']
    assert ids_for(client, fen_query(key_after(RUY_24[:21])) + '&timeClass=blitz') == []
    assert walk(client, fen_query(e4) + '&sort=rating', 1) == ['tstG06', 'tstG02', 'tstG04']
    # A full FEN with move counters is accepted
    full = chess.Board()
    full.push_san('e4')
    assert ids_for(client, 'fen=' + full.fen().replace(' ', '%20')) == ['tstG02', 'tstG04', 'tstG06']


def test_position_filter_includes_upload_final_position(client, uploader):
    # The uploaded game is 1. e4 only, so the position after e4 is its final position
    assert UPLOAD_ID in ids_for(client, fen_query(key_after(['e4'])))


def test_position_too_common_late_is_refused(client, games_data, monkeypatch):
    monkeypatch.setattr(search, 'LATE_MAX', 0)
    response = client.get('/api/games?' + fen_query(key_after(RUY_24[:21])))
    assert response.status_code == 503 and response.json()['error']['code'] == 'query_timeout'


@pytest.mark.parametrize('fen', ['x', '8/8/8/8/8/8/8/8 w - -', 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR x KQkq -'])
def test_position_filter_validation(client, games_data, fen):
    from urllib.parse import quote
    assert client.get('/api/games?fen=' + quote(fen)).status_code == 422


# Fixture plies: tstG01 4, tstG02 3, tstG03 2, tstG04 24, tstG05 0, tstG06 2 (full moves = ceil(plies / 2))
LENGTH_QUERIES = [
    ('movesMax=0', ['tstG05']),
    ('movesMax=1', ['tstG03', 'tstG05', 'tstG06']),
    ('movesMin=2&movesMax=2', ['tstG01', 'tstG02']),
    ('movesMin=3', ['tstG04']),
    ('movesMin=12&movesMax=12', ['tstG04']),
    ('movesMin=13', []),
    ('movesMin=1', ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG06']),
    ('movesMin=0&movesMax=10000', ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06']),
    ('movesMax=2&line=e4', ['tstG02', 'tstG06']),
    ('movesMin=2&timeClass=blitz', ['tstG01']),
    ('movesMin=2&' + fen_query(key_after(['e4'])), ['tstG02', 'tstG04']),
]


@pytest.mark.parametrize('query,expected', LENGTH_QUERIES)
@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
def test_length_filter(client, games_data, monkeypatch, query, expected, gin_max):
    # gin_max 0 keeps the EXISTS form instead of collecting the matching games first
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    assert ids_for(client, query) == expected


@pytest.mark.parametrize('sort', ['newest', 'rating'])
def test_length_filter_pages(client, games_data, sort):
    full = walk(client, f'movesMin=1&sort={sort}', 50)
    assert walk(client, f'movesMin=1&sort={sort}', 1) == full and len(full) == 5


def test_length_filter_includes_upload(client, uploader):
    assert UPLOAD_ID in ids_for(client, 'movesMax=1')


# Plies: tstG05 0, tstG03 2, tstG06 2, tstG02 3, tstG01 4, tstG04 24; ties by game_id in the sort direction
SHORTEST = ['tstG05', 'tstG03', 'tstG06', 'tstG02', 'tstG01', 'tstG04']


@pytest.mark.parametrize('limit', [1, 2, 50])
def test_length_sorts(client, games_data, limit):
    assert walk(client, 'sort=shortest', limit) == SHORTEST
    assert walk(client, 'sort=longest', limit) == SHORTEST[::-1]


@pytest.mark.parametrize('query,expected', [
    ('sort=shortest&line=e4', ['tstG06', 'tstG02', 'tstG04']),
    ('sort=longest&movesMax=2', ['tstG01', 'tstG02', 'tstG06', 'tstG03', 'tstG05']),
    ('sort=shortest&player=tst_alice', ['tstG03', 'tstG01', 'tstG04']),
    ('sort=longest&' + fen_query(key_after(['e4'])), ['tstG04', 'tstG02', 'tstG06']),
])
def test_length_sorts_with_filters(client, games_data, query, expected):
    assert walk(client, query, 1) == expected
    assert walk(client, query, 50) == expected


def test_length_sort_includes_upload(client, uploader):
    assert walk(client, 'sort=shortest', 2)[:3] == ['tstG05', UPLOAD_ID, 'tstG03']


def test_length_sort_keeps_game_without_token_row(client, games_data):
    # A ready game without a token row still appears, after every game with one
    conn = games_data['conn']
    conn.execute("DELETE FROM game_move_tokens WHERE game_id = 'tstG02'")
    try:
        assert walk(client, 'sort=longest', 2) == ['tstG04', 'tstG01', 'tstG06', 'tstG03', 'tstG05', 'tstG02']
        assert walk(client, 'sort=shortest', 1)[-1] == 'tstG02'
    finally:
        conn.execute("DELETE FROM game_positions WHERE game_id = 'tstG02'")
        conn.execute("DELETE FROM game_endings WHERE game_id = 'tstG02'")
        conn.execute("DELETE FROM game_rating_sums WHERE game_id = 'tstG02'")
        insert_tokens(conn, moves_doc('tstG02', GAMES[1][12]))


@pytest.mark.parametrize('query,expected', [
    ('sort=shortest', SHORTEST), ('sort=longest', SHORTEST[::-1]),
    ('sort=shortest&movesMin=2', ['tstG02', 'tstG01', 'tstG04']),
    ('sort=longest&line=e4', ['tstG04', 'tstG02', 'tstG06']),
])
@pytest.mark.parametrize('limit', [1, 50])
def test_length_sort_cancelled_walk_falls_back_to_collect(client, games_data, monkeypatch, query, expected, limit):
    original = search._phase_rows
    calls = []

    def slow_walk(conn, w, sort, phase, cursor, lim, method='walk', ceiling=None):
        calls.append(method)
        if sort in search.LENGTH_SORTS and phase == 1 and method == 'walk':
            conn.execute('SELECT pg_sleep(1)')
        return original(conn, w, sort, phase, cursor, lim, method, ceiling)

    monkeypatch.setattr(search, '_phase_rows', slow_walk)
    monkeypatch.setattr(search, 'LENGTH_WALK_BUDGET', '20ms')
    monkeypatch.setattr(search, 'SMALL_TOTAL_MAX', -1)  # first pages must also try the walk
    assert walk(client, query, limit) == expected
    assert 'walk' in calls and 'collect' in calls
    # Card rows still load after the cancelled savepoint
    assert client.get(f'/api/games?{query}').json()['total'] == len(expected)


def test_length_sort_small_total_collects_without_walking(client, games_data, monkeypatch):
    original = search._phase_rows
    calls = []

    def record(conn, w, sort, phase, cursor, lim, method='walk', ceiling=None):
        calls.append((phase, method))
        return original(conn, w, sort, phase, cursor, lim, method, ceiling)

    monkeypatch.setattr(search, '_phase_rows', record)
    body = client.get('/api/games?sort=shortest&limit=50').json()
    assert [i['id'] for i in body['items']] == SHORTEST
    assert (1, 'walk') not in calls and (1, 'collect') in calls
    # A length filter requires a token row, so phase 2 is skipped
    calls.clear()
    client.get('/api/games?sort=shortest&movesMin=1&limit=50')
    assert all(phase == 1 for phase, _ in calls)


def test_game_id_with_nul_is_not_found(client, games_data):
    assert client.get('/api/games/a%00b').status_code == 404


def ended_by_partition(client) -> None:
    # Every ready game matches exactly one single-value endedBy, and it equals the card label
    cards = {i['id']: i['endedBy'] for i in client.get('/api/games?limit=50').json()['items']}
    seen = {}
    for label in sorted(search.ENDED_BY):
        for game_id in ids_for(client, f'endedBy={label}'):
            assert game_id not in seen, (game_id, seen.get(game_id), label)
            seen[game_id] = label
    assert seen == cards


def test_ended_by_matches_card_labels(client, uploader):
    # Fixtures: tstG01 mate, tstG02/06 resignation, tstG03 time, tstG04 draw, tstG05 *, upload NULL termination
    assert ended_by_partition(client) is None
    cards = {i['id']: i['endedBy'] for i in client.get('/api/games?limit=50').json()['items']}
    assert cards['tstG01'] == 'checkmate' and cards[UPLOAD_ID] == 'other'


@pytest.mark.parametrize('change', [
    "UPDATE games SET termination = 'Abandoned' WHERE game_id = 'tstG03'",  # decisive, not mate: other
    "UPDATE games SET termination = 'Time forfeit' WHERE game_id = 'tstG01'",  # mate wins over time
    "UPDATE games SET termination = NULL WHERE game_id = 'tstG01'",  # mate with no termination
    "UPDATE games SET termination = 'Time forfeit' WHERE game_id = 'tstG04'",  # drawn on time: draw
    "UPDATE games SET result = '*' WHERE game_id = 'tstG01'",  # unfinished game in a mate position
])
def test_ended_by_edge_cases(client, games_data, change):
    conn = games_data['conn']
    original = conn.execute("SELECT game_id, result, termination FROM games WHERE game_id IN ('tstG01', 'tstG03', 'tstG04')").fetchall()
    conn.execute(change)
    try:
        ended_by_partition(client)
    finally:
        for game_id, result, termination in original:
            conn.execute('UPDATE games SET result = %s, termination = %s WHERE game_id = %s', (result, termination, game_id))


@pytest.mark.parametrize('query,expected', [
    ('endedBy=checkmate,draw', ['tstG01', 'tstG04']),
    ('endedBy=resignation,time', ['tstG02', 'tstG03', 'tstG06']),
    ('endedBy=checkmate,resignation,time,other', ['tstG01', 'tstG02', 'tstG03', 'tstG05', 'tstG06']),
    ('endedBy=checkmate,resignation,time,other,draw', ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06']),
    ('endedBy=draw', ['tstG04']),
    ('endedBy=resignation&timeClass=blitz', ['tstG06']),
    ('endedBy=checkmate&line=f3', ['tstG01']),
    ('endedBy=resignation&movesMax=1', ['tstG06']),
])
def test_ended_by_combinations(client, games_data, query, expected):
    assert ids_for(client, query) == expected


@pytest.mark.parametrize('sort', ['newest', 'rating', 'shortest', 'longest'])
def test_ended_by_pages(client, games_data, sort):
    q = f'endedBy=resignation,time,checkmate&sort={sort}'
    assert walk(client, q, 1) == walk(client, q, 50) and len(walk(client, q, 50)) == 4


def test_rating_small_total_collects_without_walking(client, games_data, monkeypatch):
    original = search._phase_rows
    calls = []

    def record(conn, w, sort, phase, cursor, lim, method='walk', ceiling=None):
        calls.append((phase, method))
        return original(conn, w, sort, phase, cursor, lim, method, ceiling)

    monkeypatch.setattr(search, '_phase_rows', record)
    body = client.get('/api/games?sort=rating&limit=50').json()
    assert [i['id'] for i in body['items']] == RATING_QUERIES[0][1]
    assert (1, 'walk') not in calls and (1, 'collect') in calls


@pytest.mark.parametrize('query,expected', [
    ('sort=rating', RATING_QUERIES[0][1]), ('sort=shortest', SHORTEST), ('sort=longest', SHORTEST[::-1]),
])
def test_collected_pages_keep_collecting(client, games_data, monkeypatch, query, expected):
    # The first page collects (small total); later pages must collect without walking, in the same order
    original = search._phase_rows
    calls = []

    def record(conn, w, sort, phase, cursor, lim, method='walk', ceiling=None):
        calls.append((phase, method))
        return original(conn, w, sort, phase, cursor, lim, method, ceiling)

    monkeypatch.setattr(search, '_phase_rows', record)
    assert walk(client, query, 1) == expected
    assert (1, 'walk') not in calls


def test_slow_collect_does_not_mark_the_cursor(client, games_data, monkeypatch):
    # A collect slower than COLLECT_STICKY_MS leaves the next page free to walk again
    monkeypatch.setattr(search, 'COLLECT_STICKY_MS', 0)
    body = client.get('/api/games?sort=shortest&limit=2').json()
    assert search.decode_cursor(body['nextCursor'], 'shortest')['collect'] is False
    monkeypatch.setattr(search, 'COLLECT_STICKY_MS', 10_000)
    body = client.get('/api/games?sort=shortest&limit=2').json()
    assert search.decode_cursor(body['nextCursor'], 'shortest')['collect'] is True


# Players: tst_alice G01 G03 G04, tst_bob G01 G02 G05 G06, tst_carol G02 G03 G04, tst_dave G05 G06
# Openings: B20 'Tst Sicilian Defense' G01, B22 'Tst Sicilian Alapin' G02, C50 'Tst Italian Game' G03 G06,
# C55 'Tst Two Knights' G04
TEXT_QUERIES = [
    ('text=tst_a', ['tstG01', 'tstG03', 'tstG04']),
    ('text=TST_BOB', ['tstG01', 'tstG02', 'tstG05', 'tstG06']),
    ('text=tst_d', ['tstG05', 'tstG06']),
    ('text=tst', ['tstG01', 'tstG02', 'tstG03', 'tstG04', 'tstG05', 'tstG06']),
    ('text=alapin', ['tstG02']),
    ('text=sicilian', ['tstG01', 'tstG02']),
    ('text=two%20knights', ['tstG04']),
    ('text=lice', []),  # inside a username, not a prefix
    ('text=ts%25', []),  # % is a literal character
    ('text=tst%5Fa', ['tstG01', 'tstG03', 'tstG04']),  # _ is literal too and matches the real underscore
    ('text=italian&timeClass=blitz', ['tstG06']),
    ('text=tst_c&line=e4', ['tstG02', 'tstG04']),
    ('text=xq', []),
]


@pytest.mark.parametrize('query,expected', TEXT_QUERIES)
@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
def test_text_filter(client, games_data, monkeypatch, query, expected, gin_max):
    # gin_max 0 uses the OR forms (hashed for counts, probe for pages) instead of collecting ids
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    assert ids_for(client, query) == expected


class _DictConn:
    # Minimal wrapper so search helpers get dict rows from the fixture connection
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=None):
        from psycopg.rows import dict_row
        return self.conn.cursor(row_factory=dict_row).execute(sql, params)


def test_text_underscore_is_not_a_wildcard(client, games_data):
    # tst_ with _ as a wildcard would also match a name like tstXalice
    conn = games_data['conn']
    pid = conn.execute("INSERT INTO players (source, lichess_id, username) VALUES ('lichess', 'tstxwild', 'tstxwild')"
                       ' RETURNING player_id').fetchone()[0]
    try:
        assert search._like_escape('a_b%c\\') == 'a\\_b\\%c\\\\'
        players, _ = search._text_ids(_DictConn(conn), 'tst_')
        assert pid not in players and set(games_data['players'][n] for n in ('tst_alice', 'tst_bob')) <= set(players)
        players, _ = search._text_ids(_DictConn(conn), 'tstx')
        assert pid in players
    finally:
        conn.execute('DELETE FROM players WHERE player_id = %s', (pid,))


def test_text_finds_uploaded_player_by_display_name(client, uploader):
    assert ids_for(client, 'text=tst%20upl') == [UPLOAD_ID]


@pytest.mark.parametrize('sort', ['newest', 'rating', 'shortest', 'longest'])
@pytest.mark.parametrize('gin_max', [search.MOVE_GIN_MAX, 0])
def test_text_pages(client, games_data, monkeypatch, sort, gin_max):
    monkeypatch.setattr(search, 'MOVE_GIN_MAX', gin_max)
    q = f'text=tst_b&sort={sort}'
    assert walk(client, q, 1) == walk(client, q, 50) and len(walk(client, q, 50)) == 4


def test_searches_are_never_prepared(client, games_data):
    # Every search must be planned with its own values (see Databases in app/db.py)
    for _ in range(8):
        assert client.get('/api/games?text=tst_b&sort=rating').status_code == 200
    db = client.app.state.db
    with db.transaction() as conn:
        assert conn.prepare_threshold is None
        assert conn.execute('SELECT count(*) AS n FROM pg_prepared_statements').fetchone()['n'] == 0


# Playlists (migration 010, app/routers/playlists.py)

def sign_up(client, make_username) -> str:
    name = make_username()
    assert client.post('/api/auth/register', json={'username': name, 'password': PASSWORD}).status_code == 201
    return name


def test_playlists_require_sign_in(client, games_data):
    assert client.get('/api/playlists').status_code == 401
    assert client.post('/api/playlists', json={'name': 'x'}).status_code == 401
    assert client.get('/api/games/tstG01/playlists').status_code == 401


def test_playlist_lifecycle(client, games_data, make_username):
    sign_up(client, make_username)
    created = client.post('/api/playlists', json={'name': '  Openings  ', 'gameId': 'tstG01'})
    assert created.status_code == 201
    pid = created.json()['id']
    assert created.json()['name'] == 'Openings' and isinstance(pid, str)
    # Add, add again with a note, add a second game; omitted note keeps the stored one
    assert client.put(f'/api/playlists/{pid}/games/tstG02').json()['note'] == ''
    assert client.put(f'/api/playlists/{pid}/games/tstG02', json={'note': 'Alapin idea'}).json()['note'] == 'Alapin idea'
    assert client.put(f'/api/playlists/{pid}/games/tstG02').json()['note'] == 'Alapin idea'
    assert client.put(f'/api/playlists/{pid}/games/tstG04', json={'note': 'long one'}).status_code == 200
    detail = client.get(f'/api/playlists/{pid}').json()
    assert [i['game']['id'] for i in detail['items']] == ['tstG04', 'tstG02', 'tstG01']  # newest first
    assert detail['items'][1]['note'] == 'Alapin idea' and detail['items'][2]['note'] == ''
    assert detail['items'][0]['game']['white'] == 'tst_alice'
    listing = client.get('/api/playlists').json()
    assert listing[0]['gameCount'] == 3 and [g['id'] for g in listing[0]['preview']] == ['tstG04', 'tstG02', 'tstG01']
    assert client.get('/api/games/tstG02/playlists').json() == [pid]
    # Blank note clears it; rename; remove an entry; delete
    assert client.put(f'/api/playlists/{pid}/games/tstG02', json={'note': '   '}).json()['note'] == ''
    assert client.patch(f'/api/playlists/{pid}', json={'name': 'Renamed'}).json()['name'] == 'Renamed'
    assert client.delete(f'/api/playlists/{pid}/games/tstG02').status_code == 204
    assert client.delete(f'/api/playlists/{pid}/games/tstG02').status_code == 404
    assert client.get('/api/games/tstG02/playlists').json() == []
    assert client.delete(f'/api/playlists/{pid}').status_code == 204
    assert client.get(f'/api/playlists/{pid}').status_code == 404
    # Games are never removed with entries or playlists
    assert client.get('/api/games/tstG02').status_code == 200


def test_playlist_names_unique_per_owner_ignoring_case(client, games_data, make_username):
    sign_up(client, make_username)
    first = client.post('/api/playlists', json={'name': 'Endgames'}).json()['id']
    second = client.post('/api/playlists', json={'name': 'Tactics'}).json()['id']
    clash = client.post('/api/playlists', json={'name': 'endGAMES'})
    assert clash.status_code == 409 and clash.json()['error']['code'] == 'playlist_name_taken'
    assert client.patch(f'/api/playlists/{second}', json={'name': ' ENDGAMES '}).status_code == 409
    assert client.patch(f'/api/playlists/{first}', json={'name': 'ENDGAMES'}).status_code == 200  # own name, new case
    # Another user may use the same name
    sign_up(client, make_username)
    assert client.post('/api/playlists', json={'name': 'Endgames'}).status_code == 201


def test_playlists_are_private_except_to_superusers(client, games_data, make_username, db_conn):
    sign_up(client, make_username)
    pid = client.post('/api/playlists', json={'name': 'Mine', 'gameId': 'tstG01'}).json()['id']
    other = sign_up(client, make_username)
    for call in (client.get(f'/api/playlists/{pid}'), client.patch(f'/api/playlists/{pid}', json={'name': 'x'}),
                 client.put(f'/api/playlists/{pid}/games/tstG02'), client.delete(f'/api/playlists/{pid}/games/tstG01'),
                 client.delete(f'/api/playlists/{pid}')):
        assert call.status_code == 404
    assert client.get('/api/playlists').json() == [] and client.get('/api/games/tstG01/playlists').json() == []
    db_conn.execute("UPDATE users SET role = 'superuser' WHERE username = %s", (other,))
    assert [i['game']['id'] for i in client.get(f'/api/playlists/{pid}').json()['items']] == ['tstG01']
    assert client.patch(f'/api/playlists/{pid}', json={'name': 'Checked'}).status_code == 200


@pytest.mark.parametrize('call', [
    ('post', '/api/playlists', {'name': ''}),
    ('post', '/api/playlists', {'name': '   '}),
    ('post', '/api/playlists', {'name': 'x' * 101}),
    ('post', '/api/playlists', {'name': 'ok', 'owner': 1}),
    ('post', '/api/playlists', {'name': 'a\u0000b'}),
    ('post', '/api/playlists', {}),
])
def test_playlist_validation(client, games_data, make_username, call):
    sign_up(client, make_username)
    method, url, body = call
    assert getattr(client, method)(url, json=body).status_code == 422


def test_playlist_entry_rules(client, games_data, make_username):
    sign_up(client, make_username)
    pid = client.post('/api/playlists', json={'name': 'Rules'}).json()['id']
    assert client.put(f'/api/playlists/{pid}/games/tstG07').status_code == 404  # pending game
    assert client.put(f'/api/playlists/{pid}/games/nope').status_code == 404
    assert client.put(f'/api/playlists/{pid}/games/tstG01', json={'note': 'x' * 2001}).status_code == 422
    assert client.put(f'/api/playlists/{pid}/games/tstG01', json={'note': 'x' * 2000}).status_code == 200
    assert client.post('/api/playlists', json={'name': 'Bad game', 'gameId': 'tstG07'}).status_code == 404
    names = [p['name'] for p in client.get('/api/playlists').json()]
    assert names == ['Rules']  # the failed create left nothing behind
    for bad in ('abc', '-1', '0x1', '99999999999999999999', '%C2%B2'):
        assert client.get(f'/api/playlists/{bad}').status_code == 404


def test_database_enforces_playlist_rules(client, games_data, make_username, db_conn):
    import psycopg
    name = sign_up(client, make_username)
    user_id = db_conn.execute('SELECT user_id FROM users WHERE username = %s', (name,)).fetchone()[0]
    db_conn.execute("INSERT INTO playlist (user_id, name) VALUES (%s, 'Base')", (user_id,))
    for sql, error in [
        ("INSERT INTO playlist (user_id, name) VALUES (%s, 'BASE')", psycopg.errors.UniqueViolation),
        ("INSERT INTO playlist (user_id, name) VALUES (%s, ' padded')", psycopg.errors.CheckViolation),
        ("INSERT INTO playlist (user_id, name) VALUES (%s, repeat('x', 101))", psycopg.errors.CheckViolation),
    ]:
        with pytest.raises(error):
            db_conn.execute(sql, (user_id,))
    pid = db_conn.execute('SELECT playlist_id FROM playlist WHERE user_id = %s', (user_id,)).fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation):
        db_conn.execute("INSERT INTO playlist_game (playlist_id, game_id, note) VALUES (%s, 'tstG01', '')", (pid,))


# Players (migration 011 v_player_totals, app/routers/players.py)

@pytest.fixture
def totals(games_data):
    games_data['conn'].execute('REFRESH MATERIALIZED VIEW v_player_totals')
    return games_data


def test_ranked_players_follow_the_record_rules(client, totals):
    rows = client.get('/api/players?prefix=tst_').json()
    assert [(r['username'], r['games'], r['won'], r['drew'], r['lost']) for r in rows] == [
        ('tst_bob', 4, 3, 0, 0),      # the unfinished game counts as played, not as a result
        ('tst_alice', 3, 1, 1, 1),    # pending game excluded
        ('tst_carol', 3, 0, 1, 2),
        ('tst_dave', 2, 0, 0, 1),
    ]
    assert rows[0]['avgRating'] == 2067 and rows[1]['avgRating'] == 1967
    assert [r['username'] for r in client.get('/api/players?prefix=TST_C').json()] == ['tst_carol']
    assert client.get('/api/players?prefix=tst%25').json() == []  # % is literal
    assert len(client.get('/api/players?prefix=tst_&limit=2').json()) == 2
    # Uploaded players have no row
    assert client.get('/api/players?prefix=Tst%20Up').json() == []


def test_search_suggestions(client, totals):
    assert client.get('/api/search/suggest?q=tst_').json() == {'players': [
        {'username': 'tst_bob', 'games': 4}, {'username': 'tst_alice', 'games': 3},
        {'username': 'tst_carol', 'games': 3}, {'username': 'tst_dave', 'games': 2}]}
    assert client.get('/api/search/suggest?q=t').json() == {'players': []}
    # Long search box text, such as an opening name, simply has no player suggestions
    assert client.get('/api/search/suggest?q=' + 'Sicilian Defense Najdorf Variation English Attack').json() == {
        'players': []}


@pytest.mark.parametrize('url', ['/api/players?limit=0', '/api/players?limit=101', '/api/players?limit=x',
                                 '/api/players?prefix=' + 'x' * 31, '/api/players?sort=games',
                                 '/api/players?prefix=a&prefix=b', '/api/search/suggest?q=a%00b',
                                 '/api/players?limit=5&limit=7', '/api/search/suggest?q=ab&q=cd',
                                 '/api/search/suggest?player=x'])
def test_player_list_validation(client, totals, url):
    assert client.get(url).status_code == 422


def test_player_page(client, totals):
    conn = totals['conn']
    conn.execute("UPDATE games SET rated = true WHERE game_id IN ('tstG01', 'tstG03')")
    try:
        page = client.get('/api/players/TST_ALICE').json()
    finally:
        conn.execute("UPDATE games SET rated = NULL WHERE game_id IN ('tstG01', 'tstG03')")
    assert (page['username'], page['games'], page['won'], page['drew'], page['lost']) == ('tst_alice', 3, 1, 1, 1)
    assert (page['firstPlayed'], page['lastPlayed']) == ('2025-01-05T12:00:00Z', '2025-01-07T20:00:00Z')
    assert (page['peakRating'], page['latestRating']) == (2400, 1500)
    assert sorted((r['timeClass'], r['games']) for r in page['byTimeClass']) == [
        ('blitz', 1), ('classical', 1), ('rapid', 1)]
    assert page['byColour'] == {'white': {'games': 2, 'won': 0, 'drew': 1, 'lost': 1},
                                'black': {'games': 1, 'won': 1, 'drew': 0, 'lost': 0}}
    # Rated finished games only, oldest first
    assert [(h['gameId'], h['timeClass'], h['rating'], h['opponent']) for h in page['ratingHistory']] == [
        ('tstG01', 'blitz', 2000, 'tst_bob'), ('tstG03', 'rapid', 2400, 'tst_carol')]
    assert [(o['opening'], o['colour'], o['games']) for o in page['openings']] == [
        ('Tst Italian Game', 'black', 1), ('Tst Sicilian Defense', 'white', 1), ('Tst Two Knights', 'white', 1)]
    assert [g['id'] for g in page['recentGames']] == ['tstG04', 'tstG03', 'tstG01']


def test_ultrabullet_is_its_own_time_class(client, totals):
    conn = totals['conn']
    row = conn.execute("INSERT INTO time_control (notation, base_seconds, increment_seconds) VALUES ('15+0', 15, 0)"
                       ' ON CONFLICT (notation) DO NOTHING RETURNING time_control_id').fetchone()
    tc = conn.execute("SELECT time_control_id FROM time_control WHERE notation = '15+0'").fetchone()[0]
    old = conn.execute("SELECT time_control_id FROM games WHERE game_id = 'tstG06'").fetchone()[0]
    conn.execute("UPDATE games SET time_control_id = %s WHERE game_id = 'tstG06'", (tc,))
    try:
        classes = {r['timeClass']: r['games'] for r in client.get('/api/players/tst_dave').json()['byTimeClass']}
    finally:
        conn.execute("UPDATE games SET time_control_id = %s WHERE game_id = 'tstG06'", (old,))
        if row:
            conn.execute('DELETE FROM time_control WHERE time_control_id = %s', (tc,))
    assert classes == {'ultrabullet': 1, 'unknown': 1}


@pytest.mark.parametrize('name', ['nobody_here', 'Tst%20Uploaded%20White', 'a%25', 'x' * 31])
def test_unknown_player_is_404(client, totals, name):
    response = client.get(f'/api/players/{name}')
    assert response.status_code == 404 and response.json()['error']['code'] == 'not_found'


# Leaderboard and the player profile's tables (migration 013 v_player_board, app/routers/players.py)

SCHOLAR = ['e4', 'e5', 'Qh5', 'Nc6', 'Bc4', 'Nf6', 'Qxf7#']
FOOL = ['f3', 'e5', 'g4', 'Qh4#']
# (id, hero colour, result, termination, eco, control, played, hero rating, hero diff, foe rating, moves)
HERO_GAMES = [
    ('tstH01', 'white', '1-0', 'Normal', 'C50', '180+0', at(3), 2000, 10, 2100, SCHOLAR),      # mate, upset
    ('tstH02', 'black', '0-1', 'Normal', 'C50', '180+0', at(11), 2010, 5, 1900, ['e4', 'e5']),  # resignation
    ('tstH03', 'white', '1-0', 'Time forfeit', 'C50', '180+0', at(12), 2015, 12, 2200, ['d4', 'd5']),
    ('tstH04', 'white', '0-1', 'Normal', 'B20', '180+0', at(13), 2027, -8, 2050, FOOL),         # mated
    ('tstH05', 'black', '1/2-1/2', 'Normal', None, '60+0', at(14), 1800, 0, 1800, ['e4', 'e5', 'Nf3']),
    ('tstH06', 'white', '*', 'Unterminated', None, '180+0', at(14, 13), 2019, None, None, []),
]


@pytest.fixture
def board(games_data):
    # A player with enough games for the leaderboard (5 in blitz, 6 in all), against one opponent
    conn = games_data['conn']
    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    mongo = mongo_client[MONGO_DB]
    ids = [g[0] for g in HERO_GAMES]

    def remove():
        conn.execute('DELETE FROM games WHERE game_id = ANY(%s)', (ids,))
        conn.execute("DELETE FROM players WHERE lichess_id IN ('tstb_hero', 'tstb_foe')")
        mongo.game_moves.delete_many({'_id': {'$in': ids}})

    remove()
    with conn.transaction():
        hero, foe = (conn.execute("INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s)"
                                  ' RETURNING player_id', (name.lower(), name)).fetchone()[0]
                     for name in ('Tstb_Hero', 'tstb_foe'))
        for gid, colour, result, term, eco, tc, played, rating, diff, foe_rating, sans in HERO_GAMES:
            opening = conn.execute('SELECT opening_id FROM opening WHERE eco = %s AND name = %s',
                                   (eco, OPENINGS[eco])).fetchone()[0] if eco else None
            conn.execute(
                'INSERT INTO games (game_id, source, result, termination, played_at, opening_id, time_control_id,'
                " import_state, content_hash, analysis_available, rated) VALUES (%s, 'lichess', %s, %s, %s, %s, %s,"
                " 'ready', %s, false, true)",
                (gid, result, term, played, opening, games_data['controls'][tc], hashlib.sha256(gid.encode()).hexdigest()))
            other = 'black' if colour == 'white' else 'white'
            conn.execute('INSERT INTO game_player (game_id, color, player_id, rating, rating_diff, title_at_game)'
                         " VALUES (%s, %s, %s, %s, %s, 'FM')", (gid, colour, hero, rating, diff))
            conn.execute('INSERT INTO game_player (game_id, color, player_id, rating) VALUES (%s, %s, %s, %s)',
                         (gid, other, foe, foe_rating))
            insert_tokens(conn, moves_doc(gid, sans))
    mongo.game_moves.insert_many([moves_doc(g[0], g[10]) for g in HERO_GAMES])
    conn.execute('REFRESH MATERIALIZED VIEW v_player_totals')
    conn.execute('REFRESH MATERIALIZED VIEW v_player_board')
    yield games_data
    remove()
    conn.execute('REFRESH MATERIALIZED VIEW v_player_totals')
    conn.execute('REFRESH MATERIALIZED VIEW v_player_board')
    mongo_client.close()


def test_leaderboard_row(client, board):
    body = client.get('/api/leaderboard?minGames=5').json()
    # tstb_foe also has 6 games; the hero's name sorts first
    assert body['total'] == 2 and [r['username'] for r in body['items']] == ['tstb_foe', 'Tstb_Hero']
    assert body['period'] == {'from': '2025-01-03T12:00:00Z', 'to': '2025-01-14T13:00:00Z'}
    hero = body['items'][1]
    assert (hero['rank'], hero['title'], hero['games'], hero['won'], hero['drew'], hero['lost']) == (2, 'FM', 6, 3, 1, 1)
    assert (hero['score'], hero['avgRating']) == (70.0, 1979)
    # Rating columns come from the most played class only: the bullet game's 1800 is not on the blitz line
    assert (hero['ratingClass'], hero['rating'], hero['peak'], hero['change']) == ('blitz', 2019, 2027, 19)
    assert hero['trend'] == [2000, 2010, 2015, 2027, 2019]
    assert hero['mix'] == [{'timeClass': 'blitz', 'games': 5}, {'timeClass': 'bullet', 'games': 1}]
    assert (hero['favouriteOpening'], hero['lastPlayed']) == ('Tst Italian Game', '2025-01-14T13:00:00Z')


def test_leaderboard_filters_and_sorts(client, board):
    def names(query):
        base = '' if 'minGames' in query else 'minGames=5&'
        return [r['username'] for r in client.get(f'/api/leaderboard?{base}{query}').json()['items']]

    assert names('sort=rating') == ['tstb_foe', 'Tstb_Hero']            # latest blitz ratings 2050 and 2019
    assert names('sort=rating&order=asc') == ['Tstb_Hero', 'tstb_foe']
    assert names('sort=username') == ['tstb_foe', 'Tstb_Hero']
    assert names('sort=username&order=desc') == ['Tstb_Hero', 'tstb_foe']
    assert names('prefix=TSTB_H') == ['Tstb_Hero']
    assert names('minGames=7') == []
    # One class: only its games count, and the bullet game drops out
    blitz = client.get('/api/leaderboard?minGames=5&timeClass=blitz&prefix=tstb_h').json()['items'][0]
    assert (blitz['games'], blitz['won'], blitz['drew'], blitz['lost'], blitz['score']) == (5, 3, 0, 1, 75.0)
    assert blitz['mix'] == [{'timeClass': 'blitz', 'games': 5}] and blitz['ratingClass'] == 'blitz'
    assert names('timeClass=bullet') == []
    # Last 7 days of the data start on 7 January, so the game of 3 January is outside
    week = client.get('/api/leaderboard?minGames=5&period=7&prefix=tstb_h').json()
    assert week['period']['from'] == '2025-01-07T13:00:00Z'
    assert [(r['games'], r['won'], r['change'], r['trend']) for r in week['items']] == [
        (5, 2, 9, [2010, 2015, 2027, 2019])]
    page = client.get('/api/leaderboard?minGames=5&limit=1&offset=1').json()
    assert page['total'] == 2 and [(r['rank'], r['username']) for r in page['items']] == [(2, 'Tstb_Hero')]


@pytest.mark.parametrize('query', ['sort=wins', 'order=up', 'timeClass=hyper', 'period=30', 'minGames=4',
                                   'minGames=x', 'limit=0', 'limit=101', 'offset=10001', 'prefix=' + 'x' * 31,
                                   'sort=games&sort=score', 'colour=white', 'prefix=a%00'])
def test_leaderboard_validation(client, board, query):
    assert client.get(f'/api/leaderboard?{query}').status_code == 422


def test_player_summary(client, board):
    page = client.get('/api/players/tstb_hero').json()
    assert (page['username'], page['title'], page['rank'], page['games']) == ('Tstb_Hero', 'FM', 1, 6)
    assert page['summary'] == {
        'avgOpponent': 2010,
        'vsHigher': {'games': 3, 'won': 2},
        # Three wins in a row, then the loss ends the run
        'longestWinStreak': {'games': 3, 'from': '2025-01-03T12:00:00Z', 'to': '2025-01-12T12:00:00Z'},
        'avgMoves': {'all': 2.0, 'won': 2.0, 'lost': 2.0},
        'bestWin': {'opponent': 'tstb_foe', 'rating': 2200, 'timeClass': 'blitz', 'gameId': 'tstH03',
                    'playedAt': '2025-01-12T12:00:00Z'},
        'busiestDay': {'day': '2025-01-14', 'games': 2},
        'activeDays': 5,
        'endings': {'won': {'checkmate': 1, 'resignation': 1, 'time': 1, 'other': 0},
                    'lost': {'checkmate': 1, 'resignation': 0, 'time': 0, 'other': 0}},
    }
    assert [(h['gameId'], h['outcome'], h['opponentRating'], h['ratingDiff']) for h in page['ratingHistory']] == [
        ('tstH01', 'won', 2100, 10), ('tstH02', 'won', 1900, 5), ('tstH03', 'won', 2200, 12),
        ('tstH04', 'lost', 2050, -8), ('tstH05', 'drew', 1800, 0)]
    # A player with no win has no streak and no best win
    quiet = client.get('/api/players/tst_carol').json()['summary']
    assert quiet['longestWinStreak'] is None and quiet['bestWin'] is None


def test_player_games_table(client, board):
    body = client.get('/api/players/tstb_hero/games').json()
    assert body['total'] == 6 and [g['id'] for g in body['items']] == [
        'tstH06', 'tstH05', 'tstH04', 'tstH03', 'tstH02', 'tstH01']
    assert body['summary'] == {'games': 6, 'won': 3, 'drew': 1, 'lost': 1, 'score': 70.0, 'avgOpponent': 2010,
                               'avgMoves': 2.0, 'checkmatesGiven': 1, 'checkmatesTaken': 1, 'upsets': 2}
    assert body['items'][0] == {
        'id': 'tstH06', 'playedAt': '2025-01-14T13:00:00Z', 'colour': 'white', 'opponent': 'tstb_foe',
        'opponentRating': None, 'rating': 2019, 'ratingDiff': None, 'outcome': None, 'result': '*', 'eco': None,
        'opening': None, 'timeControl': '180+0', 'timeClass': 'blitz', 'moves': 0, 'endedBy': 'other',
        'hasAnalysis': False}
    assert [(g['id'], g['endedBy'], g['moves']) for g in body['items'][2:]] == [
        ('tstH04', 'checkmate', 2), ('tstH03', 'time', 1), ('tstH02', 'resignation', 1), ('tstH01', 'checkmate', 4)]
    won_white = client.get('/api/players/tstb_hero/games?outcome=won&colour=white').json()
    assert [g['id'] for g in won_white['items']] == ['tstH03', 'tstH01']
    assert (won_white['summary']['score'], won_white['summary']['upsets']) == (100.0, 2)
    assert client.get('/api/players/tstb_hero/games?timeClass=bullet').json()['total'] == 1
    paged = client.get('/api/players/tstb_hero/games?limit=2&offset=4').json()
    assert paged['total'] == 6 and [g['id'] for g in paged['items']] == ['tstH02', 'tstH01']
    assert client.get('/api/players/nobody_here/games').status_code == 404
    for bad in ('outcome=win', 'colour=red', 'timeClass=all', 'limit=0', 'by=day'):
        assert client.get(f'/api/players/tstb_hero/games?{bad}').status_code == 422, bad


def test_player_breakdowns(client, board):
    def rows(by):
        return client.get(f'/api/players/tstb_hero/breakdown?by={by}').json()['items']

    assert [(r['key'], r['games'], r['won'], r['lost'], r['asWhite'], r['asBlack']) for r in rows('opening')] == [
        ('Tst Italian Game', 3, 3, 0, 2, 1), ('Tst Sicilian Defense', 1, 0, 1, 1, 0)]
    (foe,) = rows('opponent')
    assert (foe['key'], foe['games'], foe['score'], foe['ratingChange'], foe['opponentRating']) == (
        'tstb_foe', 6, 70.0, 19, None)      # the latest meeting is the unfinished game without a rating
    assert [(r['key'], r['timeClass'], r['games'], r['latestRating'], r['peak'], r['lossesOnTime'])
            for r in rows('timeControl')] == [('180+0', 'blitz', 5, 2019, 2027, 0), ('60+0', 'bullet', 1, 1800, 1800, 0)]
    days = rows('day')
    assert [r['key'] for r in days] == ['2025-01-14', '2025-01-13', '2025-01-12', '2025-01-11', '2025-01-03']
    assert (days[0]['games'], days[0]['drew'], days[0]['timeClasses']) == (2, 1, ['blitz', 'bullet'])
    assert client.get('/api/players/tstb_hero/breakdown').status_code == 422
    assert client.get('/api/players/tstb_hero/breakdown?by=colour').status_code == 422
    assert client.get('/api/players/nobody_here/breakdown?by=day').status_code == 404


# Inputs that used to end in a 500 (backend review, 19 Nov 2026)

def test_last_representable_day_has_no_next_day(client, games_data):
    for path in ('/api/games', '/api/games/count'):
        assert client.get(f'{path}?dateTo=9999-12-31').status_code == 200
    assert client.get('/api/games/count?dateTo=9999-12-31').json() == client.get('/api/games/count').json()
    assert client.get('/api/games/count?dateFrom=9999-12-31').json()['total'] == 0


def test_turn_filter_stops_at_the_last_token_ply(client, games_data):
    # Plies 1 to 1023 have tokens: White's move 512 is the last one, Black's 512 would be ply 1024
    assert client.get('/api/games/count?turn=512&turnColor=white&turnMove=e4').status_code == 200
    late = client.get('/api/games/count?turn=512&turnColor=black&turnMove=e4')
    assert late.status_code == 422 and '511' in late.json()['error']['message']
    assert client.get('/api/games/count?turn=511&turnColor=black&turnMove=e4').status_code == 200


def test_removing_a_malformed_game_id_from_a_playlist_is_404(client, games_data, make_username):
    sign_up(client, make_username)
    pid = client.post('/api/playlists', json={'name': 'Ids'}).json()['id']
    for game_id in ('a%00b', 'x' * 65):
        assert client.delete(f'/api/playlists/{pid}/games/{game_id}').status_code == 404


def test_search_budget_covers_the_whole_request(client, games_data, monkeypatch):
    # Every statement of a search draws on one budget; with almost none, the request stops with a 503
    from app import search
    assert (search._ms('500ms'), search._ms('5s'), search._ms('1h')) == (500, 5000, 3_600_000)
    monkeypatch.setattr(search, 'STATEMENT_TIMEOUT', '1ms')
    for url in ('/api/games?sort=longest', '/api/games/count?player=tst'):
        response = client.get(url)
        assert response.status_code == 503 and response.json()['error']['code'] == 'query_timeout', url
    monkeypatch.undo()
    assert client.get('/api/games?sort=longest').status_code == 200


# Playlists redesign (migration 015): description, last change, list figures, saved-in lookup

def test_playlist_description_and_last_change(client, games_data, make_username, db_conn):
    sign_up(client, make_username)
    made = client.post('/api/playlists', json={'name': 'Mates', 'description': '  Short wins  '}).json()
    assert (made['description'], made['updatedAt']) == ('Short wins', made['createdAt'])
    pid = made['id']

    def changed():
        return client.get(f'/api/playlists/{pid}').json()['updatedAt']

    stamps = [changed()]
    # Every kind of change moves the time on: add, note, remove, rename, description
    for call in (lambda: client.put(f'/api/playlists/{pid}/games/tstG01'),
                 lambda: client.put(f'/api/playlists/{pid}/games/tstG01', json={'note': 'look here'}),
                 lambda: client.delete(f'/api/playlists/{pid}/games/tstG01'),
                 lambda: client.patch(f'/api/playlists/{pid}', json={'name': 'Mating nets'}),
                 lambda: client.patch(f'/api/playlists/{pid}', json={'description': 'Longer text'})):
        assert call().status_code in (200, 204)
        stamps.append(changed())
    assert stamps == sorted(set(stamps)) and len(stamps) == 6
    page = client.get(f'/api/playlists/{pid}').json()
    assert (page['name'], page['description']) == ('Mating nets', 'Longer text')
    # A change of one field keeps the other; a blank description clears it
    cleared = client.patch(f'/api/playlists/{pid}', json={'description': '   '}).json()
    assert (cleared['name'], cleared['description']) == ('Mating nets', '')
    assert client.get(f'/api/playlists/{pid}').json()['description'] == ''
    for body in ({}, {'name': None}, {'description': 'x' * 501}, {'name': 'ok', 'colour': 'red'}):
        assert client.patch(f'/api/playlists/{pid}', json=body).status_code == 422, body
    assert client.post('/api/playlists', json={'name': 'Long', 'description': 'x' * 501}).status_code == 422
    with pytest.raises(Exception):
        db_conn.execute("UPDATE playlist SET description = ' padded ' WHERE playlist_id = %s", (int(pid),))


def test_playlist_list_figures(client, games_data, make_username):
    sign_up(client, make_username)
    study = client.post('/api/playlists', json={'name': 'Study'}).json()['id']
    client.post('/api/playlists', json={'name': 'Empty'})
    for game_id, note in (('tstG01', 'fool'), ('tstG02', None), ('tstG04', 'draw'), ('tstG06', None)):
        client.put(f'/api/playlists/{study}/games/{game_id}', json={'note': note} if note else None)
    listed = {p['name']: p for p in client.get('/api/playlists').json()}
    assert (listed['Study']['gameCount'], listed['Study']['noteCount']) == (4, 2)
    # tstG01 0-1, tstG02 1-0, tstG04 draw, tstG06 1-0
    assert listed['Study']['results'] == {'white': 2, 'draws': 1, 'black': 1}
    # One game each; ties are listed by name and capped at three
    assert listed['Study']['openings'] == [{'name': 'Tst Italian Game', 'games': 1},
                                           {'name': 'Tst Sicilian Alapin', 'games': 1},
                                           {'name': 'Tst Sicilian Defense', 'games': 1}]
    assert len(listed['Study']['preview']) == 3
    empty = listed['Empty']
    assert (empty['gameCount'], empty['noteCount'], empty['results'], empty['openings'], empty['preview']) == (
        0, 0, {'white': 0, 'draws': 0, 'black': 0}, [], [])


def test_which_playlists_hold_a_page_of_games(client, games_data, make_username):
    sign_up(client, make_username)
    a = client.post('/api/playlists', json={'name': 'A', 'gameId': 'tstG01'}).json()['id']
    b = client.post('/api/playlists', json={'name': 'B', 'gameId': 'tstG01'}).json()['id']
    client.put(f'/api/playlists/{b}/games/tstG02')
    saved = client.get('/api/playlists/containing?gameIds=tstG01,tstG02,tstG03,nope').json()
    assert saved == {'tstG01': sorted([a, b], key=int), 'tstG02': [b]}
    for query in ('', 'gameIds=', 'gameIds=' + ','.join(['x'] * 101), 'gameIds=a&gameIds=b', 'ids=a'):
        assert client.get(f'/api/playlists/containing?{query}').status_code == 422, query
    # Another user sees none of it
    client.post('/api/auth/logout')
    sign_up(client, make_username)
    assert client.get('/api/playlists/containing?gameIds=tstG01').json() == {}
    client.post('/api/auth/logout')
    assert client.get('/api/playlists/containing?gameIds=tstG01').status_code == 401
