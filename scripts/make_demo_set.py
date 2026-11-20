# Build a small demo dataset from a fully imported 1M database
#
# A plain 1-in-N sample of the 1M set leaves almost every player with one game, so the leaderboard, the
# rating charts and the player pages look empty. This picks whole players instead: the most active players
# of each time class and the most active titled players, with every game they played, then fills the rest
# with games that have engine analysis and an even spread over the month.
#
# --analysed sets the share of games with engine analysis (about 9.5% of the 1M set has it). Above the
# default, players are also picked for how many analysed games they have, so their Analysis tab is full.
#
#   backend/.venv/bin/python scripts/make_demo_set.py 10000 lichess-2025-01-demo-10k.pgn.zst --analysed 0.5 --password-prompt
#   backend/.venv/bin/python scripts/make_demo_set.py 100000 lichess-2025-01-demo-100k.pgn.zst --password-prompt
#
# Needs the 1M set imported (PostgreSQL and MongoDB) and zstd on PATH. Reads only.

import argparse
import getpass
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import psycopg
from pymongo import MongoClient

# Share of the picked players each group gets, in turns
TURNS = ['bullet', 'blitz', 'rapid', 'bullet', 'blitz', 'titled', 'classical', 'rapid', 'ultrabullet', 'titled']
CORE_SHARE = 0.80       # games that come with a picked player
ANALYSED_EXTRA = 0.10   # by default, extra games chosen because they have engine analysis
# Always included, so the examples in the documentation exist in every set
MUST_HAVE_PLAYERS = ['ediz_gurel']

GAMES_SQL = '''
SELECT g.game_id, w.player_id, b.player_id, g.analysis_available,
       CASE WHEN tc.base_seconds IS NULL THEN 'unknown'
            WHEN tc.base_seconds + 40 * tc.increment_seconds < 30 THEN 'ultrabullet'
            WHEN tc.base_seconds + 40 * tc.increment_seconds < 180 THEN 'bullet'
            WHEN tc.base_seconds + 40 * tc.increment_seconds < 480 THEN 'blitz'
            WHEN tc.base_seconds + 40 * tc.increment_seconds < 1500 THEN 'rapid'
            ELSE 'classical' END,
       (w.title_at_game IS NOT NULL AND w.title_at_game <> 'BOT'),
       (b.title_at_game IS NOT NULL AND b.title_at_game <> 'BOT')
FROM games g
JOIN game_player w ON w.game_id = g.game_id AND w.color = 'white'
JOIN game_player b ON b.game_id = g.game_id AND b.color = 'black'
LEFT JOIN time_control tc ON tc.time_control_id = g.time_control_id
WHERE g.import_state = 'ready' AND g.source = 'lichess'
ORDER BY g.played_at, g.game_id
'''


