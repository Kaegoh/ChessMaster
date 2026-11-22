from urllib.parse import quote

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError, WriteError

from app import explorer
from test_analysis_db import Ref
from test_explorer_db import game, key
from test_games_db import MONGO_DB, MONGO_URI, RUY_24, moves_doc
from test_uploads_db import account, mongo, upload  # noqa: F401  (fixtures)

import build_move_quality  # noqa: E402  (database/importer, on sys.path through app.explorer)

# The move_quality pipeline (app/analysis.py move_quality_pipeline, run by build_move_quality.build) against
# small games whose figures are worked out here: win chances by hand where the comments give them, and by
# `Ref`, the plain Python restatement of the definitions in test_analysis_db.

# Win chance for White at the scores used below: +15 -> 51.38, +115 -> 60.43, -100 -> 40.91, -35 -> 46.78,
# +215 -> 68.82
E4_E5_NF3 = key('e4 e5 Nf3')
# (id, moves, evaluations); None = no game_analysis document
GAMES = [
    # e4 keeps +15 (0 lost); e5 lets White go to +115: Black loses 60.43 - 51.38 = 9.05, an inaccuracy;
    # Nf3 keeps it; Nc6 takes the score back to +15, which costs Black nothing
    ('tstQ01', ['e4', 'e5', 'Nf3', 'Nc6'], [{'ply': 1, 'cp': 15}, {'ply': 2, 'cp': 115}, {'ply': 3, 'cp': 115},
                                            {'ply': 4, 'cp': 15}]),
    # Another move order to the position after 1. e4 e5 2. Nf3. Nf3 first: +15 -> -35 costs White
    # 51.38 - 46.78 = 4.60 (no judgement); Nc6 lets White go from +15 to +215: Black loses 68.82 - 51.38 = 17.44,
    # a blunder
    ('tstQ02', ['Nf3', 'e5', 'e4', 'Nc6'], [{'ply': 1, 'cp': -35}, {'ply': 2, 'cp': -35}, {'ply': 3, 'cp': 15},
                                            {'ply': 4, 'cp': 215}]),
    # e4 judged a mistake here: +15 -> -100 costs White 51.38 - 40.91 = 10.47 and 115 centipawns
    ('tstQ03', ['e4', 'e5'], [{'ply': 1, 'cp': -100}, {'ply': 2, 'cp': -100}]),
    # Ply 1 has no evaluation: e4 cannot be judged, and neither can c5, whose previous ply is missing
    ('tstQ04', ['e4', 'c5'], [{'ply': 2, 'cp': 500}]),
    # No engine analysis at all
    ('tstQ05', ['e4', 'e5'], None),
    # 24 plies with evaluations for plies 20 to 23: ply 20 follows a gap, ply 21 (d4) is the last one inside
    # the depth, plies 22 and 23 are judged moves beyond it
    ('tstQ07', RUY_24, [{'ply': 20, 'cp': 15}, {'ply': 21, 'cp': -100}, {'ply': 22, 'cp': 300}, {'ply': 23, 'cp': -300}]),
    # Knights out and back: the start position comes again at ply 5 and Nf3 is played from it twice. The first
    # time costs 10.47 (a mistake), the second nothing; the game counts once, with the first
    ('tstQ08', ['Nf3', 'Nf6', 'Ng1', 'Ng8', 'Nf3', 'Nf6'], [{'ply': n, 'cp': -100} for n in range(1, 7)]),
]
EVALS = {gid: evaluations for gid, _, evaluations in GAMES}
# An analysis document whose game has no game_moves document
ORPHAN = 'tstQ06'


def analysis_doc(game_id, evaluations, content_hash='0' * 64):
    return {'_id': game_id, 'schema_version': 1, 'content_hash': content_hash, 'source': 'pgn',
            'score_perspective': 'white', 'evaluations': evaluations}


def clear(mongo):  # noqa: F811
    mongo.game_moves.delete_many({'_id': {'$regex': '^tstQ'}})
    mongo.game_analysis.delete_many({'_id': {'$regex': '^tstQ'}})
    mongo.move_quality.delete_many({})


@pytest.fixture
def quality_db(test_dsn):
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    db = client[MONGO_DB]
    clear(db)
    if db.game_analysis.estimated_document_count():
        pytest.skip('Test database holds other analysed games; the averages would not be isolated')
    for gid, sans, evaluations in GAMES:
        db.game_moves.insert_one(moves_doc(gid, sans))
        if evaluations:
            db.game_analysis.insert_one(analysis_doc(gid, evaluations))
    db.game_analysis.insert_one(analysis_doc(ORPHAN, [{'ply': 1, 'cp': 15}, {'ply': 2, 'cp': 900}]))
    yield db
    clear(db)
    client.close()


