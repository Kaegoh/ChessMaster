# Endgame types against the test databases: validator (migration 006), backfill, API
import hashlib
import os
import sys
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
import pytest
from pymongo import MongoClient
from pymongo.errors import WriteError

from app import endgames as api
from app.endgames import rules

import backfill_endgames as backfill  # database/importer, on the path through app.endgames

MONGO_URI = os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017')
MONGO_DB = os.environ.get('CHESSMASTER_TEST_MONGO_DB', 'chessmaster_backend_test')
PASSWORD = 'correct horse battery'

ROOK_1 = ('8/5k2/8/8/8/8/r3PK2/R7 w - - 0 1', 'a1a2')      # KRP v K after the capture
KRP_KR = ('3r4/5k2/8/8/8/8/4PK2/R7 w - - 0 1', 'a1a7')     # KRP v KR
KRPP_KRP = ('3r4/5kp1/8/8/8/8/3PPK2/R7 w - - 0 1', 'a1a7')  # KRPP v KRP
BLACK_PAWN = ('8/5k2/5p2/8/8/8/5K2/8 b - - 0 1', 'f6f5')    # KP v K, Black is the stronger side
MIDDLEGAME = ('r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3', 'f1b5')
# id: (start, last move, document version, PostgreSQL state)
GAMES = {
    'tstE01': (*KRP_KR, 2, 'ready'),
    'tstE02': (*KRPP_KRP, 2, 'ready'),
    'tstE03': (*KRP_KR, 2, 'ready'),
    'tstE04': (*KRPP_KRP, 2, 'ready'),
    'tstE05': (*KRP_KR, 2, 'ready'),
    'tstE06': (*BLACK_PAWN, 2, 'ready'),
    'tstE07': (*KRP_KR, 1, 'ready'),        # not upgraded yet: a rook endgame without a label
    'tstE08': (*MIDDLEGAME, 2, 'ready'),    # endgame: null
    'tstE09': (*KRPP_KRP, 2, 'pending'),    # labelled in MongoDB, hidden by PostgreSQL
}
ROOK = 'Rook endgame'
# Order of a family list: type, then game id
ROOK_READY = ['tstE01', 'tstE03', 'tstE05', 'tstE02', 'tstE04']


def document(game_id: str, fen: str, uci: str, version: int) -> dict:
    last = {'ply': 1, 'move_number': 1, 'color': 'white' if fen.split()[1] == 'w' else 'black',
            'san': uci, 'uci': uci, 'position_before': ' '.join(fen.split()[:4])}
    doc = {'_id': game_id, 'schema_version': version, 'content_hash': hashlib.sha256(game_id.encode()).hexdigest(),
           'initial_fen': fen, 'original_pgn': '*', 'moves': [last]}
    if version == 2:
        doc['endgame'] = rules.game_endgame(fen, last)
    return doc


def _cleanup(conn, mongo):
    conn.execute("DELETE FROM games WHERE game_id LIKE 'tstE%'")
    conn.execute("DELETE FROM players WHERE username IN ('tst_end_white', 'tst_end_black')")
    mongo.game_moves.delete_many({'_id': {'$regex': '^tstE'}})


@pytest.fixture(scope='module')
def mongo():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    yield client[MONGO_DB]
    client.close()


@pytest.fixture(scope='module')
def endgame_data(test_dsn, mongo):
    if 'endgame_family_type' not in {index['name'] for index in mongo.game_moves.list_indexes()}:
        pytest.skip('MongoDB migration 006 is not applied to the test database')
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        _cleanup(conn, mongo)
        with conn.transaction():
            players = {name: conn.execute(
                "INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s) RETURNING player_id",
                (name, name)).fetchone()[0] for name in ('tst_end_white', 'tst_end_black')}
            for number, (game_id, (_, _, _, state)) in enumerate(GAMES.items()):
                conn.execute(
                    'INSERT INTO games (game_id, source, result, termination, played_at, import_state, content_hash,'
                    " analysis_available) VALUES (%s, 'lichess', '1/2-1/2', 'Normal', %s, %s, %s, false)",
                    (game_id, datetime(2025, 1, 10 + number, tzinfo=timezone.utc), state,
                     hashlib.sha256(game_id.encode()).hexdigest()))
                for color, name in (('white', 'tst_end_white'), ('black', 'tst_end_black')):
                    conn.execute('INSERT INTO game_player (game_id, color, player_id, rating) VALUES (%s, %s, %s, 1500)',
                                 (game_id, color, players[name]))
        mongo.game_moves.insert_many([document(game_id, fen, uci, version)
                                      for game_id, (fen, uci, version, _) in GAMES.items()])
        yield mongo
        _cleanup(conn, mongo)


