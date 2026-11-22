from urllib.parse import quote

import chess
import psycopg
import pytest
from starlette.datastructures import QueryParams

from app import explorer
from app.db import Databases
from conftest import _settings
from test_uploads_db import account, mongo, pgn, upload  # noqa: F401  (fixtures)

import build_explorer  # noqa: E402  (database/importer, on sys.path through app.explorer)

LINES = ['', 'e4', 'e4 e5', 'e4 e5 Nf3', 'd4', 'd4 d5', 'Nf3', 'e4 c5']
FILTERS = [{}, {'timeClass': 'blitz'}, {'timeClass': 'bullet,rapid'}, {'ratingMin': '1500', 'ratingMax': '1700'},
           {'ratingMin': '1000', 'ratingMax': '1000'}, {'analysed': 'false'}, {'ratingMax': '1650', 'timeClass': 'blitz'}]
# Six knight round trips return to the start position before ply 25, so 13. d4 is first played after the
# plies the buckets hold
SHUFFLE = ' '.join(f'{i // 2 + 1}. {s}' if i % 2 == 0 else s
                   for i, s in enumerate(['Nf3', 'Nf6', 'Ng1', 'Ng8'] * 6 + ['d4', 'd5'])) + ' 1/2-1/2'


def key(line: str) -> str:
    board = chess.Board()
    for san in line.split():
        board.push_san(san)
    return ' '.join(board.fen(en_passant='legal').split()[:4])


def game(moves, result, tc=None, elo=None, white='Explorer White', black='Explorer Black'):
    extra = {'TimeControl': tc} if tc else {}
    if elo:
        extra.update(WhiteElo=elo[0], BlackElo=elo[1])
    return pgn(white=white, black=black, moves=moves, result=result, **extra)


@pytest.fixture
def dbs(test_dsn):
    databases = Databases(_settings(test_dsn))
    databases.open()
    yield databases
    databases.close()


@pytest.fixture
def built(test_dsn, mongo):  # noqa: F811
    def run(threshold=2):
        with psycopg.connect(test_dsn) as conn:
            return build_explorer.build(conn, mongo, threshold, log=lambda *_: None)
    yield run
    # Without head documents the explorer answers live and the hooks do nothing, as before a build
    mongo.explorer_buckets.delete_many({})


def assert_agree(dbs, lines=LINES):
    # Precomputed answers equal the live count for every position and filter
    precomputed = 0
    for line in lines:
        for f in FILTERS:
            q = explorer.parse(QueryParams(dict(f, fen=key(line))))
            with dbs.transaction() as conn:
                fast = explorer.tally(dbs, conn, q)
                slow = explorer.tally(dbs, conn, q, live=True)
            counted = [{m: v for m, v in r['tallies'].items() if v[0]} for r in (fast, slow)]
            assert (fast['scope'], counted[0], fast['top']) == (slow['scope'], counted[1], slow['top']), (line, f)
            precomputed += fast['precomputed']
    assert precomputed > 0


def snapshot(mongo, positions):  # noqa: F811
    # Bucket contents for the given positions, ignoring element order and empty documents
    out = {}
    for doc in mongo.explorer_buckets.find({'_id.p': {'$in': list(positions)}, '_id.b': {'$ne': 'head'}}):
        cells = sorted(repr(sorted(c.items())) for c in doc['cells'].values() if c['n'])
        sums = sorted(repr(sorted(c.items())) for c in doc['sums'].values() if c['n'])
        if cells:
            out[(doc['_id']['p'], doc['_id']['b'])] = (cells, sums)
    return out


def heads(mongo):  # noqa: F811
    return {d['_id']['p'] for d in mongo.explorer_buckets.find({'_id.b': 'head'})}


def test_build_needs_the_migration(test_dsn, mongo):  # noqa: F811
    with psycopg.connect(test_dsn) as conn, pytest.raises(build_explorer.BuildError, match='003'):
        build_explorer.build(conn, mongo, 2, target='explorer_missing', log=lambda *_: None)


def test_explorer_validates_parameters(client):
    for query, message in [('foo=1', 'Unknown parameter'), ('fen=xyz', 'fen'), ('ratingMin=2000&ratingMax=1000', 'ratingMin'),
                           ('timeClass=hyper', 'timeClass'), ('analysed=maybe', 'analysed'), ('fen=' + 'a' * 101, 'fen')]:
        response = client.get('/api/explorer?' + query)
        assert response.status_code == 422, query
        assert message in response.json()['error']['message'], query


