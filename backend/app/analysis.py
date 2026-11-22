"""Move-quality and clock analytics, computed inside MongoDB with aggregation pipelines.

Three pipelines:
  game_pipeline(game_id)   one game: per-ply judgement, win-chance loss and time spent, a summary per side and
                           the three biggest win-chance swings ("critical moments")
  player_pipeline(games)   one player: accuracy, ACPL, error counts, move-quality distribution and game phases
                           over many analysed games
  move_quality_pipeline()  every analysed game: what each opening move costs on average, grouped by position
                           and move and written to the collection move_quality with $merge (the explorer's
                           "average cost" column; run by database/importer/build_move_quality.py)
All are built around move_loss_stages(), the reusable block that turns "one document per ply with an engine
score" into "what did this move cost the side that made it". Any other aggregation over per-ply documents
(for example losses grouped by position and move) can start from the same block.

Python only builds the pipelines and renames the result fields; every number is produced by MongoDB.

Definitions (Lichess's, so the numbers can be defended):
  Win chance from centipawns   winPercent = 50 + 50 * (2 / (1 + exp(-0.00368208 * cp)) - 1), cp clamped to +-1000
      lila: modules/analyse/src/main/WinPercent.scala; https://lichess.org/page/accuracy
  Judgements                   the mover's win chance drops by >= 5 (inaccuracy), >= 10 (mistake) or >= 15
                               (blunder) percentage points: Lichess's 0.1 / 0.2 / 0.3 on its -1..1 scale
      lila: modules/analyse/src/main/Advice.scala
  Accuracy of one move         103.1668 * exp(-0.04354 * loss) - 3.1669, clamped to 0..100
      lila: modules/analyse/src/main/AccuracyPercent.scala
  Average centipawn loss       mean of max(0, centipawn drop for the mover), scores clamped to +-1000
  Start position               +15 centipawns (Lichess's initial evaluation)

Ours, stated plainly:
  A forced mate counts as +-1000 centipawns and as a 100% / 0% win chance. `mate: 0` carries no side, so it is
  treated as no evaluation.
  A game's accuracy is the plain mean of its moves' accuracies. Lichess blends a volatility-weighted mean with
  a harmonic mean, so its figure for the same game differs by a few points.
  "Previous evaluation" means the evaluation of exactly the ply before (ply 1 uses the start position, and only
  when the game starts from the standard position). A ply without an evaluation, or whose previous ply has
  none, gets no judgement and is left out of every average. Scores are never carried across a gap.
  Time spent on a move = the same player's previous clock + increment - the clock after the move. A player's
  first move is measured from the base time, without the increment (Lichess adds none before it). Negative
  results (lag compensation) count as 0. Unknown when a clock or the time control is missing.
  Time trouble: a move made with under 10% of the base time on the clock before it.
  Game phases (per-player view): opening = plies 1 to 20, middlegame = 21 to 60, endgame = 61 onward.
  Average cost of a move (move_quality): the mean, over the analysed games that played the move from the
  position, of max(0, win-chance loss). A game counts once per position and move (its first occurrence), as in
  the explorer's game counts.
"""
import math
from datetime import datetime

from .chess_rules import STANDARD_START
from .db import Databases
from .timing import timed

CP_LIMIT = 1000
WIN_K = 0.00368208
START_CP = 15
INACCURACY, MISTAKE, BLUNDER = 5, 10, 15
TROUBLE_SHARE = 0.1
OPENING_PLIES, MIDDLEGAME_PLIES = 20, 60
CRITICAL_MOMENTS = 3
# Best and worst game need at least this many judged moves, so a five-move miniature is not the "best game"
EXTREME_MIN_MOVES = 10
# Upper edges of the move-quality buckets, in win-chance points lost: [0,2) best, [2,5) good, then the judgements
QUALITY_BOUNDS = [0, 2, INACCURACY, MISTAKE, BLUNDER, 101]
QUALITY_LABELS = ['best', 'good', 'inaccuracy', 'mistake', 'blunder']
# Newest analysed games read for one player. In the 1M dataset no player has more than 21 analysed games;
# the pipeline over 1,000 games takes about 0.3 s
PLAYER_GAMES_MAX = 1000
TIME_CONTROL = r'^(\d{1,6})\+(\d{1,5})$'