def build(db, min_games, **options):
    return build_move_quality.build(db, min_games, log=lambda *_: None, **options)


def stored(db):
    return {(d['_id']['p'], d['_id']['m']): d for d in db.move_quality.find()}


def test_groups_by_position_and_move_across_games(quality_db):
    summary = build(quality_db, 2)
    rows = stored(quality_db)
    q1, q2, q3 = (Ref.moves(EVALS[g], 4) for g in ('tstQ01', 'tstQ02', 'tstQ03'))
    q8 = Ref.moves(EVALS['tstQ08'], 6)
    # Four (position, move) pairs were played in two analysed games each; everything else in one
    assert set(rows) == {(key(''), 'e2e4'), (key(''), 'g1f3'), (key('e4'), 'e7e5'), (E4_E5_NF3, 'b8c6')}
    assert summary['documents'] == 4 and summary['positions'] == 3 and summary['stale_removed'] == 0

    # 1. e4: tstQ01 (nothing lost) and tstQ03 (10.47, a mistake). tstQ04 played it without an evaluation at
    # ply 1 and tstQ05 without any analysis: neither counts
    e4 = rows[(key(''), 'e2e4')]
    assert (e4['san'], e4['games'], e4['inaccuracies'], e4['mistakes'], e4['blunders']) == ('e4', 2, 0, 1, 0)
    assert e4['avg_loss'] == pytest.approx((q1[1][0] + q3[1][0]) / 2, abs=0.0051)
    assert e4['avg_loss'] == pytest.approx(5.24, abs=0.0051)
    assert e4['avg_cp_loss'] == 57.5  # (0 + 115) / 2

    # 1... e5: an inaccuracy in tstQ01 (9.05), free in tstQ03
    e5 = rows[(key('e4'), 'e7e5')]
    assert (e5['games'], e5['inaccuracies'], e5['mistakes'], e5['blunders']) == (2, 1, 0, 0)
    assert e5['avg_loss'] == pytest.approx(q1[2][0] / 2, abs=0.0051)
    assert e5['avg_loss'] == pytest.approx(4.53, abs=0.0051)
    assert e5['avg_cp_loss'] == 50.0

    # 1. Nf3: tstQ02 (4.60) and tstQ08, whose first Nf3 from the start position (10.47) counts and whose
    # second (nothing lost) does not: three occurrences, two games
    nf3 = rows[(key(''), 'g1f3')]
    assert (nf3['san'], nf3['games'], nf3['inaccuracies'], nf3['mistakes'], nf3['blunders']) == ('Nf3', 2, 0, 1, 0)
    assert nf3['avg_loss'] == pytest.approx((q2[1][0] + q8[1][0]) / 2, abs=0.0051)
    assert nf3['avg_loss'] == pytest.approx(7.54, abs=0.0051)
    assert nf3['avg_cp_loss'] == 82.5  # (50 + 115) / 2
    assert len({d['built_at'] for d in rows.values()}) == 1


def test_transpositions_count_together(quality_db):
    # tstQ01 reaches the position by 1. e4 e5 2. Nf3 and tstQ02 by 1. Nf3 e5 2. e4; both then play Nc6
    build(quality_db, 2)
    nc6 = stored(quality_db)[(E4_E5_NF3, 'b8c6')]
    q2 = Ref.moves(EVALS['tstQ02'], 4)
    assert (nc6['san'], nc6['games'], nc6['inaccuracies'], nc6['mistakes'], nc6['blunders']) == ('Nc6', 2, 0, 0, 1)
    # tstQ01's Nc6 improved Black's score: it lost nothing, and does not pull the average below zero
    assert Ref.moves(EVALS['tstQ01'], 4)[4][0] < 0
    assert nc6['avg_loss'] == pytest.approx(q2[4][0] / 2, abs=0.0051)
    assert nc6['avg_loss'] == pytest.approx(8.72, abs=0.0051)
    assert nc6['avg_cp_loss'] == 100.0  # (0 + 200) / 2


def test_threshold(quality_db):
    assert build(quality_db, 3)['documents'] == 0
    assert build(quality_db, 2)['documents'] == 4
    everything = build(quality_db, 1)
    rows = stored(quality_db)
    assert everything['documents'] == len(rows) > 4 and all(d['games'] >= 1 for d in rows.values())
    # Moves played in one analysed game appear only now
    assert rows[(key('Nf3'), 'e7e5')]['games'] == 1 and rows[(key('Nf3'), 'g8f6')]['games'] == 1


