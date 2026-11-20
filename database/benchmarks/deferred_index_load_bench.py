# Full 1M bulk import with secondary indexes maintained during the load or built after it
# Run from the repository root with the backend environment, one variant per run:
#   backend/.venv/bin/python database/benchmarks/deferred_index_load_bench.py maintained
#   backend/.venv/bin/python database/benchmarks/deferred_index_load_bench.py deferred
# Each variant loads into its own new database pair (cm_load_<variant>) created here from the migrations;
# chessmaster is never touched. Refuses to run if the target databases already exist.
# Kept in both variants: primary keys and unique constraints (the importer's lookups and checks use them).
# Deferred: the non-unique secondary indexes on the large tables and both MongoDB game_moves indexes.
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / 'data' / 'lichess-2025-01-1m.pgn.zst'
DATASET_SHA256 = 'daf3ddb649a10e2c2532fac800bb4d32f9ca6e147637f28c34f8bdbcf3049098'
ID_FINGERPRINT = '6ccbf2d83aafcb6c39a9ff370efcc17ee9d2f452eaa0df4a6e7eb75da8919777'
GAMES = 1_000_000
RESULTS = ROOT / 'database' / 'benchmarks' / 'results'

PG_DEFERRED = [
    'games_opening_date', 'games_date_page', 'games_tournament_lookup', 'games_uploader_lookup',
    'games_time_control_ready', 'players_username_search', 'game_player_history', 'game_player_rating_order',
    'game_move_tokens_search', 'game_move_tokens_length', 'game_positions_search', 'game_rating_sums_top',
]
MONGO_DEFERRED = ['turn_move_lookup', 'position_ply_lookup']

ID_SQL = ("SELECT count(*), encode(sha256(convert_to(coalesce(string_agg(game_id, E'\\n' ORDER BY game_id COLLATE \"C\"),"
          " ''), 'UTF8')), 'hex') FROM games WHERE import_state = 'ready' AND game_id NOT LIKE 'UPL:%'")