def choose(rows, must_players, target, analysed_share=None):
    # rows are in date order. Returns the chosen game ids, in date order, and a summary.
    by_player = defaultdict(list)
    per_class = defaultdict(Counter)
    titled = Counter()
    for index, (_, white, black, _, cls, white_titled, black_titled) in enumerate(rows):
        for player, has_title in ((white, white_titled), (black, black_titled)):
            by_player[player].append(index)
            per_class[cls][player] += 1
            if has_title:
                titled[player] += 1
            if rows[index][3]:
                per_class['analysed'][player] += 1
    per_class['titled'] = titled
    # With a share asked for, every other pick is a player with many analysed games
    turns = TURNS if analysed_share is None else [t for name in TURNS for t in ('analysed', name)]
    # Games without analysis the set has room for
    plain_room = target if analysed_share is None else int(target * (1 - analysed_share) * 0.9)
    # Most games first; the player id breaks ties so the result is the same on every run
    queues = {name: sorted(counts, key=lambda p: (-counts[p], p)) for name, counts in per_class.items()}
    position = Counter()

    chosen = set()
    picked = []

    def take(player):
        picked.append(player)
        chosen.update(by_player[player])

    for player in must_players:
        take(player)
    core_target = int(target * CORE_SHARE)
    turn = 0
    while len(chosen) < core_target and sum(1 for i in chosen if not rows[i][3]) < plain_room:
        name = turns[turn % len(turns)]
        turn += 1
        queue = queues.get(name, [])
        while position[name] < len(queue) and queue[position[name]] in picked:
            position[name] += 1
        if position[name] >= len(queue):
            if all(position[n] >= len(queues.get(n, [])) for n in set(turns)):
                break
            continue
        player = queue[position[name]]
        # Stop before a player whose games would overshoot the whole set
        if len(chosen | set(by_player[player])) > target:
            break
        take(player)
    core_games = len(chosen)

    def spread(candidates, count):
        # Evenly spaced through the month
        candidates = [i for i in candidates if i not in chosen]
        if count <= 0 or not candidates:
            return
        step = max(1, len(candidates) // count)
        for i in candidates[::step][:count]:
            chosen.add(i)

    have = sum(1 for i in chosen if rows[i][3])
    extra = int(target * ANALYSED_EXTRA) if analysed_share is None else int(target * analysed_share) - have
    spread([i for i, row in enumerate(rows) if row[3]], min(extra, target - len(chosen)))
    spread(range(len(rows)), target - len(chosen))
    # The spacing can leave a few short
    for i in range(len(rows)):
        if len(chosen) >= target:
            break
        chosen.add(i)

    order = sorted(chosen)
    games_of = Counter()
    for i in order:
        games_of[rows[i][1]] += 1
        games_of[rows[i][2]] += 1
    summary = {
        'games': len(order),
        'picked_players': len(picked),
        'games_from_picked_players': core_games,
        'players': len(games_of),
        'players_with_5_or_more_games': sum(1 for n in games_of.values() if n >= 5),
        'players_with_10_or_more_games': sum(1 for n in games_of.values() if n >= 10),
        'players_with_25_or_more_games': sum(1 for n in games_of.values() if n >= 25),
        'with_engine_analysis': sum(1 for i in order if rows[i][3]),
        'by_time_class': dict(Counter(rows[i][4] for i in order).most_common()),
        'with_a_titled_player': sum(1 for i in order if rows[i][5] or rows[i][6]),
    }
    return [rows[i][0] for i in order], summary


def main():
    parser = argparse.ArgumentParser(description='Build a demo PGN set from the imported 1M database')
    parser.add_argument('games', type=int, help='Number of games, for example 10000')
    parser.add_argument('output', type=Path, help='Output .pgn.zst file')
    parser.add_argument('--analysed', type=float, help='Share of games with engine analysis, for example 0.5')
    parser.add_argument('--pg-dsn', default='host=localhost port=5432 dbname=chessmaster user=chessmaster_app')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    parser.add_argument('--mongo-db', default='chessmaster')
    parser.add_argument('--password-prompt', action='store_true')
    args = parser.parse_args()
    password = getpass.getpass('PostgreSQL password: ') if args.password_prompt else os.environ.get('PGPASSWORD')

    with psycopg.connect(args.pg_dsn, password=password) as conn:
        rows = conn.execute(GAMES_SQL).fetchall()
        must = [r[0] for r in conn.execute(
            'SELECT player_id FROM players WHERE lichess_id = ANY(%s) ORDER BY player_id', (MUST_HAVE_PLAYERS,))]
    if args.games > len(rows):
        sys.exit(f'Only {len(rows)} games are imported')
    if args.analysed is not None and not 0 < args.analysed < 1:
        sys.exit('--analysed must be between 0 and 1')
    ids, summary = choose(rows, must, args.games, args.analysed)

    # Same fingerprint as handoff/check_postgres.sql prints after the import
    digest = hashlib.sha256('\n'.join(sorted(ids)).encode())
    with MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10000) as client:
        moves = client[args.mongo_db].game_moves
        zstd = subprocess.Popen(['zstd', '-19', '-T0', '-q', '-f', '-o', str(args.output)], stdin=subprocess.PIPE)
        written = 0
        for start in range(0, len(ids), 2000):
            batch = ids[start:start + 2000]
            found = {d['_id']: d['original_pgn'] for d in moves.find({'_id': {'$in': batch}}, {'original_pgn': 1})}
            for game_id in batch:
                zstd.stdin.write(found[game_id].strip().encode() + b'\n\n')
                written += 1
        zstd.stdin.close()
        if zstd.wait() != 0:
            sys.exit('zstd failed')
    summary['written'] = written
    summary['id_fingerprint'] = digest.hexdigest()
    summary['file'] = args.output.name
    summary['bytes'] = args.output.stat().st_size
    summary['sha256'] = hashlib.sha256(args.output.read_bytes()).hexdigest()
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
