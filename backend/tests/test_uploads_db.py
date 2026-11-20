import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from pymongo import MongoClient

from conftest import _settings

PASSWORD = 'longenough1'
MATE = '1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0'
DATASET_ID = 'tstLi001'


def pgn(white='Alice Upload', black='Bob Upload', moves='1. e4 e5 2. Nf3 Nc6 1/2-1/2', result='1/2-1/2', **extra):
    headers = {'Event': 'Club game', 'White': white, 'Black': black, 'Result': result, **extra}
    return ''.join(f'[{k} "{v}"]\n' for k, v in headers.items()) + '\n' + moves + '\n'


@pytest.fixture
def mongo(test_dsn):
    settings = _settings(test_dsn)
    client = MongoClient(settings.mongo_uri)
    yield client[settings.mongo_db]
    client.close()


@pytest.fixture
def account(client, make_username, db_conn, mongo):
    # Signs up users on demand; afterwards removes their uploads from both databases (make_username then
    # deletes the accounts)
    users = []

    def sign_up() -> str:
        name = make_username()
        assert client.post('/api/auth/register', json={'username': name, 'password': PASSWORD}).status_code == 201
        users.append(name)
        return name

    yield sign_up
    for name in users:
        ids = [r[0] for r in db_conn.execute(
            'SELECT g.game_id FROM games g JOIN users u ON u.user_id = g.uploaded_by WHERE u.username = %s', (name,))]
        players = [r[0] for r in db_conn.execute(
            "SELECT gp.player_id FROM game_player gp JOIN players p USING (player_id)"
            " WHERE gp.game_id = ANY(%s) AND p.source = 'upload'", (ids,))]
        db_conn.execute('DELETE FROM games WHERE game_id = ANY(%s)', (ids,))
        db_conn.execute('DELETE FROM players WHERE player_id = ANY(%s)', (players,))
        mongo.game_moves.delete_many({'_id': {'$in': ids}})
        mongo.game_analysis.delete_many({'_id': {'$in': ids}})


def upload(client, text, dry=False):
    response = client.post('/api/uploads', json={'pgn': text, 'dryRun': dry})
    assert response.status_code == 200, response.text
    return response.json()['results']


def test_uploads_require_sign_in(client, test_dsn):
    assert client.post('/api/uploads', json={'pgn': pgn()}).status_code == 401
    assert client.get('/api/uploads').status_code == 401
    assert client.patch('/api/games/UPL:0000', json={'result': '1-0'}).status_code == 401
    assert client.delete('/api/games/UPL:0000').status_code == 401


def test_dry_run_checks_without_storing(client, account):
    account()
    text = '\n'.join([
        pgn(),
        pgn(moves='1. e4 e5 2. Ke3 1/2-1/2'),
        pgn(moves='1/2-1/2'),
        pgn(white='?'),
        pgn(),
        pgn(moves='1. e4 e5 1-0'),  # movetext result differs from the header
    ])
    results = upload(client, text, dry=True)
    assert [r['status'] for r in results] == ['ok', 'invalid', 'invalid', 'invalid', 'duplicate', 'invalid']
    assert results[1]['message'] == 'Illegal move "Ke3" at move 2'
    assert results[2]['message'] == 'No moves found'
    assert results[3]['message'].startswith('White name is required')
    assert results[4]['message'] == 'Repeated in this upload'
    assert client.get('/api/uploads').json() == []


