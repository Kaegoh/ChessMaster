import hashlib
import math

import psycopg
import pytest
from pymongo import MongoClient

from app import analysis
from test_games_db import MONGO_DB, MONGO_URI, _cleanup, at, moves_doc

# The pipelines of app/analysis.py against small games whose figures are worked out here independently:
# `Ref` below is a plain Python restatement of the documented definitions, and the judgement labels,
# counts and clock seconds are also written out by hand.

OPEN_8 = ['e4', 'e5', 'Nf3', 'Nc6', 'Bc4', 'Nf6', 'Ng5', 'd5']
# (id, white, black, result, state, analysed, TimeControl header, moves, clocks in ms, evaluations)
GAMES = [
    # Thresholds, a gap at ply 4, a mate score, clamping beyond 1000 and a 1 s increment
    ('tstA01', 'tst_ana', 'tst_bea', '0-1', 'ready', True, '60+1', OPEN_8,
     [60000, 58000, 55000, None, 4000, 20000, 4500, 30000],
     [{'ply': 1, 'cp': 15}, {'ply': 2, 'cp': 115}, {'ply': 3, 'cp': -200}, {'ply': 5, 'cp': 0},
      {'ply': 6, 'mate': -2}, {'ply': 7, 'cp': -1500}, {'ply': 8, 'cp': -900}]),
    # Clocks without engine analysis
    ('tstA02', 'tst_cyd', 'tst_bea', '1-0', 'ready', False, '180+0', ['d4', 'd5', 'c4', 'e6'],
     [180000, 179000, 170000, 17000], None),
    # Neither clocks nor analysis, and no PGN headers at all
    ('tstA03', 'tst_ana', 'tst_bea', '*', 'ready', False, None, ['e4', 'c5'], None, None),
    # Clocks under a time control that is not base+increment
    ('tstA04', 'tst_ana', 'tst_bea', '1/2-1/2', 'ready', False, '-', ['e4', 'c5'], [5000, 4000], None),
    # tst_ana as Black, evaluations stored out of order: White's blunder must not be counted against her
    ('tstA05', 'tst_bea', 'tst_ana', '1-0', 'ready', True, None, ['d4', 'd5', 'c4', 'e6'], None,
     [{'ply': 4, 'cp': 100}, {'ply': 2, 'cp': 320}, {'ply': 1, 'cp': 300}, {'ply': 3, 'cp': -300}]),
    ('tstA06', 'tst_ana', 'tst_bea', '1-0', 'pending', True, '60+0', ['e4'], [60000], [{'ply': 1, 'cp': 20}]),
]


class Ref:
    # The definitions, restated without MongoDB
    @staticmethod
    def score(e):
        # (clamped centipawns, White's win percent) of one stored evaluation
        if e.get('mate') is not None:
            return (1000, 100.0) if e['mate'] > 0 else (-1000, 0.0)
        cp = max(-1000, min(1000, e['cp']))
        return cp, 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)

    @classmethod
    def moves(cls, evaluations, plies):
        # {ply: (win loss, centipawn loss, accuracy)} for every ply that can be judged
        scores = {0: (15, cls.score({'cp': 15})[1])}
        scores.update({e['ply']: cls.score(e) for e in evaluations})
        out = {}
        for ply in range(1, plies + 1):
            if ply in scores and ply - 1 in scores:
                sign = 1 if ply % 2 else -1
                loss = sign * (scores[ply - 1][1] - scores[ply][1])
                cp_loss = max(0, sign * (scores[ply - 1][0] - scores[ply][0]))
                accuracy = max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * max(0, loss)) - 3.1669))
                out[ply] = (loss, cp_loss, accuracy)
        return out

    @staticmethod
    def judgement(loss):
        return 'blunder' if loss >= 15 else 'mistake' if loss >= 10 else 'inaccuracy' if loss >= 5 else None


def mean(values):
    return sum(values) / len(values)


