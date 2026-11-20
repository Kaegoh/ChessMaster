# Correctness check for the turn filter: every stored move's UCI must be among the candidates
# generated from its SAN, across every move of the 1M demo dataset
# Run from backend/ with backend/.venv: .venv/bin/python ../database/benchmarks/uci_candidate_check.py
import collections
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, '.')
from dotenv import load_dotenv  # noqa: E402

load_dotenv('.env')
from pymongo import MongoClient  # noqa: E402

from app.moves import normalise_san, uci_candidates  # noqa: E402

OUT = Path(__file__).resolve().parent / 'results' / 'uci-candidate-check.json'


def main():
    db = MongoClient(os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'))[
        os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster')]
    started = time.perf_counter()
    games = moves = miss_count = 0
    misses = []
    sizes = collections.Counter()
    cache = {}
    cursor = db.game_moves.find({}, {'moves.san': 1, 'moves.uci': 1, 'moves.color': 1}, batch_size=2000)
    for doc in cursor:
        games += 1
        for m in doc['moves']:
            moves += 1
            key = (m['san'], m['color'])
            cands = cache.get(key)
            if cands is None:
                cands = cache[key] = frozenset(uci_candidates(normalise_san(m['san']), m['color']))
            sizes[len(cands)] += 1
            if m['uci'] not in cands:
                miss_count += 1
                if len(misses) < 20:
                    misses.append({'game_id': doc['_id'], **m})
        if games % 100_000 == 0:
            print(games, moves, flush=True)
    result = {
        'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dataset': '1M demo dataset (local chessmaster game_moves), every move of every game',
        'games': games, 'moves': moves, 'misses': miss_count, 'miss_examples': misses,
        'distinct_san_colour_pairs': len(cache),
        'candidate_list_sizes': dict(sorted(sizes.items())),
        'seconds': round(time.perf_counter() - started, 1),
    }
    OUT.write_text(json.dumps(result, indent=1))
    print(json.dumps({k: v for k, v in result.items() if k != 'candidate_list_sizes'}, indent=1))


if __name__ == '__main__':
    main()