def log(event, **fields):
    print(json.dumps({'at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'event': event, **fields}),
          flush=True)


def app_settings():
    # Read the app role DSN from backend/.env without echoing the password
    dsn = next(line.split('=', 1)[1].strip() for line in (ROOT / 'backend' / '.env').read_text().splitlines()
               if line.startswith('CHESSMASTER_PG_DSN='))
    options = conninfo_to_dict(dsn)
    return options.pop('password', None), options


def psql_path():
    found = shutil.which('psql')
    if found:
        return found
    prefix = subprocess.run(['brew', '--prefix', 'postgresql@18'], capture_output=True, text=True, check=True)
    return str(Path(prefix.stdout.strip()) / 'bin' / 'psql')


def restart_services():
    # Equal cold start for every variant (the OS file cache is not cleared)
    subprocess.run(['brew', 'services', 'restart', 'postgresql@18'], check=True, capture_output=True)
    subprocess.run(['brew', 'services', 'restart', 'mongodb-community@8.0'], check=True, capture_output=True)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(dbname='postgres', connect_timeout=2):
                pass
            with MongoClient(serverSelectionTimeoutMS=2000) as client:
                client.admin.command('ping')
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError('Database services did not come back after restart')


def create_databases(name, password, options):
    with psycopg.connect(dbname='postgres', autocommit=True) as admin:
        if admin.execute('SELECT 1 FROM pg_database WHERE datname = %s', (name,)).fetchone():
            sys.exit(f'PostgreSQL database {name} already exists; refusing to reuse it')
        with MongoClient() as client:
            if name in client.list_database_names():
                sys.exit(f'MongoDB database {name} already exists; refusing to reuse it')
        admin.execute(f'CREATE DATABASE {name} OWNER chessmaster_app')
    env = dict(os.environ, PGPASSWORD=password or '')
    base = [psql_path(), '-h', options.get('host', 'localhost'), '-p', str(options.get('port', 5432)),
            '-U', options['user'], '-d', name, '-q', '-v', 'ON_ERROR_STOP=1']
    for path in sorted((ROOT / 'database' / 'postgres' / 'migrations').glob('0*.sql')):
        subprocess.run(base + ['-f', str(path)], env=env, check=True, capture_output=True)
    for path in sorted((ROOT / 'database' / 'mongodb' / 'migrations').glob('0*.js')):
        subprocess.run(['mongosh', f'mongodb://localhost:27017/{name}', '--quiet', '--file', str(path)],
                       check=True, capture_output=True)


def pg_index_defs(conn, names):
    rows = conn.execute("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' AND indexname = ANY(%s)",
                        (names,)).fetchall()
    return dict(rows)


def sizes(conn, mongo):
    # WiredTiger reports sizes as of the last checkpoint
    mongo.client.admin.command('fsync')
    pg = conn.execute("SELECT c.relname, pg_relation_size(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                      " WHERE n.nspname = 'public' AND c.relkind = 'i' AND c.relname = ANY(%s)", (PG_DEFERRED,)).fetchall()
    stats = mongo.command('collStats', 'game_moves')
    return {
        'pg_database_bytes': conn.execute('SELECT pg_database_size(current_database())').fetchone()[0],
        'pg_deferred_index_bytes': dict(sorted(pg)),
        'mongo_storage_bytes': mongo.command('dbStats')['storageSize'],
        'mongo_index_bytes': mongo.command('dbStats')['indexSize'],
        'mongo_game_moves_index_bytes': {k: v for k, v in stats['indexSizes'].items()},
    }


def cache_sample(client):
    # WiredTiger cache state, read only, to relate throughput to memory
    cache = client.admin.command('serverStatus')['wiredTiger']['cache']
    return {'cache_bytes': cache['bytes currently in the cache'],
            'cache_max_bytes': cache['maximum bytes configured'],
            'pages_read_into_cache': cache['pages read into cache']}


def run_import(name, password, options, limit, client):
    env = dict(os.environ, PGPASSWORD=password or '')
    dsn = f"host={options.get('host', 'localhost')} port={options.get('port', 5432)} dbname={name} user={options['user']}"
    cmd = [sys.executable, str(ROOT / 'database' / 'importer' / 'bulk_import.py'), str(DATASET),
           '--limit', str(limit), '--pg-dsn', dsn, '--mongo-db', name]
    progress = []
    started = time.monotonic()
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        for line in proc.stdout:
            line = line.strip()
            try:
                row = json.loads(line)
                row['wall_seconds'] = round(time.monotonic() - started, 1)
                row.update(cache_sample(client))
                progress.append(row)
            except ValueError:
                log('importer_output', line=line)
        if proc.wait() != 0:
            raise RuntimeError(f'bulk_import.py exited with {proc.returncode}')
    return round(time.monotonic() - started, 1), progress


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('variant', choices=['maintained', 'deferred'])
    parser.add_argument('--limit', type=int, default=GAMES, help='Smoke tests only; results need the full 1M')
    parser.add_argument('--suffix', default='', help='Database name suffix for smoke tests')
    args = parser.parse_args()
    smoke = args.limit != GAMES
    name = f'cm_load_{args.variant}{args.suffix}'
    password, options = app_settings()

    if not smoke:
        restart_services()
    log('create', database=name)
    t = time.monotonic()
    create_databases(name, password, options)
    log('created', seconds=round(time.monotonic() - t, 1))

    conninfo = dict(options, dbname=name, password=password)
    with psycopg.connect(**conninfo, autocommit=True) as conn, MongoClient() as client:
        mongo = client[name]
        expected_pg = pg_index_defs(conn, PG_DEFERRED)
        expected_mongo = {i['name']: dict(i['key']) for i in mongo.game_moves.list_indexes() if i['name'] in MONGO_DEFERRED}
        if len(expected_pg) != len(PG_DEFERRED) or len(expected_mongo) != len(MONGO_DEFERRED):
            raise RuntimeError('A deferred index is missing after the migrations')

        drop_seconds = 0.0
        if args.variant == 'deferred':
            t = time.monotonic()
            for index in PG_DEFERRED:
                conn.execute(f'DROP INDEX {index}')
            for index in MONGO_DEFERRED:
                mongo.game_moves.drop_index(index)
            drop_seconds = round(time.monotonic() - t, 2)
            log('dropped', pg=len(PG_DEFERRED), mongo=len(MONGO_DEFERRED))

        log('import_start')
        import_seconds, progress = run_import(name, password, options, args.limit, client)
        log('import_done', seconds=import_seconds)

        build = {}
        if args.variant == 'deferred':
            for index, definition in expected_pg.items():
                t = time.monotonic()
                conn.execute(definition)
                build[index] = round(time.monotonic() - t, 2)
                log('built', index=index, seconds=build[index])
            for index, key in expected_mongo.items():
                t = time.monotonic()
                mongo.game_moves.create_index(list(key.items()), name=index)
                build[index] = round(time.monotonic() - t, 2)
                log('built', index=index, seconds=build[index])
            conn.execute('ANALYZE')
        build_seconds = round(sum(build.values()), 1)

        # Same final schema and data in both variants
        if pg_index_defs(conn, PG_DEFERRED) != expected_pg:
            raise RuntimeError('PostgreSQL index definitions differ after the rebuild')
        if {i['name']: dict(i['key']) for i in mongo.game_moves.list_indexes() if i['name'] in MONGO_DEFERRED} != expected_mongo:
            raise RuntimeError('MongoDB index definitions differ after the rebuild')
        ready, fingerprint = conn.execute(ID_SQL).fetchone()
        checks = {
            'ready_games': ready,
            'id_fingerprint_matches': fingerprint == ID_FINGERPRINT,
            'game_player_rows': conn.execute('SELECT count(*) FROM game_player').fetchone()[0],
            'game_moves_documents': mongo.game_moves.count_documents({}),
            'game_analysis_documents': mongo.game_analysis.count_documents({}),
            'missing_search_rows': {
                table: conn.execute(f"SELECT count(*) FROM games g WHERE g.import_state = 'ready' AND NOT EXISTS"
                                    f" (SELECT 1 FROM {table} t WHERE t.game_id = g.game_id)").fetchone()[0]
                for table in ('game_move_tokens', 'game_positions', 'game_endings', 'game_rating_sums')},
            'index_definitions_identical': True,
            'player_totals_rows': conn.execute('SELECT count(*) FROM v_player_totals').fetchone()[0],
        }
        problems = []
        if not smoke and (ready != GAMES or not checks['id_fingerprint_matches']):
            problems.append('ready games or ID fingerprint do not match the 1M demo set')
        if checks['game_moves_documents'] != ready:
            problems.append('game_moves count differs from ready games')
        if any(checks['missing_search_rows'].values()):
            problems.append('ready games without search rows')
        if checks['player_totals_rows'] == 0:
            problems.append('v_player_totals is empty (refresh failed)')
        # The importer refreshes v_player_totals after its last progress line
        rows = [r for r in progress if 'seconds' in r]
        refresh_seconds = (rows[-1]['seconds'] - rows[-2]['seconds']) if len(rows) >= 2 else None
        final = sizes(conn, mongo)
        settings = dict(conn.execute("SELECT name, setting FROM pg_settings WHERE name IN"
                                     " ('maintenance_work_mem', 'max_parallel_maintenance_workers', 'shared_buffers',"
                                     " 'work_mem')").fetchall())

    total = round(drop_seconds + import_seconds + build_seconds, 1)
    result = {
        'variant': args.variant,
        'database': name,
        'dataset': DATASET.name,
        'dataset_sha256': DATASET_SHA256,
        'games_limit': args.limit,
        'smoke_test': smoke,
        'finished_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'deferred_pg_indexes': PG_DEFERRED,
        'deferred_mongo_indexes': MONGO_DEFERRED,
        'drop_seconds': drop_seconds,
        'import_seconds': import_seconds,
        'index_build_seconds': build_seconds,
        'index_build_detail': build,
        'total_seconds': total,
        'valid': not problems,
        'problems': problems,
        'player_totals_refresh_seconds_approx': refresh_seconds,
        'refresh_note': 'Final importer seconds minus the previous progress line; includes the last batch, inside import_seconds',
        'limitations': ['default maintenance_work_mem and MongoDB index build memory (deferred builds not tuned)',
                        'one run per variant; OS file cache not cleared between runs',
                        'deferred variant runs ANALYZE after the rebuild (not timed)'],
        'progress': progress,
        'checks': checks,
        'sizes': final,
        'pg_settings': settings,
        'importer_settings': 'bulk_import.py defaults (workers = all cores, batch size 1000)',
        'machine': {'cores': os.cpu_count(), 'memory_bytes': int(subprocess.run(
            ['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True).stdout.strip() or 0)},
    }
    out = (Path(os.environ.get('BENCH_SMOKE_DIR', '/tmp')) if smoke else RESULTS) / f'deferred-index-load-{args.variant}.json'
    out.write_text(json.dumps(result, indent=2) + '\n')
    log('done', total_seconds=total, out=str(out), valid=not problems, problems=problems)
    if problems:
        sys.exit(1)


if __name__ == '__main__':
    main()