# Validator (migration 006): both versions are valid, nothing in between

def test_validator_accepts_both_versions(endgame_data):
    stored = {doc['_id']: doc for doc in endgame_data.game_moves.find({'_id': {'$regex': '^tstE'}})}
    assert stored['tstE07']['schema_version'] == 1 and 'endgame' not in stored['tstE07']
    assert stored['tstE08']['schema_version'] == 2 and stored['tstE08']['endgame'] is None
    assert stored['tstE01']['endgame'] == {'family': ROOK, 'type': 'KRP v KR', 'white': 'KRP', 'black': 'KR'}
    assert stored['tstE06']['endgame'] == {'family': 'Pawn endgame', 'type': 'KP v K', 'white': 'K', 'black': 'KP'}


def _variants() -> dict:
    v1 = document('tstEbad', *KRP_KR, 1)
    v2 = document('tstEbad', *KRP_KR, 2)
    label = v2['endgame']
    without = {key: value for key, value in v2.items() if key != 'endgame'}
    return {
        'version 1 with endgame': dict(v1, endgame=label),
        'version 1 with endgame null': dict(v1, endgame=None),
        'version 2 without endgame': without,
        'version 3': dict(v2, schema_version=3),
        'version as text': dict(v2, schema_version='2'),
        'family not in the list': dict(v2, endgame=dict(label, family='Rook ending')),
        'family missing': dict(v2, endgame={key: value for key, value in label.items() if key != 'family'}),
        'extra field in endgame': dict(v2, endgame=dict(label, moves=3)),
        'extra field in the document': dict(v2, endgame_family=ROOK),
        'type not two signatures': dict(v2, endgame=dict(label, type='rook ending')),
        'signature out of order': dict(v2, endgame=dict(label, white='KPR')),
        'endgame as text': dict(v2, endgame=ROOK),
        'moves not contiguous': dict(v2, moves=[dict(v2['moves'][0], ply=2)]),
    }


@pytest.mark.parametrize('case', list(_variants()))
def test_validator_rejects_malformed_documents(endgame_data, case):
    with pytest.raises(WriteError) as error:
        endgame_data.game_moves.insert_one(_variants()[case])
    assert error.value.code == 121  # DocumentValidationFailure
    assert endgame_data.game_moves.count_documents({'_id': 'tstEbad'}) == 0


def test_validator_checks_updates_too(endgame_data):
    moves = endgame_data.game_moves
    # Half an upgrade is refused either way round; the document stays as it was
    with pytest.raises(WriteError):
        moves.update_one({'_id': 'tstE07'}, {'$set': {'schema_version': 2}})
    with pytest.raises(WriteError):
        moves.update_one({'_id': 'tstE07'}, {'$set': {'endgame': None}})
    with pytest.raises(WriteError):
        moves.update_one({'_id': 'tstE01'}, {'$unset': {'endgame': ''}})
    assert moves.find_one({'_id': 'tstE07'})['schema_version'] == 1


# Backfill: upgrades version 1 only, in ranges, and can be repeated

@pytest.fixture
def pending(endgame_data):
    # Four version 1 documents, removed again afterwards. Two have the same material but bishops on like
    # and unlike squares, so they belong to different families
    docs = [document('tstEp1', *KRPP_KRP, 1), document('tstEp2', *MIDDLEGAME, 1),
            document('tstEp3', '2b5/5k2/8/8/8/8/4PK2/2B5 w - - 0 1', 'c1d2', 1),
            document('tstEp4', '2b5/5k2/8/8/8/8/4PK2/3B4 w - - 0 1', 'd1c2', 1)]
    empty = dict(document('tstEp5', *KRP_KR, 1), moves=[])
    endgame_data.game_moves.insert_many(docs + [empty])
    yield endgame_data.game_moves
    endgame_data.game_moves.delete_many({'_id': {'$regex': '^tstEp'}})


