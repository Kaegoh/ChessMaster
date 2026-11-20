# Bulk load PostgreSQL game metadata for index benchmarks only
# Skips legal move replay and MongoDB, so it is not a replacement for the importer

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'importer'))
from import_lichess import event_identity, number, optional, played_at, supplied_headers  # noqa: E402

CHUNK_BYTES = 8 * 1024 * 1024
MAX_GAME_BYTES = 1024 * 1024
SITE = re.compile(r'https://lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?')
PLAYER = re.compile(r'[A-Za-z0-9_-]{2,30}')
CONTROL = re.compile(r'([0-9]+)\+([0-9]+)')
RESULT_ONLY = re.compile(r'\s*(1-0|0-1|1/2-1/2|\*)\s*')
INT_MAX = 2147483647


def iter_games(stream):
    # Yield complete games split on Event headers
    pending = b''
    while True:
        chunk = stream.read(CHUNK_BYTES)
        if not chunk:
            break
        sections = (pending + chunk).split(b'\n[Event ')
        pending = b'[Event ' + sections[-1] if len(sections) > 1 else sections[0]
        for index, section in enumerate(sections[:-1]):
            game = section if index == 0 else b'[Event ' + section
            if len(game) > MAX_GAME_BYTES:
                raise ValueError('Game exceeds the bounded game size limit')
            if game.strip():
                yield game.strip()
    if pending.strip():
        yield pending.strip()


def parse(raw):
    # Apply the importer header rules without move replay
    headers = supplied_headers(raw)
    site = SITE.fullmatch(headers.get('Site', ''))
    if not site:
        raise ValueError('no lichess site id')
    if headers.get('Variant', 'Standard') not in ('Standard', 'Chess'):
        raise ValueError('non standard variant')
    if headers.get('SetUp') not in (None, '0', '1') or (headers.get('SetUp') == '1') != ('FEN' in headers):
        raise ValueError('setup or fen mismatch')
    for prefix in ('White', 'Black'):
        if not PLAYER.fullmatch(headers.get(prefix, '')):
            raise ValueError('unidentified player')
    if headers['White'].lower() == headers['Black'].lower():
        raise ValueError('same player both sides')
    result = headers.get('Result')
    if result not in ('1-0', '0-1', '1/2-1/2', '*'):
        raise ValueError('invalid result')
    movetext = raw.split('\n\n', 1)[1] if '\n\n' in raw else ''
    if RESULT_ONLY.fullmatch(movetext):
        raise ValueError('empty mainline')
    if not movetext.rstrip().endswith(result):
        raise ValueError('movetext result mismatch')
    eco = optional(headers, 'ECO')
    if eco is not None and not re.fullmatch(r'[A-E]\d{2}', eco):
        raise ValueError('invalid eco')
    control = optional(headers, 'TimeControl')
    numeric = CONTROL.fullmatch(control or '')
    base, increment = (int(numeric[1]), int(numeric[2])) if numeric else (None, None)
    if numeric and max(base, increment) > INT_MAX:
        raise ValueError('time control out of range')
    event = optional(headers, 'Event')
    rated = True if event and event.startswith('Rated ') else False if event and event.startswith('Casual ') else None
    canonical = raw.replace('\r\n', '\n').replace('\r', '\n').strip('\n') + '\n'
    players = [(color, headers[prefix], number(headers, prefix + 'Elo', True),
                number(headers, prefix + 'RatingDiff'), optional(headers, prefix + 'Title'),
                optional(headers, prefix + 'Country'))
               for color, prefix in (('white', 'White'), ('black', 'Black'))]
    return {
        'game_id': site[1], 'source_url': headers['Site'], 'result': result,
        'termination': optional(headers, 'Termination'), 'played_at': played_at(headers),
        'rated': rated, 'content_hash': hashlib.sha256(canonical.encode('utf-8')).hexdigest(),
        'analysis_available': '[%eval ' in movetext,
        'opening': (eco, optional(headers, 'Opening')), 'tournament': event_identity(event),
        'control': (control, base, increment), 'players': players,
    }


