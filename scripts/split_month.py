# Select an evenly spaced subset of games from a monthly Lichess archive

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path

CHUNK_BYTES = 8 * 1024 * 1024
MAX_GAME_BYTES = 256 * 1024
DATE = re.compile(rb'^\[UTCDate "([^"]*)"\]$', re.MULTILINE)
SITE = re.compile(rb'^\[Site "https://lichess\.org/([A-Za-z0-9]{8})"\]$', re.MULTILINE)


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
        if len(pending) > MAX_GAME_BYTES:
            raise ValueError('Game exceeds the bounded game size limit')
    if pending.strip():
        yield pending.strip()


def selected(index, target, total):
    # True when index crosses the next evenly spaced boundary
    return (index + 1) * target // total > index * target // total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--target', type=int, default=10_000_000)
    parser.add_argument('--total', type=int, required=True,
                        help='Known game count of the source archive')
    parser.add_argument('--level', type=int, default=6)
    args = parser.parse_args()

    # Validate arguments
    if not args.archive.is_file():
        parser.error('Archive not found')
    if not 0 < args.target <= args.total:
        parser.error('Target must be positive and not exceed total')
    if args.output.exists():
        parser.error('Output already exists, refusing to overwrite')
    if not 1 <= args.level <= 19:
        parser.error('Level must be between 1 and 19')
    zstd = shutil.which('zstd')
    if not zstd:
        parser.error('zstd is required on PATH')

    partial = args.output.with_suffix(args.output.suffix + '.partial')
    reader = subprocess.Popen([zstd, '-dc', '--long=31', str(args.archive)],
                              stdout=subprocess.PIPE)
    out = open(partial, 'wb')
    writer = subprocess.Popen([zstd, '-q', f'-{args.level}', '-T0', '-c'],
                              stdin=subprocess.PIPE, stdout=out)

    days, written, seen = Counter(), 0, 0
    ids = hashlib.sha256()
    started = time.time()
    try:
        for index, game in enumerate(iter_games(reader.stdout)):
            seen = index + 1
            if not selected(index, args.target, args.total):
                continue
            site = SITE.search(game)
            date = DATE.search(game)
            if not site or not date:
                raise ValueError(f'Game {index} lacks a Lichess Site or UTCDate')
            writer.stdin.write(game + b'\n\n')
            days[date.group(1).decode()] += 1
            ids.update(site.group(1) + b'\n')
            written += 1
            if written % 1_000_000 == 0:
                print(f'{written:,} written, {seen:,} read, '
                      f'{time.time() - started:.0f}s', flush=True)
        writer.stdin.close()
        if writer.wait() != 0 or reader.wait() != 0:
            raise RuntimeError('zstd exited with an error')
    except BaseException:
        reader.kill()
        writer.kill()
        out.close()
        partial.unlink(missing_ok=True)
        raise
    out.close()

    # Confirm the source count matched the declared total
    if seen != args.total or written != args.target:
        partial.unlink(missing_ok=True)
        raise SystemExit(f'Count mismatch: read {seen}, wrote {written}')
    partial.rename(args.output)

    manifest = {
        'source': args.archive.name,
        'source_games': seen,
        'selected_games': written,
        'method': 'evenly spaced: game i kept when floor((i+1)*target/total) > floor(i*target/total)',
        'per_utc_day': dict(sorted(days.items())),
        'game_id_list_sha256': ids.hexdigest(),
        'output_bytes': args.output.stat().st_size,
        'seconds': round(time.time() - started),
    }
    manifest_path = args.output.with_name(args.output.name.split('.')[0] + '.manifest.json')
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'per_utc_day'}, indent=2))


if __name__ == '__main__':
    main()