def win_percent(cp: float) -> float:
    # The same formula as _win_expr, for the constant start position
    cp = max(-CP_LIMIT, min(CP_LIMIT, cp))
    return 50 + 50 * (2 / (1 + math.exp(-WIN_K * cp)) - 1)


START_WIN = win_percent(START_CP)


def _win_expr(cp):
    return {'$add': [50, {'$multiply': [50, {'$subtract': [
        {'$divide': [2, {'$add': [1, {'$exp': {'$multiply': [-WIN_K, cp]}}]}]}, 1]}]}]}


def _score_fields(ev: str) -> dict:
    # From one evaluation {cp} or {mate}: `cp` clamped to +-1000 (mate = +-1000) and `wp`, White's win chance
    mate, cp = f'{ev}.mate', f'{ev}.cp'
    clamped = {'$max': [-CP_LIMIT, {'$min': [CP_LIMIT, cp]}]}
    return {
        'cp': {'$switch': {'branches': [
            {'case': {'$gt': [mate, 0]}, 'then': CP_LIMIT},
            {'case': {'$lt': [{'$ifNull': [mate, 0]}, 0]}, 'then': -CP_LIMIT},
            {'case': {'$isNumber': cp}, 'then': clamped},
        ], 'default': None}},
        'wp': {'$switch': {'branches': [
            {'case': {'$gt': [mate, 0]}, 'then': 100},
            {'case': {'$lt': [{'$ifNull': [mate, 0]}, 0]}, 'then': 0},
            {'case': {'$isNumber': cp}, 'then': _win_expr(clamped)},
        ], 'default': None}},
    }


def _quality_fields(sign) -> dict:
    # What the move cost the side that made it. `sign` is +1 for White and -1 for Black, because scores are
    # stored from White's side. Null whenever this ply or the one before has no evaluation.
    known = {'$and': [{'$isNumber': '$wp'}, {'$isNumber': '$prev_wp'}]}
    loss = {'$multiply': [sign, {'$subtract': ['$prev_wp', '$wp']}]}
    return {
        'loss': {'$cond': [known, loss, None]},
        'cp_loss': {'$cond': [known, {'$max': [0, {'$multiply': [sign, {'$subtract': ['$prev_cp', '$cp']}]}]}, None]},
        'accuracy': {'$cond': [known, {'$max': [0, {'$min': [100, {'$subtract': [
            {'$multiply': [103.1668, {'$exp': {'$multiply': [-0.04354, {'$max': [0, loss]}]}}]}, 3.1669]}]}]}, None]},
    }


JUDGEMENT = {'$switch': {'branches': [
    {'case': {'$not': [{'$isNumber': '$loss'}]}, 'then': None},
    {'case': {'$gte': ['$loss', BLUNDER]}, 'then': 'blunder'},
    {'case': {'$gte': ['$loss', MISTAKE]}, 'then': 'mistake'},
    {'case': {'$gte': ['$loss', INACCURACY]}, 'then': 'inaccuracy'},
], 'default': None}}