def test_backfill_is_resumable_and_idempotent(pending):
    def run(low, high, batch=2):
        return backfill.upgrade_range((MONGO_URI, MONGO_DB, low, high, batch))

    before = pending.find_one({'_id': 'tstE01'})
    # A first, partial run: two documents, then stopped
    assert run('tstEp1', 'tstEp3') == (2, 1)
    versions = {doc['_id']: doc['schema_version'] for doc in pending.find({'_id': {'$regex': '^tstEp'}})}
    assert versions == {'tstEp1': 2, 'tstEp2': 2, 'tstEp3': 1, 'tstEp4': 1, 'tstEp5': 1}
    # The next run continues with what is left and touches nothing already upgraded
    assert run('tstEp', 'tstEq') == (3, 2)
    assert run('tstEp', 'tstEq') == (0, 0)
    stored = {doc['_id']: doc for doc in pending.find({'_id': {'$regex': '^tstEp'}})}
    assert all(doc['schema_version'] == 2 for doc in stored.values())
    assert stored['tstEp1']['endgame'] == {'family': ROOK, 'type': 'KRPP v KRP', 'white': 'KRPP', 'black': 'KRP'}
    assert stored['tstEp2']['endgame'] is None
    assert stored['tstEp3']['endgame']['family'] == 'Opposite-coloured bishops'
    assert stored['tstEp4']['endgame']['family'] == 'Same-coloured bishops'
    assert stored['tstEp3']['endgame']['type'] == stored['tstEp4']['endgame']['type'] == 'KBP v KB'
    assert stored['tstEp5']['endgame'] is None  # a game without moves
    assert pending.find_one({'_id': 'tstE01'}) == before
    # Stored values equal recomputed ones
    assert backfill.audit_range((MONGO_URI, MONGO_DB, 'tstEp', 'tstEq')) == (5, [])


def test_backfill_state_counts_versions(pending):
    state = backfill.state(pending)
    assert state['version_1'] == pending.count_documents({'schema_version': 1}) >= 5
    assert state['version_1'] + state['version_2'] == state['documents']
    assert state['with_endgame'] + state['endgame_null'] == state['version_2']
    backfill.upgrade_range((MONGO_URI, MONGO_DB, 'tstEp', 'tstEq', 100))
    after = backfill.state(pending)
    assert after['version_1'] == state['version_1'] - 5 and after['with_endgame'] == state['with_endgame'] + 3


# API

def games_url(family: str, kind: str | None = None, limit: int | None = None, cursor: str | None = None) -> str:
    url = f'/api/endgames/games?family={quote(family)}'
    if kind is not None:
        url += f'&type={quote(kind)}'
    if limit is not None:
        url += f'&limit={limit}'
    return url + (f'&cursor={cursor}' if cursor else '')


def walk(client, family: str, kind: str | None, limit: int) -> list[str]:
    ids, cursor, first = [], None, True
    while True:
        body = client.get(games_url(family, kind, limit, cursor)).json()
        assert (body['total'] is not None) == first
        assert len(body['items']) <= limit
        first = False
        ids += [item['id'] for item in body['items']]
        cursor = body['nextCursor']
        if cursor is None:
            return ids


def test_families(client, endgame_data):
    response = client.get('/api/endgames')
    assert response.status_code == 200
    body = response.json()
    assert [item['family'] for item in body['families']] == list(rules.FAMILIES)
    families = {item['family']: item for item in body['families']}
    # The pending game counts: the counts come from MongoDB alone
    assert families[ROOK] == {'family': ROOK, 'games': 6, 'typeCount': 2, 'types': [
        {'type': 'KRP v KR', 'games': 3}, {'type': 'KRPP v KRP', 'games': 3}]}
    assert families['Pawn endgame']['types'] == [{'type': 'KP v K', 'games': 1}]
    assert families['Queen endgame'] == {'family': 'Queen endgame', 'games': 0, 'typeCount': 0, 'types': []}
    assert body['total'] == sum(item['games'] for item in body['families']) == 7
    # The version 1 document is reported as not labelled yet, not counted in any family
    assert body['unlabelled'] == endgame_data.game_moves.count_documents({'schema_version': 1}) >= 1
    assert client.get('/api/endgames?family=x').status_code == 422