@pytest.fixture(scope='module')
def analysis_data(test_dsn):
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    mongo = client[MONGO_DB]
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        _cleanup(conn, mongo, [])
        with conn.transaction():
            players = {name: conn.execute(
                "INSERT INTO players (source, lichess_id, username) VALUES ('lichess', %s, %s) RETURNING player_id",
                (name, name)).fetchone()[0] for name in ('tst_ana', 'tst_bea', 'tst_cyd', 'tst_dee')}
            row = conn.execute("INSERT INTO time_control (notation, base_seconds, increment_seconds)"
                               " VALUES ('60+1', 60, 1) ON CONFLICT (notation) DO NOTHING"
                               ' RETURNING time_control_id').fetchone()
            created = [row[0]] if row else []
            bullet = conn.execute("SELECT time_control_id FROM time_control WHERE notation = '60+1'").fetchone()[0]
            for day, (gid, white, black, result, state, analysed, tc, *_rest) in enumerate(GAMES, start=1):
                conn.execute(
                    'INSERT INTO games (game_id, source, result, termination, played_at, time_control_id,'
                    " import_state, content_hash, analysis_available) VALUES (%s, 'lichess', %s, 'Normal', %s, %s,"
                    ' %s, %s, %s)', (gid, result, at(day), bullet if tc == '60+1' else None, state,
                                     hashlib.sha256(gid.encode()).hexdigest(), analysed))
                for color, name in (('white', white), ('black', black)):
                    conn.execute('INSERT INTO game_player (game_id, color, player_id, rating) VALUES (%s, %s, %s, 1500)',
                                 (gid, color, players[name]))
        for gid, _w, _b, _r, _s, _a, tc, sans, clocks, evaluations in GAMES:
            doc = moves_doc(gid, sans)
            if tc is not None:
                doc['source_headers'] = {'TimeControl': tc}
            for move, clock in zip(doc['moves'], clocks or []):
                move['clock_ms'] = clock
            mongo.game_moves.insert_one(doc)
            if evaluations:
                mongo.game_analysis.insert_one({
                    '_id': gid, 'schema_version': 1, 'content_hash': doc['content_hash'], 'source': 'pgn',
                    'score_perspective': 'white', 'evaluations': evaluations})
        yield {'mongo': mongo}
        _cleanup(conn, mongo, created)
    client.close()


def get(client, game_id):
    response = client.get(f'/api/games/{game_id}/analysis')
    assert response.status_code == 200, response.text
    return response.json()


def test_win_percent_matches_the_lichess_curve():
    assert analysis.win_percent(0) == 50
    assert analysis.win_percent(100) == pytest.approx(59.1, abs=0.05)
    assert analysis.win_percent(-300) == pytest.approx(24.9, abs=0.05)
    assert analysis.win_percent(5000) == analysis.win_percent(1000) == pytest.approx(97.5, abs=0.05)


def test_judgements_per_ply(client, analysis_data):
    body = get(client, 'tstA01')
    assert [p['ply'] for p in body['plies']] == list(range(1, 9))
    assert [p['colour'] for p in body['plies']] == ['white', 'black'] * 4
    # Ply 2: 51.4% -> 60.4% for White costs Black 9.1 points; ply 3: 60.4% -> 32.4% costs White 28.1.
    # Ply 4 has no evaluation and ply 5 follows the gap: neither is judged
    assert [p['judgement'] for p in body['plies']] == [None, 'inaccuracy', 'blunder', None, None, None, None, None]
    ref = Ref.moves(GAMES[0][9], 8)
    assert sorted(ref) == [1, 2, 3, 6, 7, 8]
    for p in body['plies']:
        if p['ply'] in ref:
            assert p['winLoss'] == pytest.approx(max(0, ref[p['ply']][0]), abs=0.051)
            assert p['judgement'] == Ref.judgement(ref[p['ply']][0])
        else:
            assert p['winLoss'] is None and p['judgement'] is None
    assert body['plies'][1]['winLoss'] == 9.1 and body['plies'][2]['winLoss'] == 28.1
    # Ply 6 is a mate score for Black, the side that moved: nothing lost
    assert body['plies'][5]['winLoss'] == 0