def test_missing_evaluations_missing_analysis_and_orphans_are_left_out(quality_db):
    build(quality_db, 1)
    rows = stored(quality_db)
    # tstQ04's c5 follows a ply without an evaluation; its e4 has none itself
    assert (key('e4'), 'c7c5') not in rows
    assert rows[(key(''), 'e2e4')]['games'] == 2
    # tstQ05 has no analysis: 1... e5 is still two games. The orphan analysis (tstQ06) adds nothing anywhere
    assert rows[(key('e4'), 'e7e5')]['games'] == 2
    assert sum(d['games'] for d in rows.values() if d['_id']['p'] == key('')) == 4


def test_plies_beyond_the_depth_are_excluded(quality_db):
    build(quality_db, 1)
    rows = stored(quality_db)
    before = {m['ply']: (m['position_before'], m['uci']) for m in moves_doc('x', RUY_24)['moves']}
    ref = Ref.moves(EVALS['tstQ07'], 24)
    assert sorted(ref) == [21, 22, 23]  # ply 20 follows a gap
    # Ply 21 (11. d4) is the last move counted: +15 -> -100 costs White 10.47
    d4 = rows[before[21]]
    assert (d4['san'], d4['games'], d4['mistakes']) == ('d4', 1, 1)
    assert d4['avg_loss'] == pytest.approx(ref[21][0], abs=0.0051)
    assert before[20] not in rows and before[22] not in rows and before[23] not in rows
    # A shallower depth drops it too
    build(quality_db, 1, plies=20)
    assert before[21] not in stored(quality_db)


def test_rebuild_replaces_and_removes_stale_documents(quality_db):
    first = build(quality_db, 1)
    old = stored(quality_db)
    # tstQ03 loses its analysis, as when the game is deleted: 1. e4 falls to one game with nothing lost
    quality_db.game_analysis.delete_one({'_id': 'tstQ03'})
    second = build(quality_db, 2)
    rows = stored(quality_db)
    assert set(rows) == {(key(''), 'g1f3'), (E4_E5_NF3, 'b8c6')}
    assert second['stale_removed'] == first['documents'] - 2 and second['documents'] == 2
    stamps = {d['built_at'] for d in rows.values()}
    assert len(stamps) == 1 and stamps.pop() > old[(key(''), 'g1f3')]['built_at']
    # Kept rows are replaced, not merged with the old ones
    third = build(quality_db, 1)
    e4 = stored(quality_db)[(key(''), 'e2e4')]
    assert third['stale_removed'] == 0 and (e4['games'], e4['mistakes'], e4['avg_loss'], e4['avg_cp_loss']) == (1, 0, 0, 0)


def test_build_needs_the_migration(quality_db):
    with pytest.raises(build_move_quality.BuildError, match='005'):
        build(quality_db, 1, target='move_quality_missing')
    assert 'move_quality_missing' not in quality_db.list_collection_names()


def test_validator_rejects_other_shapes(quality_db):
    build(quality_db, 2)
    good = quality_db.move_quality.find_one()
    for change in ({'extra': 1}, {'games': 0}, {'avg_loss': -1}, {'avg_loss': 101}, {'blunders': 3},
                   {'_id': {'p': good['_id']['p'], 'm': 'e9e4'}}, {'_id': {'p': good['_id']['p'], 'm': 'a2a3', 'x': 1}}):
        with pytest.raises(WriteError):
            quality_db.move_quality.insert_one({**good, '_id': {'p': 'x', 'm': 'a2a3'}, **change})
    with pytest.raises(WriteError):
        quality_db.move_quality.insert_one({k: v for k, v in good.items() if k != 'built_at'} | {'_id': {'p': 'x', 'm': 'a2a3'}})


# The explorer response

@pytest.fixture
def explored(client, account, mongo):  # noqa: F811
    # Three uploaded games with engine scores: two play 1. e4 (one a 10.47-point mistake by the scores given),
    # one plays 1. d4
    account()
    mongo.move_quality.delete_many({})
    results = upload(client, '\n'.join([game('1. e4 e5 2. Nf3 1-0', '1-0'), game('1. e4 c5 2. Nc3 0-1', '0-1'),
                                        game('1. d4 d5 2. c4 1/2-1/2', '1/2-1/2')]))
    ids = [r['game']['id'] for r in results]
    assert len(ids) == 3
    scores = [[15, 15, 15], [-100, -100, -100], [15, 15, 15]]
    for gid, cps in zip(ids, scores):
        content_hash = mongo.game_moves.find_one({'_id': gid}, {'content_hash': 1})['content_hash']
        mongo.game_analysis.insert_one(analysis_doc(gid, [{'ply': n, 'cp': cp} for n, cp in enumerate(cps, start=1)],
                                                    content_hash))
    build_move_quality.build(mongo, 1, log=lambda *_: None)
    yield ids
    mongo.move_quality.delete_many({})