class Ids(dict):
    # Assign sequential ids on first sight
    def get_id(self, key, value=None):
        if key not in self:
            self[key] = (len(self) + 1, value)
        return self[key][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--dsn', required=True)
    parser.add_argument('--limit', type=int, default=10_000_000)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not args.archive.is_file() or args.limit < 1:
        parser.error('Archive must exist and limit must be positive')
    zstd = shutil.which('zstd')
    if not zstd:
        parser.error('zstd is required on PATH')

    games_conn = psycopg.connect(args.dsn)
    players_conn = psycopg.connect(args.dsn)
    for conn in (games_conn, players_conn):
        # Benchmark only: skip per row triggers, checked set based afterwards
        conn.execute('SET session_replication_role = replica')
        if conn.execute('SELECT count(*) FROM games').fetchone()[0]:
            raise SystemExit('games table is not empty, refusing to load')

    players, openings, tournaments, controls = Ids(), Ids(), Ids(), Ids()
    rejects, loaded, seen = Counter(), 0, 0
    started = time.time()
    reader = subprocess.Popen([zstd, '-dc', str(args.archive)], stdout=subprocess.PIPE)
    game_cols = ('game_id', 'source', 'source_url', 'result', 'termination', 'played_at', 'rated',
                 'opening_id', 'tournament_id', 'time_control_id', 'import_state', 'content_hash',
                 'analysis_available')
    with games_conn.cursor() as gc, players_conn.cursor() as pc, \
            gc.copy(f"COPY games ({','.join(game_cols)}) FROM STDIN") as games_copy, \
            pc.copy('COPY game_player (game_id,color,player_id,rating,rating_diff,title_at_game) FROM STDIN') as gp_copy:
        for blob in iter_games(reader.stdout):
            if seen >= args.limit:
                break
            seen += 1
            try:
                game = parse(blob.decode('utf-8'))
            except (ValueError, UnicodeDecodeError) as error:
                rejects[str(error)] += 1
                continue
            eco, name = game['opening']
            opening_id = openings.get_id(game['opening']) if name is not None else None
            tournament_id = tournaments.get_id(game['tournament']) if game['tournament'] else None
            notation = game['control'][0]
            control_id = controls.get_id(notation, game['control'][1:]) if notation else None
            games_copy.write_row((game['game_id'], 'lichess', game['source_url'], game['result'],
                                  game['termination'], game['played_at'], game['rated'], opening_id,
                                  tournament_id, control_id, 'ready', game['content_hash'],
                                  game['analysis_available']))
            for color, username, rating, diff, title, country in game['players']:
                player_id = players.get_id(username.lower(), (username, country))
                gp_copy.write_row((game['game_id'], color, player_id, rating, diff, title))
            loaded += 1
            if loaded % 1_000_000 == 0:
                print(f'{loaded:,} loaded, {time.time() - started:.0f}s', flush=True)
    reader.kill()
    stream_seconds = time.time() - started

    # Lookup tables with the ids already referenced
    with games_conn.cursor() as cur:
        with cur.copy('COPY players (player_id,source,lichess_id,username,country_code) FROM STDIN') as copy:
            for key, (pid, (username, country)) in players.items():
                copy.write_row((pid, 'lichess', key, username, country))
        with cur.copy('COPY opening (opening_id,eco,name) FROM STDIN') as copy:
            for (eco, name), (oid, _) in openings.items():
                copy.write_row((oid, eco, name))
        with cur.copy('COPY tournament (tournament_id,source,event_kind,source_tournament_id) FROM STDIN') as copy:
            for (kind, ident), (tid, _) in tournaments.items():
                copy.write_row((tid, 'lichess', kind, ident))
        with cur.copy('COPY time_control (time_control_id,notation,base_seconds,increment_seconds) FROM STDIN') as copy:
            for notation, (cid, (base, inc)) in controls.items():
                copy.write_row((cid, notation, base, inc))
        for table, column in (('players', 'player_id'), ('opening', 'opening_id'),
                              ('tournament', 'tournament_id'), ('time_control', 'time_control_id')):
            cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}','{column}'), "
                        f"(SELECT coalesce(max({column}),0)+1 FROM {table}), false)")
    games_conn.commit()
    players_conn.commit()

    report = {
        'source_games_read': seen, 'games_loaded': loaded, 'rejected': dict(rejects),
        'players': len(players), 'openings': len(openings), 'tournaments': len(tournaments),
        'time_controls': len(controls), 'stream_and_copy_seconds': round(stream_seconds),
        'total_seconds': round(time.time() - started),
    }
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