def test_side_summaries(client, analysis_data):
    body = get(client, 'tstA01')
    ref = Ref.moves(GAMES[0][9], 8)
    assert body['hasEvaluations'] is True and body['hasClocks'] is True
    for colour, plies in (('white', [1, 3, 7]), ('black', [2, 6, 8])):
        q = body[colour]['quality']
        assert q['judgedMoves'] == 3
        assert q['accuracy'] == pytest.approx(mean([ref[p][2] for p in plies]), abs=0.051)
        assert q['acpl'] == pytest.approx(mean([ref[p][1] for p in plies]), abs=0.051)
    # White: 0, 315 (115 -> -200) and 0 (mate for Black is -1000, as is -1500 clamped): 105
    assert body['white']['quality']['acpl'] == 105.0
    # Black: 100 (15 -> 115), 0 (0 -> mate for Black), 100 (-1000 -> -900): 66.7
    assert body['black']['quality']['acpl'] == 66.7
    assert (body['white']['quality']['inaccuracies'], body['white']['quality']['mistakes'],
            body['white']['quality']['blunders']) == (0, 0, 1)
    assert (body['black']['quality']['inaccuracies'], body['black']['quality']['mistakes'],
            body['black']['quality']['blunders']) == (1, 0, 0)


def test_critical_moments(client, analysis_data):
    # tstA01: White's 28.1-point blunder at ply 3, then Black's 9.1-point inaccuracy at ply 2. Nothing else
    # reaches 5 points, so there are two, not three
    body = get(client, 'tstA01')
    assert body['criticalMoments'] == [
        {'ply': 3, 'san': 'Nf3', 'colour': 'white', 'judgement': 'blunder', 'winLoss': 28.1,
         'before': {'cp': 115}, 'after': {'cp': -200}},
        {'ply': 2, 'san': 'e5', 'colour': 'black', 'judgement': 'inaccuracy', 'winLoss': 9.1,
         'before': {'cp': 15}, 'after': {'cp': 115}},
    ]
    # tstA05: the two blunders, largest first; plies 1 and 2 lost nothing worth a judgement
    body = get(client, 'tstA05')
    assert [(m['ply'], m['colour'], m['judgement'], m['before'], m['after']) for m in body['criticalMoments']] == [
        (3, 'white', 'blunder', {'cp': 320}, {'cp': -300}),
        (4, 'black', 'blunder', {'cp': -300}, {'cp': 100}),
    ]
    ref = Ref.moves(GAMES[4][9], 4)
    assert [m['winLoss'] for m in body['criticalMoments']] == [round(ref[3][0], 1), round(ref[4][0], 1)]
    assert get(client, 'tstA02')['criticalMoments'] == [] and get(client, 'tstA03')['criticalMoments'] == []


def test_critical_moments_keep_three_and_break_ties_by_ply(client, analysis_data):
    # Four equal 400-centipawn swings and a mate: the mate swing is largest, then the earliest equal ones
    mongo = analysis_data['mongo']
    saved = mongo.game_analysis.find_one({'_id': 'tstA01'})
    mongo.game_analysis.replace_one({'_id': 'tstA01'}, dict(saved, evaluations=[
        {'ply': 1, 'cp': -185}, {'ply': 2, 'cp': 15}, {'ply': 3, 'cp': -185}, {'ply': 4, 'cp': 15},
        {'ply': 5, 'cp': -185}, {'ply': 6, 'mate': 3}, {'ply': 7, 'mate': 2}]))
    try:
        moments = get(client, 'tstA01')['criticalMoments']
        assert [m['ply'] for m in moments] == [6, 1, 2]
        assert moments[0]['before'] == {'cp': -185} and moments[0]['after'] == {'mate': 3}
        assert moments[1]['before'] == {'cp': 15} and moments[1]['winLoss'] == moments[2]['winLoss']
    finally:
        mongo.game_analysis.replace_one({'_id': 'tstA01'}, saved)