def test_upload_writes_both_databases(client, account, db_conn, mongo):
    account()
    white = 'Up ' + uuid.uuid4().hex[:8]
    text = pgn(white=white, moves=MATE, result='1-0', ECO='C23', Opening="Bishop's Opening",
               TimeControl='300+3', UTCDate='2025.01.02', UTCTime='10:00:00')
    [result] = upload(client, text)
    assert result['status'] == 'added'
    game = result['game']
    game_id = game['id']
    assert game_id.startswith('UPL:') and game['white'] == white and game['isMine'] is True
    assert (game['endedBy'], game['timeClass'], game['opening']) == ('checkmate', 'blitz', "Bishop's Opening")
    assert client.get(f'/api/games/{game_id}').json()['moves'][-1].rstrip('#') == 'Qxf7'
    # Search finds it through the derived tables
    assert [g['id'] for g in client.get(f'/api/games?player={white}&line=e4%20e5%20Bc4').json()['items']] == [game_id]
    assert client.get(f'/api/games?player={white}&endedBy=checkmate').json()['total'] == 1
    for table in ('game_move_tokens', 'game_positions', 'game_endings'):
        assert db_conn.execute(f'SELECT count(*) FROM {table} WHERE game_id = %s', (game_id,)).fetchone()[0] == 1
    assert mongo.game_moves.find_one({'_id': game_id})['original_pgn'] == text
    assert [g['id'] for g in client.get('/api/uploads').json()] == [game_id]
    # The same record again is a duplicate of the same id; another user gets their own copy
    again = upload(client, text)[0]
    assert (again['status'], again['game']['id']) == ('duplicate', game_id)
    account()
    other = upload(client, text)[0]
    assert other['status'] == 'added' and other['game']['id'] != game_id


def test_evaluations_go_to_game_analysis(client, account, mongo):
    account()
    [result] = upload(client, pgn(moves='1. e4 { [%eval 0.3] } e5 { [%eval 0.25] } 1/2-1/2'))
    assert result['game']['hasAnalysis'] is True
    doc = mongo.game_analysis.find_one({'_id': result['game']['id']})
    assert [e['cp'] for e in doc['evaluations']] == [30, 25]


def test_lichess_ids(client, account, db_conn):
    account()
    # A ready dataset game with its two participants (one transaction for the readiness trigger)
    with db_conn.transaction():
        db_conn.execute("INSERT INTO games (game_id, source, result, content_hash, analysis_available, import_state)"
                        " VALUES (%s, 'lichess', '1-0', repeat('a', 64), false, 'ready')", (DATASET_ID,))
        for color in ('white', 'black'):
            db_conn.execute("WITH p AS (INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s)"
                            " RETURNING player_id) INSERT INTO game_player (game_id, color, player_id)"
                            " SELECT %s, %s, player_id FROM p", (f'tst_li_{color}', f'tst_li_{color}', DATASET_ID, color))
    try:
        [stored] = upload(client, pgn(Site=f'https://lichess.org/{DATASET_ID}'))
        assert stored['status'] == 'duplicate' and 'Lichess' in stored['message']
        # A Lichess game not in the dataset is still stored as the user's upload
        [new] = upload(client, pgn(Site='https://lichess.org/tstLi999'))
        assert new['status'] == 'added' and new['game']['id'].startswith('UPL:')
        # A dataset row that is not ready does not count: the upload is stored
        db_conn.execute("UPDATE games SET import_state = 'failed' WHERE game_id = %s", (DATASET_ID,))
        assert upload(client, pgn(Site=f'https://lichess.org/{DATASET_ID}'))[0]['status'] == 'added'
    finally:
        db_conn.execute('DELETE FROM games WHERE game_id = %s', (DATASET_ID,))
        db_conn.execute("DELETE FROM players WHERE lichess_id IN ('tst_li_white', 'tst_li_black')")


def test_retry_resumes_with_the_same_id(client, account, db_conn, mongo):
    account()
    text = pgn(moves='1. d4 d5 1/2-1/2')
    game_id = upload(client, text)[0]['game']['id']
    # Simulate an attempt that stopped after the SQL rows: hidden, no MongoDB document or search rows
    db_conn.execute("UPDATE games SET import_state = 'failed' WHERE game_id = %s", (game_id,))
    mongo.game_moves.delete_one({'_id': game_id})
    for table in ('game_move_tokens', 'game_positions', 'game_endings'):
        db_conn.execute(f'DELETE FROM {table} WHERE game_id = %s', (game_id,))
    assert client.get('/api/uploads').json() == []
    [retry] = upload(client, text)
    assert (retry['status'], retry['game']['id']) == ('added', game_id)
    assert db_conn.execute('SELECT import_state FROM games WHERE game_id = %s', (game_id,)).fetchone()[0] == 'ready'


def test_simultaneous_identical_uploads_store_one_game(client, account):
    account()
    text = pgn(moves='1. c4 e5 1/2-1/2')
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: upload(client, text)[0], range(4)))
    assert sorted(r['status'] for r in results) == ['added', 'duplicate', 'duplicate', 'duplicate']
    assert len({r['game']['id'] for r in results}) == 1