def test_families_are_cached_for_a_short_time(client, endgame_data, monkeypatch):
    first = client.get('/api/endgames').json()
    endgame_data.game_moves.insert_one(document('tstEc1', *BLACK_PAWN, 2))
    try:
        assert client.get('/api/endgames').json() == first
        monkeypatch.setattr(api, 'CACHE_SECONDS', 0)
        assert client.get('/api/endgames').json()['total'] == first['total'] + 1
    finally:
        endgame_data.game_moves.delete_one({'_id': 'tstEc1'})


@pytest.mark.parametrize('limit', [1, 2, 3, 50])
def test_family_pages_are_stable(client, endgame_data, limit):
    assert walk(client, ROOK, None, limit) == ROOK_READY
    assert walk(client, ROOK, 'KRP v KR', limit) == ['tstE01', 'tstE03', 'tstE05']
    assert walk(client, ROOK, 'KRPP v KRP', limit) == ['tstE02', 'tstE04']


def test_first_page_shape_and_labels(client, endgame_data):
    body = client.get(games_url(ROOK, limit=2)).json()
    assert set(body) == {'items', 'total', 'nextCursor'}
    assert body['total'] == 6 and body['nextCursor']
    first = body['items'][0]
    assert first['id'] == 'tstE01' and first['endgame'] == {'family': ROOK, 'type': 'KRP v KR'}
    assert (first['white'], first['finalFen'], first['lastMove']) == ('tst_end_white', '3r4/R4k2/8/8/8/8/4PK2/8', 'a1a7')
    # The card is the one GET /api/games gives for the same game
    listed = {item['id']: item for item in client.get('/api/games?limit=50').json()['items']}
    assert listed['tstE01'] == first
    assert client.get(games_url(ROOK, 'KRPP v KRP')).json()['total'] == 3
    black = client.get(games_url('Pawn endgame')).json()['items']
    assert [(item['id'], item['endgame']['type']) for item in black] == [('tstE06', 'KP v K')]


def test_summaries_carry_the_label_and_tolerate_version_1(client, endgame_data):
    listed = {item['id']: item for item in client.get('/api/games?limit=50').json()['items']}
    assert listed['tstE02']['endgame'] == {'family': ROOK, 'type': 'KRPP v KRP'}
    assert listed['tstE08']['endgame'] is None
    # Version 1: the same final position as tstE01, no label, everything else as usual
    old = listed['tstE07']
    assert old['endgame'] is None and old['finalFen'] == listed['tstE01']['finalFen'] and old['moveCount'] == 1
    assert 'tstE07' not in walk(client, ROOK, None, 50)
    detail = client.get('/api/games/tstE01').json()
    assert detail['endgame'] == {'family': ROOK, 'type': 'KRP v KR'} and detail['moves'] == ['a1a7']
    assert client.get('/api/games/tstE07').json()['endgame'] is None
    assert client.get('/api/games/tstE08').json()['endgame'] is None


def test_empty_lists(client, endgame_data):
    for url in (games_url('Queen endgame'), games_url(ROOK, 'KRPPP v KRPP'), games_url('Pawn endgame', 'KRP v KR')):
        assert client.get(url).json() == {'items': [], 'total': 0, 'nextCursor': None}


@pytest.mark.parametrize('query', [
    '', 'family=', 'family=Rook', 'family=rook%20endgame', 'type=KRP%20v%20KR',
    'family=Rook%20endgame&type=rook', 'family=Rook%20endgame&type=KRP%20vs%20KR',
    'family=Rook%20endgame&type=KPR%20v%20KR', 'family=Rook%20endgame&type=K' + 'P' * 40 + '%20v%20K',
    'family=Rook%20endgame&limit=0', 'family=Rook%20endgame&limit=51', 'family=Rook%20endgame&limit=x',
    'family=Rook%20endgame&cursor=abc', 'family=Rook%20endgame&sort=newest',
    'family=Rook%20endgame&family=Pawn%20endgame', 'family=Rook%20endgame&player=tst_end_white',
])
def test_invalid_requests(client, endgame_data, query):
    response = client.get(f'/api/endgames/games?{query}')
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == 'validation'


