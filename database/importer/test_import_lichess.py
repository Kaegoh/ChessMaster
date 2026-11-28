import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import chess.pgn
import endgames
import import_lichess as importer


RECORDS = 200  # records read from the sample; every test works on these alone
RESULTS = ('1-0', '0-1', '1/2-1/2')


def sample_records(path, directory):
    # Plain PGN is read as is; a .zst archive is streamed and only its first complete records are kept
    if path.suffix != '.zst':
        return path
    zstd = shutil.which('zstd')
    if not zstd:
        sys.exit('zstd is required on PATH to read a .zst sample')
    out = Path(directory) / 'sample.pgn'
    events = 0
    with subprocess.Popen([zstd, '-dc', '--long=31', str(path)], stdout=subprocess.PIPE) as reader, \
            out.open('wb') as target:
        for line in reader.stdout:
            if line.startswith(b'[Event '):
                events += 1
                if events > RECORDS:
                    break
            target.write(line)
        reader.kill()
    return out


def base_record(path):
    # First game that every edit below applies to: decisive or drawn, with moves, no title, country or evaluations
    for game, raw in importer.read_records(path, RECORDS, 1024 * 1024):
        headers = importer.supplied_headers(raw)
        if (headers.get('Result') in RESULTS and game.next() is not None and '%eval' not in raw
                and not any(name in headers for name in ('WhiteTitle', 'WhiteCountry'))):
            return game, raw
    raise unittest.SkipTest(f'No suitable game in the first {RECORDS} records')


class ImportValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.sample = sample_records(Path(sys.argv[-1]), cls.directory.name)
        cls.game, cls.raw = base_record(cls.sample)
        cls.result = importer.supplied_headers(cls.raw)['Result']

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def changed(self, pattern, replacement):
        # Applies one edit to the record; an edit that matches nothing fails instead of passing silently
        raw, count = re.subn(pattern, replacement, self.raw, count=1)
        self.assertEqual(count, 1, f'Edit did not apply: {pattern}')
        game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
        return importer.prepare(game, raw)

    def headers(self):
        return self.raw.strip('\n').split('\n\n')[0]

    def test_line_endings_have_the_same_identity(self):
        first = importer.prepare(self.game, self.raw)
        second = importer.prepare(self.game, self.raw.replace('\n', '\r\n'))
        self.assertEqual(first[0]['content_hash'], second[0]['content_hash'])

    def test_comments_are_part_of_the_identity(self):
        first = importer.prepare(self.game, self.raw)
        # Annotation after the first move of the movetext
        second = self.changed(r'(\n\n1\.\s*\S+)', r'\1 {source annotation}')
        self.assertNotEqual(first[0]['content_hash'], second[0]['content_hash'])
        self.assertIn('source annotation', second[4]['original_pgn'])

    def test_mismatched_result_is_rejected(self):
        with self.assertRaises(ValueError):
            other = '0-1' if self.result != '0-1' else '1-0'
            self.changed(r'\[Result "[^"]*"\]', f'[Result "{other}"]')

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            self.changed(r'https://lichess\.org/', 'https://example.org/')

    def test_missing_player_is_rejected(self):
        with self.assertRaises(ValueError):
            self.changed(r'\[White "[^"]*"\]', '[White "?"]')

    def test_duplicate_headers_are_rejected(self):
        with self.assertRaises(ValueError):
            self.changed(r'(\[Result "[^"]*"\])', r'\1\n\1')

    def test_record_size_is_bounded(self):
        with self.assertRaises(ValueError):
            next(importer.read_records(self.sample, 1, 32))

    def test_move_count_is_bounded(self):
        with self.assertRaises(ValueError):
            importer.prepare(self.game, self.raw, max_moves=1)

    def test_empty_mainline_is_kept(self):
        raw = self.headers() + f'\n\n{self.result}\n'
        game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
        prepared = importer.prepare(game, raw)
        self.assertEqual(prepared[0]['result'], self.result)
        self.assertEqual(prepared[4]['moves'], [])
        self.assertIsNone(prepared[5])

    def test_ending_flag_follows_the_final_position(self):
        headers = '\n'.join(line for line in self.headers().split('\n') if not line.startswith('[Result '))
        # Fool's mate played out, and the same mate given as a custom start with no moves
        mate_fen = 'rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3'
        cases = [
            (headers + '\n[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1\n', True),
            (headers + f'\n[Result "0-1"]\n[SetUp "1"]\n[FEN "{mate_fen}"]\n\n0-1\n', True),
            (headers + '\n[Result "1-0"]\n\n1-0\n', False),
        ]
        for raw, expected in cases:
            game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
            self.assertIs(importer.prepare(game, raw)[7]['ends_in_mate'], expected)

    def test_move_documents_are_version_2_with_an_endgame(self):
        # Every record of the sample: schema_version 2, and the stored endgame (from the replayed board) equals
        # what the backfill derives from the last move alone
        labelled = 0
        for game, raw in importer.read_records(self.sample, RECORDS, 1024 * 1024):
            doc = importer.prepare(game, raw)[4]
            self.assertEqual(doc['schema_version'], 2)
            last = doc['moves'][-1] if doc['moves'] else None
            self.assertEqual(doc['endgame'], endgames.game_endgame(doc['initial_fen'], last))
            if doc['endgame'] is not None:
                self.assertIn(doc['endgame']['family'], endgames.FAMILIES)
                labelled += 1
        self.assertGreater(labelled, 0)

    def test_stored_version_1_document_is_not_a_conflict(self):
        new = importer.prepare(self.game, self.raw)[4]
        old = {key: value for key, value in new.items() if key != 'endgame'}
        old['schema_version'] = 1
        self.assertTrue(importer.same_document(old, new))
        self.assertFalse(importer.same_document(dict(old, original_pgn='x'), new))

    def test_missing_observations_remain_missing(self):
        prepared = importer.prepare(self.game, self.raw)
        self.assertIsNone(prepared[1][0]['country_code'])
        self.assertIsNone(prepared[1][0]['title_at_game'])
        self.assertIsNone(prepared[5])


if __name__ == '__main__':
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        sys.exit('Usage: python test_import_lichess.py path/to/sample.pgn (or .pgn.zst)')
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ImportValidationTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