@pytest.mark.parametrize('body', [
    {'pgn': ''}, {'pgn': 'x' * (2 * 1024 * 1024 + 1)}, {'pgn': pgn(), 'extra': 1},
    {'pgn': pgn() * 101}, {'pgn': 'not a game at all'}, {'pgn': pgn() + '\u0000'},
])
def test_upload_request_limits(client, account, body):
    account()
    response = client.post('/api/uploads', json=body)
    if body.get('pgn') == 'not a game at all':
        # python-chess reads it as a game without headers: reported per game, not as a bad request
        assert response.status_code in (200, 422)
        if response.status_code == 200:
            assert all(r['status'] == 'invalid' for r in response.json()['results'])
    else:
        assert response.status_code == 422


def test_edit_upload(client, account, db_conn):
    account()
    game_id = upload(client, pgn(moves=MATE, result='1-0'))[0]['game']['id']
    edited = client.patch(f'/api/games/{game_id}', json={'white': ' Carol ', 'playedAt': '2024-05-06T07:08:09Z'})
    assert edited.status_code == 200, edited.text
    assert (edited.json()['white'], edited.json()['playedAt']) == ('Carol', '2024-05-06T07:08:09Z')
    conflict = client.patch(f'/api/games/{game_id}', json={'result': '0-1'})
    assert conflict.status_code == 422 and 'checkmate' in conflict.json()['error']['message']
    assert client.patch(f'/api/games/{game_id}', json={'result': '1-0'}).status_code == 200
    for body in ({}, {'white': ''}, {'white': None}, {'result': None}, {'result': 'white'},
                 {'playedAt': '2024-05-06T07:08:09'}, {'playedAt': '2999-01-01T00:00:00Z'}, {'owner': 1}):
        assert client.patch(f'/api/games/{game_id}', json=body).status_code == 422, body
    # Clearing the date is allowed
    assert client.patch(f'/api/games/{game_id}', json={'playedAt': None}).json()['playedAt'] is None
    # Other users cannot edit; nobody edits a dataset game
    other = account()
    assert client.patch(f'/api/games/{game_id}', json={'white': 'Mallory'}).status_code == 403
    db_conn.execute("UPDATE users SET role = 'superuser' WHERE username = %s", (other,))
    assert client.patch(f'/api/games/{game_id}', json={'black': 'Checked'}).status_code == 200
    db_conn.execute("UPDATE games SET source = 'lichess' WHERE game_id = %s", (game_id,))
    try:
        assert client.patch(f'/api/games/{game_id}', json={'black': 'X'}).status_code == 403
    finally:
        db_conn.execute("UPDATE games SET source = 'upload' WHERE game_id = %s", (game_id,))
    assert client.patch('/api/games/nope', json={'black': 'X'}).status_code == 404


def test_delete_upload_everywhere(client, account, db_conn, mongo):
    account()
    game_id = upload(client, pgn(moves='1. e4 { [%eval 0.3] } c5 1/2-1/2'))[0]['game']['id']
    pid = client.post('/api/playlists', json={'name': 'Keep', 'gameId': game_id}).json()['id']
    players = [r[0] for r in db_conn.execute('SELECT player_id FROM game_player WHERE game_id = %s', (game_id,))]
    owner_cookie = dict(client.cookies)
    account()
    assert client.delete(f'/api/games/{game_id}').status_code == 403
    client.cookies.clear()
    client.cookies.update(owner_cookie)
    assert client.delete(f'/api/games/{game_id}').status_code == 204
    assert client.get(f'/api/games/{game_id}').status_code == 404
    assert client.delete(f'/api/games/{game_id}').status_code == 404
    assert client.get(f'/api/playlists/{pid}').json()['items'] == []  # playlist kept, entry gone
    assert mongo.game_moves.find_one({'_id': game_id}) is None and mongo.game_analysis.find_one({'_id': game_id}) is None
    assert db_conn.execute('SELECT count(*) FROM players WHERE player_id = ANY(%s)', (players,)).fetchone()[0] == 0
    for table in ('game_move_tokens', 'game_positions', 'game_endings', 'game_player'):
        assert db_conn.execute(f'SELECT count(*) FROM {table} WHERE game_id = %s', (game_id,)).fetchone()[0] == 0