def test_cursor_belongs_to_one_list(client, endgame_data):
    cursor = client.get(games_url(ROOK, limit=1)).json()['nextCursor']
    assert client.get(games_url(ROOK, limit=1, cursor=cursor)).status_code == 200
    for url in (games_url('Pawn endgame', limit=1, cursor=cursor), games_url(ROOK, 'KRP v KR', 1, cursor)):
        response = client.get(url)
        assert response.status_code == 422 and 'cursor' in response.json()['error']['message']


def test_page_survives_a_deleted_cursor_game(client, endgame_data):
    # The game a cursor points at disappears between two pages: the next page still starts after it
    endgame_data.game_moves.insert_one(document('tstE01x', *KRP_KR, 2))
    cursor = api._encode(ROOK, None, 'KRP v KR', 'tstE01x')
    endgame_data.game_moves.delete_one({'_id': 'tstE01x'})
    body = client.get(games_url(ROOK, limit=2, cursor=cursor)).json()
    assert [item['id'] for item in body['items']] == ['tstE03', 'tstE05'] and body['total'] is None


def test_missing_index_is_unavailable(client, endgame_data, monkeypatch):
    # A database without migration 006: a clear 503, not a scan of every game
    monkeypatch.setattr(api, 'INDEX', 'no_such_index')
    monkeypatch.setattr(api, 'CACHE_SECONDS', 0)
    for url in ('/api/endgames', games_url(ROOK)):
        response = client.get(url)
        assert response.status_code == 503 and response.json()['error']['code'] == 'unavailable'


def test_upload_writes_version_2(client, endgame_data, make_username, db_conn):
    name = make_username()
    assert client.post('/api/auth/register', json={'username': name, 'password': PASSWORD}).status_code == 201
    text = ('[Event "Study"]\n[White "Tst End Up"]\n[Black "Tst End Down"]\n[Result "1/2-1/2"]\n[SetUp "1"]\n'
            '[FEN "8/8/8/8/8/4k3/4p3/4K2R w - - 0 1"]\n\n1. Rh3+ Kd4 2. Rh2 1/2-1/2\n\n'
            '[Event "Study"]\n[White "Tst End Up"]\n[Black "Tst End Down"]\n[Result "*"]\n\n1. e4 e5 *\n')
    ids = []
    try:
        results = client.post('/api/uploads', json={'pgn': text, 'dryRun': False}).json()['results']
        assert [result['status'] for result in results] == ['added', 'added'], results
        ids = [result['game']['id'] for result in results]
        ending, opening = (endgame_data.game_moves.find_one({'_id': game_id}) for game_id in ids)
        assert ending['schema_version'] == opening['schema_version'] == 2
        assert ending['endgame'] == {'family': 'Pieces v pawns', 'type': 'KR v KP', 'white': 'KR', 'black': 'KP'}
        assert opening['endgame'] is None
        listed = client.get(games_url('Pieces v pawns', 'KR v KP')).json()
        assert [item['id'] for item in listed['items']] == [ids[0]] and listed['items'][0]['isMine'] is True
        assert client.get(f'/api/games/{ids[0]}').json()['endgame'] == {'family': 'Pieces v pawns', 'type': 'KR v KP'}
        # Deleting the game removes it from the list with its document
        assert client.delete(f'/api/games/{ids[0]}').status_code == 204
        assert client.get(games_url('Pieces v pawns', 'KR v KP')).json()['items'] == []
    finally:
        client.post('/api/auth/logout')
        ids = [row[0] for row in db_conn.execute(
            'SELECT g.game_id FROM games g JOIN users u ON u.user_id = g.uploaded_by WHERE u.username = %s', (name,))]
        players = [row[0] for row in db_conn.execute(
            "SELECT gp.player_id FROM game_player gp JOIN players p USING (player_id)"
            " WHERE gp.game_id = ANY(%s) AND p.source = 'upload'", (ids,))]
        db_conn.execute('DELETE FROM games WHERE game_id = ANY(%s)', (ids,))
        db_conn.execute('DELETE FROM players WHERE player_id = ANY(%s)', (players,))
        endgame_data.game_moves.delete_many({'_id': {'$in': ids}})