def test_buckets_match_live_counts_through_upload_edit_and_delete(client, account, built, dbs, mongo):  # noqa: F811
    account()
    seeds = [game('1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1/2-1/2', '1/2-1/2', '300+0', (1500, 1500)),
             game('1. e4 e5 2. Nf3 Nf6 1-0', '1-0', '600+5', (1800, 1700)),
             game('1. d4 d5 2. c4 e6 0-1', '0-1'),
             game('1. d4 d5 2. Nf3 Nf6 1/2-1/2', '1/2-1/2', '60+0', (2000, 1000)),
             game('1. Nf3 d5 2. d4 Nf6 1-0', '1-0', '180+2', (1650, 1600))]
    seeded = [r['game']['id'] for r in upload(client, '\n'.join(seeds))]
    assert len(seeded) == len(seeds)
    built()
    assert {key(''), key('e4'), key('d4 d5')} <= heads(mongo)
    assert_agree(dbs)

    # Uploads add to the buckets, including a game reaching the start position after ply 21
    added = upload(client, '\n'.join([
        game('1. e4 e5 2. Nf3 Nc6 3. Bc4 1-0', '1-0', '300+3', (1600, 1650)),
        game('1. e4 c5 2. Nf3 0-1', '0-1', '60+0', (1200, 1250)),
        game(SHUFFLE, '1/2-1/2', '300+0', (1550, 1560))]))
    assert [r['status'] for r in added] == ['added'] * 3
    assert_agree(dbs)
    with dbs.transaction() as conn:
        live_start = explorer.tally(dbs, conn, explorer.parse(QueryParams({})), live=True)
    assert 'd2d4' in live_start['tallies'] and 'g1f3' in live_start['tallies']

    # A result edit moves the game between result counts
    edited = client.patch(f"/api/games/{added[0]['game']['id']}", json={'result': '0-1'})
    assert edited.status_code == 200, edited.text
    assert_agree(dbs)

    # Deletes remove the game once
    assert client.delete(f'/api/games/{seeded[1]}').status_code == 204
    assert client.delete(f"/api/games/{added[1]['game']['id']}").status_code == 204
    assert_agree(dbs)

    # Kept current, the buckets equal a fresh build of the same games
    kept = heads(mongo)
    before = snapshot(mongo, kept)
    built()
    assert snapshot(mongo, kept) == before


def test_rare_positions_are_counted_live(client, account, built, dbs, mongo):  # noqa: F811
    account()
    upload(client, '\n'.join([game('1. e4 e5 2. Ke2 Ke7 1/2-1/2', '1/2-1/2', '300+0', (1500, 1500)),
                              game('1. e4 e5 2. Ke2 Nc6 1-0', '1-0', '300+0', (1500, 1520))]))
    built(threshold=10 ** 6)  # only the all-games scope is precomputed
    q = explorer.parse(QueryParams({'fen': key('e4 e5 Ke2')}))
    with dbs.transaction() as conn:
        result = explorer.tally(dbs, conn, q)
    assert result['precomputed'] is False
    assert result['tallies'][None][0] >= 2 and {'e8e7', 'b8c6'} <= set(result['tallies'])
    body = client.get('/api/explorer?fen=' + quote(key('e4 e5 Ke2'))).json()
    assert body['opening'] is None and body['position']['games'] == result['tallies'][None][0]
    assert [m['san'] for m in body['moves']][:2] in (['Ke7', 'Nc6'], ['Nc6', 'Ke7'])
    assert all(set(m) == {'san', 'uci', 'games', 'white', 'draws', 'black', 'quality'} for m in body['moves'])
    assert len(body['topGames']) <= 8


def test_explorer_without_buckets_answers_live(client, account, mongo):  # noqa: F811
    account()
    mongo.explorer_buckets.delete_many({})
    upload(client, game('1. e4 e5 2. Qh5 Nc6 1-0', '1-0', '300+0', (1500, 1500)))
    body = client.get('/api/explorer').json()
    assert body['scopeGames'] >= 1 and body['position']['games'] == body['scopeGames']
    assert any(m['uci'] == 'e2e4' for m in body['moves'])


def test_upload_ratings_above_the_limit_are_rejected(client, account):  # noqa: F811
    account()
    result = upload(client, game('1. e4 d5 1/2-1/2', '1/2-1/2', '300+0', (4001, 1500)), dry=True)[0]
    assert (result['status'], result['message']) == ('invalid', 'WhiteElo must be at most 4000')


def test_stale_buckets_never_go_negative(client, account, built, mongo, monkeypatch):  # noqa: F811
    account()
    upload(client, '\n'.join([game('1. e4 e5 2. Nf3 1-0', '1-0', '300+0', (1500, 1500)),
                              game('1. e4 e5 2. d4 0-1', '0-1', '300+0', (1500, 1500))]))
    built()
    # A game made ready without a bucket update, as after a bulk import without a rebuild
    with monkeypatch.context() as m:
        m.setattr(explorer, 'record', lambda *a, **k: None)
        stale = upload(client, game('1. e4 e5 2. Bc4 1/2-1/2', '1/2-1/2', '60+0', (2100, 2100)))[0]['game']['id']
    assert client.delete(f'/api/games/{stale}').status_code == 204
    for doc in mongo.explorer_buckets.find({'_id.b': {'$ne': 'head'}}):
        for field in ('cells', 'sums'):
            assert all(c[k] >= 0 for c in doc[field].values() for k in 'nwdl'), doc['_id']
    body = client.get('/api/explorer?fen=' + quote(key('e4 e5'))).json()
    assert min(body['position'].values()) >= 0


# Count changes survive failures between the two databases (migration 014 explorer_pending, backend review H2)