def move_loss_stages(*, evaluation: str, ply: str, partition_by, white_moved, standard_start=True) -> list[dict]:
    """The reusable core: per-move win-chance loss, centipawn loss, accuracy and judgement.

    Input: one document per ply (a ply without an engine score may be present or absent).
      evaluation      path of that ply's stored score, {cp} or {mate}, e.g. '$evaluations'
      ply             path of the ply number, e.g. '$evaluations.ply'
      partition_by    expression identifying the game, e.g. '$_id'
      white_moved     boolean expression: White made this move
      standard_start  boolean expression: the game starts from the standard position, so ply 1 can be
                      compared with the +15 start evaluation
    Adds to every document: ply_no; cp and wp (this ply's score, clamped centipawns and White's win chance);
    score and prev_score (the stored scores as {cp} or {mate}); prev_cp and prev_wp (the ply before, null when
    that ply has no score); loss (win-chance points the mover lost, negative when the score moved their way),
    cp_loss, accuracy and judgement, all null when the move cannot be judged.
    """
    first = {'$and': [standard_start, {'$eq': ['$ply_no', 1]}]}
    # The window's previous document is the previous ply only when no ply is missing in between
    adjacent = {'$eq': ['$prev_ply', {'$subtract': ['$ply_no', 1]}]}

    def previous(field: str, start):
        return {'$cond': [first, start, {'$cond': [adjacent, field, None]}]}

    return [
        # This ply's score as clamped centipawns and as White's win chance; `score` keeps it as stored
        {'$set': {'ply_no': ply, **_score_fields(evaluation)}},
        {'$set': {'score': {'$switch': {'branches': [
            {'case': {'$not': [{'$isNumber': '$cp'}]}, 'then': None},
            {'case': {'$isNumber': f'{evaluation}.mate'}, 'then': {'mate': f'{evaluation}.mate'}},
        ], 'default': {'cp': f'{evaluation}.cp'}}}}},
        # Window over the game in ply order: $shift brings the previous document's score beside this one
        {'$setWindowFields': {'partitionBy': partition_by, 'sortBy': {'ply_no': 1}, 'output': {
            'prev_cp': {'$shift': {'output': '$cp', 'by': -1, 'default': None}},
            'prev_wp': {'$shift': {'output': '$wp', 'by': -1, 'default': None}},
            'prev_score': {'$shift': {'output': '$score', 'by': -1, 'default': None}},
            'prev_ply': {'$shift': {'output': '$ply_no', 'by': -1, 'default': None}},
        }}},
        # Ply 1 follows the start position; any other ply needs the ply directly before it
        {'$set': {'prev_cp': previous('$prev_cp', START_CP), 'prev_wp': previous('$prev_wp', START_WIN),
                  'prev_score': previous('$prev_score', {'cp': {'$literal': START_CP}})}},
        # What the move cost its mover. Scores are stored from White's side, hence the sign
        {'$set': _quality_fields({'$cond': [white_moved, 1, -1]})},
        {'$set': {'judgement': JUDGEMENT}},
    ]


def _count(judgement: str, field: str = '$judgement') -> dict:
    return {'$sum': {'$cond': [{'$eq': [field, judgement]}, 1, 0]}}


MOVE_QUALITY = 'move_quality'


def move_quality_pipeline(*, plies: int, min_games: int, built_at: datetime, target: str = MOVE_QUALITY) -> list[dict]:
    """What each opening move costs on average, over every analysed game. Runs on game_analysis.

    plies      moves at plies 1..plies are counted (the builder passes the depth the explorer precomputes)
    min_games  a (position, move) is stored only when at least this many analysed games played it with a
               judged loss
    built_at   stamp written on every document, so the builder can remove what an earlier build left behind
    Writes one document per (position, move) into `target` (MongoDB migration 005) and returns nothing.
    """
    return [
        # 1. Only the opening's evaluations: nothing later is needed, not even as a "previous ply"
        {'$project': {'evaluations': {'$filter': {
            'input': '$evaluations', 'as': 'e', 'cond': {'$lte': ['$$e.ply', plies]}}}}},
        # 2. Join the game's first moves from game_moves (same _id): position before, move, mover
        {'$lookup': {'from': 'game_moves', 'localField': '_id', 'foreignField': '_id', 'as': 'game', 'pipeline': [
            {'$project': {'_id': 0, 'standard': {'$eq': ['$initial_fen', STANDARD_START]},
                          'moves': {'$map': {'input': {'$slice': ['$moves', plies]}, 'as': 'm', 'in': {
                              'p': '$$m.position_before', 'm': '$$m.uci', 'san': '$$m.san', 'color': '$$m.color'}}}}},
        ]}},
        {'$set': {'game': {'$first': '$game'}}},
        # 3. Pair every evaluation with the move of its ply (stored plies are contiguous from 1, so ply n is
        #    element n - 1). An analysis without its game, or a ply beyond the moves, gets no move
        {'$project': {'standard': '$game.standard', 'at': {'$map': {'input': '$evaluations', 'as': 'e', 'in': {
            'ev': '$$e', 'mv': {'$arrayElemAt': ['$game.moves', {'$subtract': ['$$e.ply', 1]}]}}}}}},
        # 4. One document per evaluated ply
        {'$unwind': '$at'},
        # 5. The reusable block: the score before the move by $setWindowFields/$shift, then loss and judgement.
        #    A ply whose previous ply has no evaluation is not judged
        *move_loss_stages(evaluation='$at.ev', ply='$at.ev.ply', partition_by='$_id',
                          white_moved={'$eq': ['$at.mv.color', 'white']}, standard_start='$standard'),
        # 6. Judged moves only
        {'$match': {'loss': {'$type': 'number'}, 'at.mv.m': {'$type': 'string'}}},
        # 7. Each game once per (position, move): its first occurrence, as the explorer counts games
        {'$group': {'_id': {'g': '$_id', 'p': '$at.mv.p', 'm': '$at.mv.m'}, 'first': {'$top': {
            'sortBy': {'ply_no': 1},
            'output': {'san': '$at.mv.san', 'loss': {'$max': [0, '$loss']}, 'cp_loss': '$cp_loss',
                       'judgement': '$judgement'}}}}},
        # 8. All games together, by position and move: transpositions meet here, whatever the move order
        {'$group': {
            '_id': {'p': '$_id.p', 'm': '$_id.m'},
            'san': {'$first': '$first.san'},
            'games': {'$sum': 1},
            'avg_loss': {'$avg': '$first.loss'},
            'avg_cp_loss': {'$avg': '$first.cp_loss'},
            'inaccuracies': _count('inaccuracy', '$first.judgement'),
            'mistakes': _count('mistake', '$first.judgement'),
            'blunders': _count('blunder', '$first.judgement'),
        }},
        # 9. Enough games for the average to mean something
        {'$match': {'games': {'$gte': min_games}}},
        {'$set': {'avg_loss': {'$round': ['$avg_loss', 2]}, 'avg_cp_loss': {'$round': ['$avg_cp_loss', 1]},
                  'built_at': built_at}},
        # 10. Upsert into the collection by _id; documents of an earlier build keep their older stamp
        {'$merge': {'into': target, 'on': '_id', 'whenMatched': 'replace', 'whenNotMatched': 'insert'}},
    ]


