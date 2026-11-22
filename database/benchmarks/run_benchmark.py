# Run benchmark queries with EXPLAIN ANALYZE and record median timings

import argparse
import json
import statistics
from pathlib import Path

import psycopg

RUNS = 7

# Search queries the application will issue, parameterised
QUERIES = {
    'Q1a_player_multi_heavy': ('''
        SELECT g.game_id, g.played_at, g.result
        FROM game_player gp JOIN games g USING (game_id)
        WHERE gp.player_id = %(heavy_player)s AND gp.color = 'white'
          AND g.played_at >= %(date_from)s AND g.played_at < %(date_to)s
          AND g.opening_id = %(heavy_opening)s AND g.time_control_id = %(heavy_tc)s
          AND g.import_state = 'ready'
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 50'''),
    'Q1b_player_multi_typical': ('''
        SELECT g.game_id, g.played_at, g.result
        FROM game_player gp JOIN games g USING (game_id)
        WHERE gp.player_id = %(typical_player)s AND gp.color = 'white'
          AND g.played_at >= %(date_from)s AND g.played_at < %(date_to)s
          AND g.time_control_id = %(typical_tc)s AND g.import_state = 'ready'
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 50'''),
    'Q1c_player_colour_page': ('''
        SELECT g.game_id, g.played_at, g.result
        FROM game_player gp JOIN games g USING (game_id)
        WHERE gp.player_id = %(heavy_player)s AND gp.color = 'black'
          AND g.import_state = 'ready'
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 50'''),
    'Q2a_tc_latest_common': ('''
        SELECT game_id, played_at, result FROM games
        WHERE time_control_id = %(common_tc)s AND import_state = 'ready'
        ORDER BY played_at DESC, game_id DESC LIMIT 50'''),
    'Q2b_tc_latest_rare': ('''
        SELECT game_id, played_at, result FROM games
        WHERE time_control_id = %(rare_tc)s AND import_state = 'ready'
        ORDER BY played_at DESC, game_id DESC LIMIT 50'''),
    'Q3a_tc_date_page': ('''
        SELECT game_id, played_at, result FROM games
        WHERE time_control_id = %(mid_tc)s AND import_state = 'ready'
          AND played_at >= %(day_from)s AND played_at < %(day_to)s
        ORDER BY played_at, game_id LIMIT 50'''),
    'Q3b_tc_date_count': ('''
        SELECT count(*) FROM games
        WHERE time_control_id = %(mid_tc)s AND import_state = 'ready'
          AND played_at >= %(date_from)s AND played_at < %(date_to)s'''),
    'Q4a_speed_latest_bullet': ('''
        SELECT g.game_id, g.played_at, g.result
        FROM games g JOIN time_control tc USING (time_control_id)
        WHERE tc.base_seconds + 40 * tc.increment_seconds < 180
          AND tc.base_seconds + 40 * tc.increment_seconds >= 30
          AND g.import_state = 'ready'
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 50'''),
    'Q4b_speed_latest_classical': ('''
        SELECT g.game_id, g.played_at, g.result
        FROM games g JOIN time_control tc USING (time_control_id)
        WHERE tc.base_seconds + 40 * tc.increment_seconds >= 1500
          AND g.import_state = 'ready'
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 50'''),
    'Q5_tc_opening_latest': ('''
        SELECT game_id, played_at, result FROM games
        WHERE opening_id = %(common_opening)s AND time_control_id = %(common_tc)s
          AND import_state = 'ready'
        ORDER BY played_at DESC, game_id DESC LIMIT 50'''),
    'Q6a_results_one_tc': ('''
        SELECT result, count(*) FROM games
        WHERE time_control_id = %(mid_tc)s AND import_state = 'ready'
        GROUP BY result'''),
    'Q6b_results_all_tc': ('''
        SELECT tc.notation, g.result, count(*)
        FROM games g JOIN time_control tc USING (time_control_id)
        WHERE g.import_state = 'ready'
        GROUP BY tc.notation, g.result'''),
}


def walk(node, found):
    # Collect index names and scan types from a plan tree
    if 'Index Name' in node:
        found.add(f"{node['Node Type']}:{node['Index Name']}")
    elif node.get('Node Type') == 'Seq Scan':
        found.add(f"Seq Scan:{node['Relation Name']}")
    for child in node.get('Plans', []):
        walk(child, found)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dsn', required=True)
    parser.add_argument('--params', type=Path, required=True)
    parser.add_argument('--variant', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--only', nargs='*')
    args = parser.parse_args()
    params = json.loads(args.params.read_text())
    folder = args.out / args.variant
    folder.mkdir(parents=True, exist_ok=True)
    summary = {}
    with psycopg.connect(args.dsn, autocommit=True) as conn:
        for name, sql in QUERIES.items():
            if args.only and name not in args.only:
                continue
            times, plan = [], None
            # First run warms the cache and is discarded
            for run in range(RUNS + 1):
                plan = conn.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql, params).fetchone()[0][0]
                if run:
                    times.append(plan['Execution Time'])
            top = plan['Plan']
            summary[name] = {
                'median_ms': round(statistics.median(times), 3),
                'min_ms': round(min(times), 3), 'max_ms': round(max(times), 3),
                'rows': top['Actual Rows'],
                'shared_hit': top.get('Shared Hit Blocks', 0), 'shared_read': top.get('Shared Read Blocks', 0),
                'access': sorted(walk(top, set())),
            }
            (folder / f'{name}.json').write_text(json.dumps(plan, indent=2, default=str) + '\n')
            print(f"{name:30} {summary[name]['median_ms']:>10.3f} ms  {', '.join(summary[name]['access'])}", flush=True)
    (folder / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')


if __name__ == '__main__':
    main()