def moves_of(client, line=''):
    response = client.get('/api/explorer' + (f'?fen={quote(key(line))}' if line else ''))
    assert response.status_code == 200, response.text
    return {m['uci']: m for m in response.json()['moves']}, response


def test_explorer_quality_present_and_null(client, explored, monkeypatch):
    monkeypatch.setattr(explorer, 'QUALITY_MIN_GAMES', 2)
    moves, response = moves_of(client)
    assert all(set(m) == {'san', 'uci', 'games', 'white', 'draws', 'black', 'quality'} for m in moves.values())
    # Two analysed games played 1. e4: (0 + 10.47) / 2 and (0 + 115) / 2
    assert moves['e2e4']['quality'] == {'games': 2, 'avgLoss': 5.2, 'avgCpLoss': 57.5, 'inaccuracies': 0,
                                        'mistakes': 1, 'blunders': 0}
    # One analysed game played 1. d4: stored (the builder ran with 1), but under the display minimum
    assert moves['d2d4']['games'] >= 1 and moves['d2d4']['quality'] is None
    assert float(response.headers['Server-Timing'].split('mongo;dur=')[1].split(',')[0]) > 0
    # The quality covers all analysed games whatever the filters say
    filtered = client.get('/api/explorer?analysed=false').json()
    assert {m['uci']: m['quality'] for m in filtered['moves']}.get('e2e4', moves['e2e4']['quality']) == moves['e2e4']['quality']


def test_explorer_display_minimum(client, explored):
    # Two games are under the default minimum of ten
    assert explorer.QUALITY_MIN_GAMES == 10
    moves, _ = moves_of(client)
    assert moves and all(m['quality'] is None for m in moves.values())


def test_explorer_without_the_collection_or_with_it_empty(client, explored, mongo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explorer, 'QUALITY_MIN_GAMES', 1)
    with_quality, _ = moves_of(client)
    assert with_quality['e2e4']['quality'] is not None
    plain = {uci: {k: v for k, v in m.items() if k != 'quality'} for uci, m in with_quality.items()}
    # A database without migration 005
    monkeypatch.setattr(explorer, 'MOVE_QUALITY', 'move_quality_missing')
    missing, _ = moves_of(client)
    assert all(m['quality'] is None for m in missing.values())
    assert {uci: {k: v for k, v in m.items() if k != 'quality'} for uci, m in missing.items()} == plain
    assert 'move_quality_missing' not in mongo.list_collection_names()
    # Applied but not built
    monkeypatch.setattr(explorer, 'MOVE_QUALITY', 'move_quality')
    mongo.move_quality.delete_many({})
    empty, _ = moves_of(client)
    assert set(empty) == set(with_quality) and all(m['quality'] is None for m in empty.values())


def test_explorer_survives_a_failed_quality_read():
    class Broken:
        def __getitem__(self, name):
            return self

        def find(self, *args, **kwargs):
            raise PyMongoError('down')

    assert explorer.move_quality(Broken(), key(''), {None: [2, 1, 0, 1], 'e2e4': [2, 1, 0, 1]}) == {}
    # Nothing listed: no read at all
    assert explorer.move_quality(None, key(''), {None: [0, 0, 0, 0]}) == {}


def test_deleting_a_game_leaves_stale_quality_without_errors(client, explored, monkeypatch):
    monkeypatch.setattr(explorer, 'QUALITY_MIN_GAMES', 1)
    assert client.delete(f'/api/games/{explored[2]}').status_code == 204  # the only 1. d4 game
    assert client.delete(f'/api/games/{explored[1]}').status_code == 204
    moves, _ = moves_of(client)
    # 1. d4 is no longer listed; 1. e4 keeps the average of the last build until the builder runs again
    assert 'd2d4' not in moves and moves['e2e4']['games'] == 1 and moves['e2e4']['quality']['games'] == 2
    after_e4, _ = moves_of(client, 'e4')
    assert set(after_e4) == {'e7e5'} and after_e4['e7e5']['quality']['games'] == 1
