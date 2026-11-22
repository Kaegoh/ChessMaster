import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from explorer_cells import EARLY_PLIES
from import_lichess import positive

# Rebuilds MongoDB move_quality (migration 005): what each opening move costs its mover on average, from every
# engine-analysed game. The whole computation is one aggregation pipeline that runs inside MongoDB and ends in
# $merge; this script only starts it and removes what an earlier build left behind. Reads MongoDB only
# (game_analysis and game_moves), so it takes no PostgreSQL options.
# Run after imports, after build_explorer.py. The collection is derived data: rerun to refresh it.
#
# The pipeline is backend/app/analysis.py move_quality_pipeline (it reuses that module's move-loss block), so
# run this with the backend's Python: backend/.venv/bin/python database/importer/build_move_quality.py
BACKEND = Path(__file__).resolve().parents[2] / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.append(str(BACKEND))
try:
    from app.analysis import MOVE_QUALITY as TARGET, move_quality_pipeline  # noqa: E402
except ImportError as error:  # the importer's own environment lacks the backend's packages
    sys.exit(f'Run with the backend environment (backend/.venv/bin/python): {error}')

# Moves at plies 1 to 21: the positions the explorer precomputes (build_explorer.py)
PLIES = EARLY_PLIES
# Fewest analysed games a (position, move) needs to be stored. 30 suits the 1M set (95,002 analysed games);
# the small demo sets need less, see USER_MANUAL.md
MIN_GAMES = 30


class BuildError(ValueError):
    pass


def build(mongo, min_games=MIN_GAMES, target=TARGET, plies=PLIES, log=print):
    started = time.monotonic()
    if next(iter(mongo.list_collections(filter={'name': target})), None) is None:
        raise BuildError(f'Apply MongoDB migration 005 first ({target} is missing)')
    # BSON dates hold milliseconds: the stamp must compare equal to what MongoDB stores
    now = datetime.now(timezone.utc)
    built_at = now.replace(microsecond=now.microsecond // 1000 * 1000)
    analysed = mongo.game_analysis.estimated_document_count()
    log(json.dumps({'analysed_games': analysed, 'plies': plies, 'min_games': min_games}))
    # $merge upserts by _id, so readers always find a complete document, old or new, while this runs
    mongo.game_analysis.aggregate(
        move_quality_pipeline(plies=plies, min_games=min_games, built_at=built_at, target=target), allowDiskUse=True)
    merged = round(time.monotonic() - started, 1)
    # A (position, move) that no longer qualifies was not touched by $merge and still has an older stamp
    stale = mongo[target].delete_many({'built_at': {'$ne': built_at}}).deleted_count
    stats = mongo.command('collStats', target)
    positions = next(mongo[target].aggregate([{'$group': {'_id': '$_id.p'}}, {'$count': 'n'}]), {'n': 0})['n']
    summary = {'documents': mongo[target].count_documents({}), 'positions': positions,
               'stale_removed': stale, 'analysed_games': analysed, 'min_games': min_games,
               'data_bytes': stats['size'], 'storage_bytes': stats['storageSize'],
               'built_at': built_at.isoformat(), 'pipeline_seconds': merged,
               'seconds': round(time.monotonic() - started, 1)}
    log(json.dumps(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description='Rebuild MongoDB move_quality from the engine-analysed games')
    parser.add_argument('--min-games', type=positive, default=MIN_GAMES,
                        help='Analysed games a (position, move) needs to be stored')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    args = parser.parse_args()
    try:
        with MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
            build(client[args.mongo_db], args.min_games)
    except PyMongoError as error:
        print(f'Move quality build stopped (MongoDB): {error}. Check that migration 005 is applied.', file=sys.stderr)
        sys.exit(1)
    except BuildError as error:
        print(f'Move quality build stopped: {error}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