def test_loss_block_is_reusable(analysis_data):
    # move_loss_stages on its own, over game_analysis: every judged move of both colours, without game_moves
    stages = [{'$match': {'_id': 'tstA05'}}, {'$unwind': '$evaluations'},
              *analysis.move_loss_stages(evaluation='$evaluations', ply='$evaluations.ply', partition_by='$_id',
                                         white_moved={'$eq': [{'$mod': ['$evaluations.ply', 2]}, 1]}),
              {'$sort': {'ply_no': 1}}]
    rows = list(analysis_data['mongo'].game_analysis.aggregate(stages))
    ref = Ref.moves(GAMES[4][9], 4)
    assert [r['ply_no'] for r in rows] == [1, 2, 3, 4]
    for r in rows:
        assert r['loss'] == pytest.approx(ref[r['ply_no']][0]) and r['cp_loss'] == ref[r['ply_no']][1]
        assert r['judgement'] == Ref.judgement(ref[r['ply_no']][0])


def test_mistake_threshold(client, analysis_data):
    # 15 -> -100: 51.4% to 40.9%, a drop of 10.5 points
    mongo = analysis_data['mongo']
    saved = mongo.game_analysis.find_one({'_id': 'tstA05'})
    mongo.game_analysis.replace_one({'_id': 'tstA05'}, dict(saved, evaluations=[{'ply': 1, 'cp': -100}]))
    try:
        body = get(client, 'tstA05')
        assert body['plies'][0]['judgement'] == 'mistake' and body['plies'][0]['winLoss'] == 10.5
        assert body['white']['quality'] == {'accuracy': pytest.approx(62.3, abs=0.2), 'acpl': 115.0,
                                            'inaccuracies': 0, 'mistakes': 1, 'blunders': 0, 'judgedMoves': 1}
        assert body['black']['quality'] is None
    finally:
        mongo.game_analysis.replace_one({'_id': 'tstA05'}, saved)


def test_clock_seconds_with_increment(client, analysis_data):
    body = get(client, 'tstA01')
    assert body['timeControl'] == {'baseSeconds': 60, 'incrementSeconds': 1}
    # White: 60 - 60 = 0 (first move, no increment); 60 + 1 - 55 = 6; 55 + 1 - 4 = 52; 4 + 1 - 4.5 = 0.5
    # Black: 60 - 58 = 2; no clock at ply 4; ply 6 follows it; 20 + 1 - 30 is negative, so 0
    assert [p['seconds'] for p in body['plies']] == [0, 2, 6, None, 52, None, 0.5, 0]
    assert body['white']['clock'] == {
        'avgMoveSeconds': 14.6, 'longestThink': {'ply': 5, 'san': 'Bc4', 'seconds': 52},
        # Only ply 7 was played with under 6 s (10% of 60 s) on the clock
        'timeTroubleMoves': 1, 'timedMoves': 4}
    assert body['black']['clock'] == {
        'avgMoveSeconds': 1.0, 'longestThink': {'ply': 2, 'san': 'e5', 'seconds': 2},
        'timeTroubleMoves': 0, 'timedMoves': 2}


def test_clocks_without_analysis(client, analysis_data):
    body = get(client, 'tstA02')
    assert body['hasEvaluations'] is False and body['hasClocks'] is True
    assert body['white']['quality'] is None and body['black']['quality'] is None
    assert [p['seconds'] for p in body['plies']] == [0, 1, 10, 162]
    assert all(p['judgement'] is None and p['winLoss'] is None for p in body['plies'])
    assert body['black']['clock']['longestThink'] == {'ply': 4, 'san': 'e6', 'seconds': 162}
    # Black's clock before ply 4 was 179 s of 180 s: not time trouble, although 17 s were left after it
    assert body['black']['clock']['timeTroubleMoves'] == 0


@pytest.mark.parametrize('game_id', ['tstA03', 'tstA04'])
def test_no_analysis_and_no_usable_clocks_is_an_empty_result(client, analysis_data, game_id):
    body = get(client, game_id)
    empty = {'quality': None, 'clock': None}
    assert body == {
        'gameId': game_id, 'hasEvaluations': False, 'hasClocks': False, 'timeControl': None,
        'white': empty, 'black': empty, 'criticalMoments': [],
        'plies': [{'ply': 1, 'colour': 'white', 'judgement': None, 'winLoss': None, 'seconds': None},
                  {'ply': 2, 'colour': 'black', 'judgement': None, 'winLoss': None, 'seconds': None}]}