def test_delete_finishes_after_an_interrupted_delete(client, account, db_conn, mongo):
    account()
    game_id = upload(client, pgn(moves='1. g3 g6 1/2-1/2'))[0]['game']['id']
    # An earlier delete hid the game and removed MongoDB documents but stopped before the SQL delete
    db_conn.execute("UPDATE games SET import_state = 'pending' WHERE game_id = %s", (game_id,))
    mongo.game_moves.delete_one({'_id': game_id})
    assert client.delete(f'/api/games/{game_id}').status_code == 204
    assert db_conn.execute('SELECT count(*) FROM games WHERE game_id = %s', (game_id,)).fetchone()[0] == 0


def knight_shuffle(plies: int) -> str:
    sans = ['Nf3', 'Nf6', 'Ng1', 'Ng8'] * (plies // 4 + 1)
    return ' '.join(f'{i // 2 + 1}. {san}' if i % 2 == 0 else san for i, san in enumerate(sans[:plies])) + ' 1/2-1/2'


def test_bad_input_is_reported_per_game(client, account):
    account()
    text = '\n'.join([
        pgn(moves='1. e4 { [%clk 99999999999999999999:00:00] } e5 1/2-1/2'),
        pgn(moves='1. e4 { [%eval #99999999999999999999] } e5 1/2-1/2'),
        pgn(moves=MATE.replace('1-0', '0-1'), result='0-1'),
        pgn(UTCDate='9999.12.31', UTCTime='00:00:00'),
        pgn(UTCDate='2025.13.40', UTCTime='00:00:00'),
        pgn(Termination='x' * 101),
        pgn(white='x' * 51),
        pgn(moves=knight_shuffle(2001)),
        pgn(moves=knight_shuffle(2000)),
    ])
    results = upload(client, text, dry=True)
    assert [r['status'] for r in results] == ['invalid'] * 8 + ['ok']
    assert results[2]['message'] == 'Result must be 1-0: the game ends in checkmate'
    assert results[4]['message'] == 'Invalid UTCDate or UTCTime'
    assert results[7]['message'] == 'More than 2000 plies'
    # Deeply nested variations cannot be read at all
    nested = pgn(moves='1. e4 ' + '(' * 5000 + 'e5' + ')' * 5000 + ' e5 1/2-1/2')
    assert client.post('/api/uploads', json={'pgn': nested, 'dryRun': True}).status_code == 422


def test_upload_date_falls_back_to_date_tag(client, account):
    account()
    text = '\n'.join([
        pgn(moves='1. e4 e5 1/2-1/2', Date='2024.03.05'),
        pgn(moves='1. d4 d5 1/2-1/2', Date='2024.03.05', Time='18:30:00'),
        pgn(moves='1. c4 c5 1/2-1/2', Date='2024.??.??'),
        pgn(moves='1. Nf3 Nf6 1/2-1/2', UTCDate='2025.01.02', Date='1999.01.01'),
        pgn(moves='1. g3 g6 1/2-1/2', Date='2024.02.30'),
        pgn(moves='1. b3 b6 1/2-1/2', Date='2024.03.05', Time='9:08'),
        pgn(moves='1. f4 f5 1/2-1/2', Date='2024-03-05'),
    ])
    results = upload(client, text)
    assert [r['status'] for r in results] == ['added'] * 7
    # An unreadable Date or Time fallback means no date or midnight, never a rejected game
    assert [r['game']['playedAt'] for r in results] == [
        '2024-03-05T00:00:00Z', '2024-03-05T18:30:00Z', None, '2025-01-02T00:00:00Z', None, '2024-03-05T00:00:00Z', None]
    for r in results:
        assert client.delete(f"/api/games/{r['game']['id']}").status_code == 204


def test_games_without_a_blank_line_between_them(client, account, mongo):
    account()
    first, second = pgn(moves='1. e4 e5 1/2-1/2'), pgn(moves='1. d4 d5 1/2-1/2')
    joined = first.rstrip('\n') + '\n' + second
    results = upload(client, joined)
    assert [r['status'] for r in results] == ['added', 'added']
    # Each record is stored on its own, identical to the properly spaced upload
    assert mongo.game_moves.find_one({'_id': results[0]['game']['id']})['original_pgn'] == first
    assert [r['status'] for r in upload(client, first + '\n' + second)] == ['duplicate', 'duplicate']


def test_a_failed_write_is_marked_and_resumed(client, account, db_conn, monkeypatch):
    from app import uploads
    account()
    text = pgn(moves='1. b3 e5 1/2-1/2')
    real = uploads.importer.ensure_document

    def broken(collection, document):
        raise RuntimeError('MongoDB unavailable')
    monkeypatch.setattr(uploads.importer, 'ensure_document', broken)
    [failed] = upload(client, text)
    assert failed['status'] == 'invalid' and 'server error' in failed['message']
    state = db_conn.execute("SELECT game_id, import_state FROM games g JOIN users u ON u.user_id = g.uploaded_by"
                            " WHERE u.username = %s", (client.get('/api/auth/me').json()['user']['username'],)
                            ).fetchone()
    assert state[1] == 'failed'
    # The pool connection came back clean: no advisory lock left behind
    assert db_conn.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'").fetchone()[0] == 0
    monkeypatch.setattr(uploads.importer, 'ensure_document', real)
    [retry] = upload(client, text)
    assert (retry['status'], retry['game']['id']) == ('added', state[0])


def test_delete_permissions(client, account, db_conn):
    account()
    game_id = upload(client, pgn(moves='1. a3 a6 1/2-1/2'))[0]['game']['id']
    db_conn.execute("UPDATE games SET import_state = 'failed' WHERE game_id = %s", (game_id,))
    other = account()
    assert client.delete(f'/api/games/{game_id}').status_code == 404  # hidden games are not revealed
    db_conn.execute("UPDATE games SET import_state = 'ready' WHERE game_id = %s", (game_id,))
    db_conn.execute("UPDATE users SET role = 'superuser' WHERE username = %s", (other,))
    assert client.delete(f'/api/games/{game_id}').status_code == 204
    assert db_conn.execute('SELECT count(*) FROM games WHERE game_id = %s', (game_id,)).fetchone()[0] == 0


def test_edit_rejects_unknown_names_and_ancient_dates(client, account):
    account()
    game_id = upload(client, pgn(moves='1. h3 h6 1/2-1/2'))[0]['game']['id']
    for body in ({'white': '?'}, {'black': ' - '}, {'white': 'x' * 51}, {'playedAt': '0001-01-01T00:00:00+14:00'}):
        assert client.patch(f'/api/games/{game_id}', json=body).status_code == 422, body


def test_tag_like_line_inside_a_comment_is_kept(client, account, mongo):
    account()
    text = pgn(moves='1. e4 { see\n[Note "x"]\nabove } e5 1/2-1/2')
    [result] = upload(client, text)
    assert mongo.game_moves.find_one({'_id': result['game']['id']})['original_pgn'] == text


def test_superuser_delete_of_a_dataset_game_refreshes_player_totals(client, account, db_conn):
    name = account()
    with db_conn.transaction():
        db_conn.execute("INSERT INTO games (game_id, source, result, content_hash, analysis_available, import_state)"
                        " VALUES ('tstLi002', 'lichess', '1-0', repeat('b', 64), false, 'ready')")
        for color in ('white', 'black'):
            db_conn.execute("WITH p AS (INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s)"
                            " RETURNING player_id) INSERT INTO game_player (game_id, color, player_id)"
                            " SELECT 'tstLi002', %s, player_id FROM p", (f'tst_lt_{color}', f'tst_lt_{color}', color))
    try:
        db_conn.execute('REFRESH MATERIALIZED VIEW v_player_totals')
        assert client.get('/api/players?prefix=tst_lt_').json()[0]['games'] == 1
        db_conn.execute("UPDATE users SET role = 'superuser' WHERE username = %s", (name,))
        assert client.delete('/api/games/tstLi002').status_code == 204
        # The refresh ran after the response
        assert client.get('/api/players?prefix=tst_lt_').json() == []
    finally:
        db_conn.execute("DELETE FROM games WHERE game_id = 'tstLi002'")
        db_conn.execute("DELETE FROM players WHERE lichess_id LIKE 'tst\\_lt\\_%'")
        db_conn.execute('REFRESH MATERIALIZED VIEW v_player_totals')