def pending(test_dsn) -> int:
    with psycopg.connect(test_dsn) as conn:
        return conn.execute('SELECT count(*) FROM explorer_pending').fetchone()[0]


@pytest.fixture
def seeded(client, account, built, dbs, test_dsn):  # noqa: F811
    account()
    ids = [r['game']['id'] for r in upload(client, '\n'.join([
        game('1. e4 e5 2. Nf3 Nc6 1-0', '1-0', '300+0', (1500, 1500)),
        game('1. e4 e5 2. Nf3 Nf6 0-1', '0-1', '600+5', (1800, 1700)),
        game('1. d4 d5 2. c4 e6 1/2-1/2', '1/2-1/2', '60+0', (2000, 1900))]))]
    built()
    assert_agree(dbs)
    assert pending(test_dsn) == 0
    yield ids
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        conn.execute('DELETE FROM explorer_pending')


def test_delete_does_not_start_when_mongo_cannot_be_read(client, seeded, dbs, test_dsn, monkeypatch):
    # Before: the delete went through and the buckets kept the game for good
    from pymongo.errors import PyMongoError

    def broken(*_):
        raise PyMongoError('down')

    with monkeypatch.context() as m:
        m.setattr(explorer, '_heads', broken)
        refused = client.delete(f'/api/games/{seeded[0]}')
    assert refused.status_code == 503 and refused.json()['error']['code'] == 'unavailable'
    assert client.get(f'/api/games/{seeded[0]}').status_code == 200 and pending(test_dsn) == 0
    assert_agree(dbs)
    assert client.delete(f'/api/games/{seeded[0]}').status_code == 204
    assert_agree(dbs)


def test_interrupted_delete_then_reupload_counts_once(client, seeded, dbs, test_dsn, monkeypatch):
    # The process stops after the game is hidden and before MongoDB is touched; the same PGN is sent again.
    # Before: the game came back counted twice.
    original = '1. e4 e5 2. Nf3 Nf6 0-1'

    def stop(_db):
        raise RuntimeError('process stopped here')

    with monkeypatch.context() as m:
        m.setattr(explorer, 'drain', stop)
        with pytest.raises(RuntimeError):
            client.delete(f'/api/games/{seeded[1]}')
    assert pending(test_dsn) == 1  # the -1 is on record
    again = upload(client, game(original, '0-1', '600+5', (1800, 1700)))[0]
    assert (again['status'], again['game']['id']) == ('added', seeded[1])
    assert pending(test_dsn) == 0
    assert_agree(dbs)


def test_half_applied_change_is_finished_exactly(client, seeded, dbs, test_dsn, mongo, monkeypatch):  # noqa: F811
    # MongoDB fails after some buckets of an edit took their change. Before: those buckets stayed ahead of
    # the others and of SQL. Now the rest is applied on the next drain and no bucket takes it twice.
    from pymongo.errors import PyMongoError
    real = mongo.explorer_buckets.update_one
    calls = {'n': 0}

    class Flaky:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def update_one(self, *args, **kwargs):
            calls['n'] += 1
            if calls['n'] == 3:
                raise PyMongoError('connection lost')
            return real(*args, **kwargs)

    class FlakyDb:
        def __getattr__(self, name):
            return Flaky(mongo.explorer_buckets) if name == 'explorer_buckets' else getattr(mongo, name)

    with monkeypatch.context() as m:
        m.setattr(explorer, '_apply_operation',
                  lambda _mongo, op_id, updates, f=explorer._apply_operation: f(FlakyDb(), op_id, updates))
        edited = client.patch(f'/api/games/{seeded[0]}', json={'result': '0-1'})
    assert edited.status_code == 200 and edited.json()['result'] == '0-1'
    assert calls['n'] == 3 and pending(test_dsn) == 1
    # Applying it again, twice, lands on the right counts: buckets that already have it are skipped
    assert explorer.drain(dbs) == 1 and explorer.drain(dbs) == 0
    assert pending(test_dsn) == 0
    assert_agree(dbs)
    assert mongo.explorer_buckets.count_documents({'ops.0': {'$exists': True}}) == 0  # no markers left behind


def test_count_changes_apply_in_the_order_recorded(client, seeded, dbs, test_dsn, monkeypatch):
    # Nothing reaches MongoDB while it is down; an edit and a delete of the same game then apply in order
    with monkeypatch.context() as m:
        m.setattr(explorer, 'drain', lambda _db: 0)
        assert client.patch(f'/api/games/{seeded[2]}', json={'result': '1-0'}).status_code == 200
        assert client.delete(f'/api/games/{seeded[2]}').status_code == 204
    assert pending(test_dsn) == 2
    assert explorer.drain(dbs) == 2
    assert_agree(dbs)


def test_rebuild_clears_the_changes_it_covers(client, seeded, dbs, test_dsn, built, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(explorer, 'drain', lambda _db: 0)
        assert client.patch(f'/api/games/{seeded[0]}', json={'result': '1/2-1/2'}).status_code == 200
    assert pending(test_dsn) == 1
    built()  # counts the edited result from SQL
    assert pending(test_dsn) == 0
    assert_agree(dbs)