def test_start_position_is_not_assumed_for_a_custom_start(client, analysis_data):
    mongo = analysis_data['mongo']
    fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 3 5'
    mongo.game_moves.update_one({'_id': 'tstA01'}, {'$set': {'initial_fen': fen}})
    try:
        body = get(client, 'tstA01')
        assert body['plies'][0]['winLoss'] is None and body['white']['quality']['judgedMoves'] == 2
    finally:
        mongo.game_moves.update_one({'_id': 'tstA01'}, {'$set': {'initial_fen': moves_doc('x', [])['initial_fen']}})


def test_mate_zero_is_no_evaluation(client, analysis_data):
    mongo = analysis_data['mongo']
    saved = mongo.game_analysis.find_one({'_id': 'tstA05'})
    mongo.game_analysis.replace_one({'_id': 'tstA05'}, dict(saved, evaluations=[
        {'ply': 1, 'cp': 15}, {'ply': 2, 'mate': 0}, {'ply': 3, 'cp': 15}]))
    try:
        body = get(client, 'tstA05')
        assert [p['winLoss'] for p in body['plies']] == [0, None, None, None]
    finally:
        mongo.game_analysis.replace_one({'_id': 'tstA05'}, saved)


@pytest.mark.parametrize('game_id', ['tstA06', 'tstNONE', 'x' * 65])
def test_game_analysis_hides_missing_and_pending(client, analysis_data, game_id):
    response = client.get(f'/api/games/{game_id}/analysis')
    assert response.status_code == 404 and response.json()['error']['code'] == 'not_found'


def test_game_analysis_reports_mongo_time(client, analysis_data):
    timing = client.get('/api/games/tstA01/analysis').headers['Server-Timing']
    mongo_ms = float(timing.split('mongo;dur=')[1].split(',')[0])
    assert mongo_ms > 0


def test_player_analysis(client, analysis_data):
    response = client.get('/api/players/tst_ana/analysis')
    assert response.status_code == 200, response.text
    body = response.json()
    # tstA06 is pending; tstA01 (White) and tstA05 (Black) are the analysed games
    assert (body['username'], body['totalGames'], body['analysedGames']) == ('tst_ana', 4, 2)
    assert body['limited'] is False and body['gamesLimit'] == analysis.PLAYER_GAMES_MAX
    one, five = Ref.moves(GAMES[0][9], 8), Ref.moves(GAMES[4][9], 4)
    mine = {'tstA01': [one[p] for p in (1, 3, 7)], 'tstA05': [five[p] for p in (2, 4)]}
    accuracy = {g: mean([m[2] for m in moves]) for g, moves in mine.items()}
    acpl = {g: mean([m[1] for m in moves]) for g, moves in mine.items()}

    # Oldest first, each with PostgreSQL's facts and MongoDB's figures
    assert [g['gameId'] for g in body['series']] == ['tstA01', 'tstA05']
    first, second = body['series']
    assert (first['colour'], first['outcome'], first['result'], first['opponent'], first['timeClass']) == (
        'white', 'lost', '0-1', 'tst_bea', 'bullet')
    assert (second['colour'], second['outcome'], second['timeClass'], second['moves']) == ('black', 'lost', None, 2)
    assert first['playedAt'] == '2025-01-01T12:00:00Z'
    for g in body['series']:
        assert g['accuracy'] == pytest.approx(accuracy[g['gameId']], abs=0.051)
        assert g['acpl'] == pytest.approx(acpl[g['gameId']], abs=0.051)
    # Her blunder as White in tstA01; as Black in tstA05 the 34-point drop at ply 4. White's blunder at ply 3
    # of tstA05 is her opponent's
    assert (first['inaccuracies'], first['mistakes'], first['blunders']) == (0, 0, 1)
    assert (second['inaccuracies'], second['mistakes'], second['blunders']) == (0, 0, 1)

    # Every game counts once in the overall figures
    overall = body['overall']
    assert (overall['games'], overall['moves'], overall['blunders'], overall['mistakes']) == (2, 5, 1.0, 0.0)
    assert overall['accuracy'] == pytest.approx(mean(list(accuracy.values())), abs=0.051)
    assert overall['acpl'] == pytest.approx(mean(list(acpl.values())), abs=0.051)
    assert body['byColour']['white']['games'] == 1 and body['byColour']['black']['games'] == 1
    assert body['byColour']['black']['acpl'] == pytest.approx(acpl['tstA05'], abs=0.051) == 210.0
    assert [(c['timeClass'], c['games']) for c in body['byTimeClass']] == [(None, 1), ('bullet', 1)]

    # Moves by win chance lost: 3 under 2 points, none in 2 to 15, 2 blunders
    assert [(b['label'], b['moves']) for b in body['quality']] == [
        ('best', 3), ('good', 0), ('inaccuracy', 0), ('mistake', 0), ('blunder', 2)]
    phases = {p['phase']: p for p in body['byPhase']}
    assert (phases['opening']['moves'], phases['opening']['blunders']) == (5, 2)
    assert phases['opening']['acpl'] == pytest.approx(mean([m[1] for moves in mine.values() for m in moves]), abs=0.051)
    assert phases['middlegame'] == {'phase': 'middlegame', 'moves': 0, 'accuracy': None, 'acpl': None, 'blunders': 0}
    # Neither game has the ten judged moves a best or worst game needs
    assert body['best'] is None and body['worst'] is None