def game_pipeline(game_id: str) -> list[dict]:
    # Runs on game_moves, so a game without engine analysis still gets its clock figures
    return [
        # 1. The one game, by primary key
        {'$match': {'_id': game_id}},
        # 2. Keep only what is needed from each move, and read "base+increment" out of the PGN header
        {'$project': {
            'moves': {'$map': {'input': '$moves', 'as': 'm', 'in': {
                'ply': '$$m.ply', 'color': '$$m.color', 'san': '$$m.san', 'clock': {'$ifNull': ['$$m.clock_ms', None]}}}},
            'standard': {'$eq': ['$initial_fen', STANDARD_START]},
            'tc': {'$regexFind': {'input': {'$ifNull': ['$source_headers.TimeControl', '']}, 'regex': TIME_CONTROL}},
        }},
        {'$set': {
            'base': {'$cond': ['$tc', {'$multiply': [1000, {'$toLong': {'$arrayElemAt': ['$tc.captures', 0]}}]}, None]},
            'inc': {'$cond': ['$tc', {'$multiply': [1000, {'$toLong': {'$arrayElemAt': ['$tc.captures', 1]}}]}, None]},
        }},
        # 3. Join the engine scores (game_analysis has the same _id); no match leaves an empty list
        {'$lookup': {'from': 'game_analysis', 'localField': '_id', 'foreignField': '_id', 'as': 'analysis'}},
        {'$set': {'evals': {'$ifNull': [{'$first': '$analysis.evaluations'}, []]}}},
        # 4. One document per ply
        {'$unwind': '$moves'},
        # 5. This ply's evaluation, if the source has one
        {'$set': {'ev': {'$first': {'$filter': {
            'input': '$evals', 'as': 'e', 'cond': {'$eq': ['$$e.ply', '$moves.ply']}}}}}},
        {'$unset': ['evals', 'analysis', 'tc']},
        # 6. The reusable block: previous ply's score by $setWindowFields/$shift, then loss, accuracy, judgement
        *move_loss_stages(evaluation='$ev', ply='$moves.ply', partition_by='$_id',
                          white_moved={'$eq': ['$moves.color', 'white']}, standard_start='$standard'),
        # 7. Window per colour: the same player's previous clock, and which of their moves this is
        {'$setWindowFields': {'partitionBy': '$moves.color', 'sortBy': {'moves.ply': 1}, 'output': {
            'prev_clock': {'$shift': {'output': '$moves.clock', 'by': -1, 'default': None}},
            'nth': {'$documentNumber': {}},
        }}},
        # 8. Per-move figures. The clock before a player's first move is the base time
        {'$set': {'before': {'$cond': [{'$eq': ['$nth', 1]}, '$base', '$prev_clock']}}},
        {'$set': {
            'spent': {'$cond': [
                {'$and': [{'$isNumber': '$before'}, {'$isNumber': '$moves.clock'}, {'$isNumber': '$inc'}]},
                {'$divide': [{'$max': [0, {'$subtract': [
                    {'$add': ['$before', {'$cond': [{'$eq': ['$nth', 1]}, 0, '$inc']}]}, '$moves.clock']}]}, 1000]},
                None]},
            'trouble': {'$and': [{'$isNumber': '$before'}, {'$isNumber': '$moves.clock'}, {'$isNumber': '$base'},
                                 {'$lt': ['$before', {'$multiply': [TROUBLE_SHARE, '$base']}]}]},
        }},
        # 9. Three results from the same per-move documents: the ply list, one summary per colour, and the
        #    critical moments
        {'$facet': {
            'plies': [
                {'$sort': {'moves.ply': 1}},
                {'$project': {'_id': 0, 'ply': '$moves.ply', 'colour': '$moves.color', 'judgement': 1,
                              # A move that improved the engine's view of the mover's position lost nothing
                              'winLoss': {'$cond': [{'$isNumber': '$loss'}, {'$round': [{'$max': [0, '$loss']}, 1]}, None]},
                              'seconds': {'$round': ['$spent', 1]}}},
            ],
            'players': [
                {'$group': {
                    '_id': '$moves.color',
                    'judged': {'$sum': {'$cond': [{'$isNumber': '$loss'}, 1, 0]}},
                    'accuracy': {'$avg': '$accuracy'},
                    'acpl': {'$avg': '$cp_loss'},
                    'inaccuracies': _count('inaccuracy'), 'mistakes': _count('mistake'), 'blunders': _count('blunder'),
                    'timed': {'$sum': {'$cond': [{'$isNumber': '$spent'}, 1, 0]}},
                    'avg_seconds': {'$avg': '$spent'},
                    'trouble': {'$sum': {'$cond': ['$trouble', 1, 0]}},
                    # The slowest move; the earliest one when several tie
                    'longest': {'$top': {'sortBy': {'spent': -1, 'moves.ply': 1},
                                         'output': {'ply': '$moves.ply', 'san': '$moves.san', 'seconds': '$spent'}}},
                    'base': {'$first': '$base'}, 'inc': {'$first': '$inc'},
                }},
                {'$set': {'accuracy': {'$round': ['$accuracy', 1]}, 'acpl': {'$round': ['$acpl', 1]},
                          'avg_seconds': {'$round': ['$avg_seconds', 1]}}},
            ],
            # The biggest win-chance swings: judged moves only (a loss of 5 points or more), largest first,
            # the earlier ply first on a tie, at most three
            'critical': [
                {'$match': {'judgement': {'$ne': None}}},
                {'$group': {'_id': None, 'moments': {'$topN': {
                    'n': CRITICAL_MOMENTS, 'sortBy': {'loss': -1, 'moves.ply': 1},
                    'output': {'ply': '$moves.ply', 'san': '$moves.san', 'colour': '$moves.color',
                               'judgement': '$judgement', 'winLoss': {'$round': ['$loss', 1]},
                               'before': '$prev_score', 'after': '$score'}}}}},
            ],
        }},
    ]