def test_player_best_and_worst_game(client, analysis_data, monkeypatch):
    monkeypatch.setattr(analysis, 'EXTREME_MIN_MOVES', 2)
    body = client.get('/api/players/tst_ana/analysis').json()
    by_accuracy = sorted(body['series'], key=lambda g: g['accuracy'])
    assert body['worst'] == by_accuracy[0] and body['best'] == by_accuracy[-1]
    assert body['best']['gameId'] != body['worst']['gameId']


def test_player_analysis_reads_the_newest_games_only(client, analysis_data, monkeypatch):
    monkeypatch.setattr(analysis, 'PLAYER_GAMES_MAX', 1)
    body = client.get('/api/players/tst_ana/analysis').json()
    assert body['limited'] is True and body['analysedGames'] == 2
    assert [g['gameId'] for g in body['series']] == ['tstA05'] and body['overall']['games'] == 1


def test_player_without_analysed_games(client, analysis_data):
    body = client.get('/api/players/tst_cyd/analysis').json()
    empty = {'games': 0, 'moves': 0, 'accuracy': None, 'acpl': None, 'inaccuracies': None, 'mistakes': None,
             'blunders': None}
    assert body == {
        'username': 'tst_cyd', 'totalGames': 1, 'analysedGames': 0, 'gamesLimit': analysis.PLAYER_GAMES_MAX,
        'limited': False, 'overall': empty, 'byColour': {'white': empty, 'black': empty}, 'byTimeClass': [],
        'quality': [{'label': label, 'from': low, 'moves': 0} for label, low in
                    zip(['best', 'good', 'inaccuracy', 'mistake', 'blunder'], [0, 2, 5, 10, 15])],
        'byPhase': [{'phase': phase, 'moves': 0, 'accuracy': None, 'acpl': None, 'blunders': 0}
                    for phase in ('opening', 'middlegame', 'endgame')],
        'best': None, 'worst': None, 'series': []}


def test_analysed_game_without_its_document_is_left_out(client, analysis_data):
    mongo = analysis_data['mongo']
    saved = mongo.game_analysis.find_one_and_delete({'_id': 'tstA05'})
    try:
        body = client.get('/api/players/tst_ana/analysis').json()
        assert body['analysedGames'] == 2 and [g['gameId'] for g in body['series']] == ['tstA01']
    finally:
        mongo.game_analysis.insert_one(saved)


@pytest.mark.parametrize('name', ['tst_nobody', 'tst_dee', 'bad name', 'x' * 31])
def test_player_analysis_unknown_player(client, analysis_data, name):
    # tst_dee exists but has no games, like the player page
    response = client.get(f'/api/players/{name}/analysis')
    assert response.status_code == 404 and response.json()['error']['code'] == 'not_found'