def _side(row: dict | None) -> dict:
    quality = clock = None
    if row and row['judged']:
        quality = {'accuracy': row['accuracy'], 'acpl': row['acpl'], 'inaccuracies': row['inaccuracies'],
                   'mistakes': row['mistakes'], 'blunders': row['blunders'], 'judgedMoves': row['judged']}
    if row and row['timed']:
        longest = row['longest']
        clock = {'avgMoveSeconds': row['avg_seconds'],
                 'longestThink': {'ply': longest['ply'], 'san': longest['san'], 'seconds': round(longest['seconds'], 1)},
                 'timeTroubleMoves': row['trouble'], 'timedMoves': row['timed']}
    return {'quality': quality, 'clock': clock}


def game_analysis(db: Databases, game_id: str) -> dict:
    with timed('mongo'):
        found = list(db.mongo.game_moves.aggregate(game_pipeline(game_id)))
    facets = found[0] if found else {'plies': [], 'players': [], 'critical': []}
    sides = {row['_id']: row for row in facets['players']}
    any_side = next(iter(sides.values()), None)
    white, black = _side(sides.get('white')), _side(sides.get('black'))
    return {
        'gameId': game_id,
        'hasEvaluations': white['quality'] is not None or black['quality'] is not None,
        'hasClocks': white['clock'] is not None or black['clock'] is not None,
        'timeControl': ({'baseSeconds': any_side['base'] // 1000, 'incrementSeconds': any_side['inc'] // 1000}
                        if any_side and any_side['base'] is not None else None),
        'white': white,
        'black': black,
        # Largest win-chance loss first; before and after are the engine scores around the move
        'criticalMoments': facets['critical'][0]['moments'] if facets['critical'] else [],
        # Index ply - 1; the stored plies are contiguous from 1 (collection validator)
        'plies': [{'ply': p['ply'], 'colour': p['colour'], 'judgement': p.get('judgement'),
                   'winLoss': p.get('winLoss'), 'seconds': p.get('seconds')} for p in facets['plies']],
    }


def player_pipeline(games: list[dict]) -> list[dict]:
    # games: [{'id', 'colour', 'timeClass'}] from PostgreSQL, which knows who played which colour.
    # Runs on game_analysis. Lichess games start from the standard position, so White moves on odd plies.
    ids = [g['id'] for g in games]
    at = {'$indexOfArray': [ids, '$_id']}
    # One row per game: this player's judged moves in it
    per_game = {'$group': {
        '_id': '$_id', 'colour': {'$first': '$colour'}, 'timeClass': {'$first': '$timeClass'},
        'moves': {'$sum': 1}, 'accuracy': {'$avg': '$accuracy'}, 'acpl': {'$avg': '$cp_loss'},
        'inaccuracies': _count('inaccuracy'), 'mistakes': _count('mistake'), 'blunders': _count('blunder'),
    }}
    # Averages over games, each game counting once
    over_games = {
        'games': {'$sum': 1}, 'moves': {'$sum': '$moves'},
        'accuracy': {'$avg': '$accuracy'}, 'acpl': {'$avg': '$acpl'},
        'inaccuracies': {'$avg': '$inaccuracies'}, 'mistakes': {'$avg': '$mistakes'}, 'blunders': {'$avg': '$blunders'},
    }
    rounded = {'$set': {
        'accuracy': {'$round': ['$accuracy', 1]}, 'acpl': {'$round': ['$acpl', 1]},
        'inaccuracies': {'$round': ['$inaccuracies', 2]}, 'mistakes': {'$round': ['$mistakes', 2]},
        'blunders': {'$round': ['$blunders', 2]}}}
    game_out = {'accuracy': {'$round': ['$accuracy', 1]}, 'acpl': {'$round': ['$acpl', 1]}}
    pick = {'gameId': '$_id', 'accuracy': '$accuracy', 'acpl': '$acpl', 'moves': '$moves'}
    return [
        # 1. The player's analysed games, by primary key
        {'$match': {'_id': {'$in': ids}}},
        # 2. Attach what PostgreSQL knows about each game: the player's colour and the time class
        {'$set': {'colour': {'$arrayElemAt': [[g['colour'] for g in games], at]},
                  'timeClass': {'$arrayElemAt': [[g['timeClass'] for g in games], at]}}},
        # 3. One document per evaluated ply
        {'$unwind': '$evaluations'},
        {'$project': {'colour': 1, 'timeClass': 1, 'evaluations': 1}},
        # 4. The reusable block: previous ply's score by $setWindowFields/$shift, then loss, accuracy, judgement
        *move_loss_stages(evaluation='$evaluations', ply='$evaluations.ply', partition_by='$_id',
                          white_moved={'$eq': [{'$mod': ['$evaluations.ply', 2]}, 1]}),
        # 5. Keep the player's own moves that could be judged; a gap in the evaluations leaves the move after
        #    it unjudged
        {'$match': {'$expr': {'$and': [
            {'$isNumber': '$loss'},
            {'$eq': ['$colour', {'$cond': [{'$eq': [{'$mod': ['$ply_no', 2]}, 1]}, 'white', 'black']}]},
        ]}}},
        # 6. The game phase of each move
        {'$set': {
            'phase': {'$switch': {'branches': [
                {'case': {'$lte': ['$ply_no', OPENING_PLIES]}, 'then': 'opening'},
                {'case': {'$lte': ['$ply_no', MIDDLEGAME_PLIES]}, 'then': 'middlegame'},
            ], 'default': 'endgame'}},
        }},
        # 7. Every view of the same moves in one pass
        {'$facet': {
            'games': [per_game, {'$set': game_out}],
            'overall': [per_game, {'$group': {'_id': None, **over_games}}, rounded],
            'byColour': [per_game, {'$group': {'_id': '$colour', **over_games}}, rounded],
            'byTimeClass': [per_game, {'$group': {'_id': '$timeClass', **over_games}}, rounded,
                            {'$sort': {'games': -1, '_id': 1}}],
            # Histogram of moves by win chance lost
            'quality': [{'$bucket': {'groupBy': {'$max': [0, '$loss']}, 'boundaries': QUALITY_BOUNDS,
                                     'default': 'other', 'output': {'moves': {'$sum': 1}}}}],
            'byPhase': [{'$group': {'_id': '$phase', 'moves': {'$sum': 1}, 'accuracy': {'$avg': '$accuracy'},
                                    'acpl': {'$avg': '$cp_loss'}, 'blunders': _count('blunder')}},
                        {'$set': game_out}],
            'extremes': [per_game, {'$set': game_out}, {'$match': {'moves': {'$gte': EXTREME_MIN_MOVES}}},
                         {'$group': {'_id': None,
                                     'best': {'$top': {'sortBy': {'accuracy': -1, '_id': 1}, 'output': pick}},
                                     'worst': {'$top': {'sortBy': {'accuracy': 1, '_id': 1}, 'output': pick}}}}],
        }},
    ]


def _group(row: dict | None) -> dict:
    if row is None:
        return {'games': 0, 'moves': 0, 'accuracy': None, 'acpl': None,
                'inaccuracies': None, 'mistakes': None, 'blunders': None}
    return {k: row[k] for k in ('games', 'moves', 'accuracy', 'acpl', 'inaccuracies', 'mistakes', 'blunders')}


def player_analysis(db: Databases, games: list[dict]) -> dict:
    # games: [{'id', 'colour', 'timeClass'}]. Returns the pipeline's facets under API names; the caller adds
    # dates, results and opponents (PostgreSQL's) to the per-game rows.
    facets = None
    if games:
        with timed('mongo'):
            facets = next(iter(db.mongo.game_analysis.aggregate(player_pipeline(games))), None)
    facets = facets or {'games': [], 'overall': [], 'byColour': [], 'byTimeClass': [], 'quality': [],
                        'byPhase': [], 'extremes': []}
    colours = {row['_id']: row for row in facets['byColour']}
    buckets = {row['_id']: row['moves'] for row in facets['quality']}
    phases = {row['_id']: row for row in facets['byPhase']}
    extremes = facets['extremes'][0] if facets['extremes'] else {}
    return {
        'games': {row['_id']: {'accuracy': row['accuracy'], 'acpl': row['acpl'], 'moves': row['moves'],
                               'inaccuracies': row['inaccuracies'], 'mistakes': row['mistakes'],
                               'blunders': row['blunders']} for row in facets['games']},
        'overall': _group(facets['overall'][0] if facets['overall'] else None),
        'byColour': {'white': _group(colours.get('white')), 'black': _group(colours.get('black'))},
        'byTimeClass': [dict(_group(row), timeClass=row['_id']) for row in facets['byTimeClass']],
        'quality': [{'label': label, 'from': QUALITY_BOUNDS[i], 'moves': buckets.get(QUALITY_BOUNDS[i], 0)}
                    for i, label in enumerate(QUALITY_LABELS)],
        'byPhase': [{'phase': name, 'moves': phases[name]['moves'] if name in phases else 0,
                     'accuracy': phases[name]['accuracy'] if name in phases else None,
                     'acpl': phases[name]['acpl'] if name in phases else None,
                     'blunders': phases[name]['blunders'] if name in phases else 0}
                    for name in ('opening', 'middlegame', 'endgame')],
        'best': extremes.get('best'),
        'worst': extremes.get('worst'),
    }
