import copy
import io
import sys
import unittest
from pathlib import Path

import chess.pgn
import endgames
import import_lichess as importer


class ImportValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = Path(sys.argv[-1])
        cls.game, cls.raw = next(importer.read_records(cls.sample, 1, 1024 * 1024))

    def changed(self, old, new):
        raw = self.raw.replace(old, new, 1)
        game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
        return importer.prepare(game, raw)

    def test_line_endings_have_the_same_identity(self):
        first = importer.prepare(self.game, self.raw)
        second = importer.prepare(self.game, self.raw.replace('\n', '\r\n'))
        self.assertEqual(first[0]['content_hash'], second[0]['content_hash'])

    def test_comments_are_part_of_the_identity(self):
        first = importer.prepare(self.game, self.raw)
        second = self.changed('1. d4', '1. d4 {source annotation}')
        self.assertNotEqual(first[0]['content_hash'], second[0]['content_hash'])
        self.assertIn('source annotation', second[4]['original_pgn'])

    def test_mismatched_result_is_rejected(self):
        with self.assertRaises(ValueError):
            self.changed('[Result "1-0"]', '[Result "0-1"]')

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            self.changed('https://lichess.org/', 'https://example.org/')

    def test_missing_player_is_rejected(self):
        with self.assertRaises(ValueError):
            self.changed('[White "Pazividi"]', '[White "?"]')

    def test_duplicate_headers_are_rejected(self):
        with self.assertRaises(ValueError):
            self.changed('[Result "1-0"]', '[Result "1-0"]\n[Result "1-0"]')

    def test_record_size_is_bounded(self):
        with self.assertRaises(ValueError):
            next(importer.read_records(self.sample, 1, 32))

    def test_move_count_is_bounded(self):
        with self.assertRaises(ValueError):
            importer.prepare(self.game, self.raw, max_moves=1)

    def test_empty_mainline_is_kept(self):
        headers = self.raw.strip('\n').split('\n\n')[0]
        raw = headers + '\n\n1-0\n'
        game = chess.pgn.read_game(io.StringIO(raw), Visitor=importer.SourceBuilder)
        prepared = importer.prepare(game, raw)
        self.assertEqual(prepared[0]['result'], '1-0')
        self.assertEqual(prepared[4]['moves'], [])
        self.assertIsNone(prepared[5])

    def test_ending_flag_follows_the_final_position(self):
        headers = self.raw.strip('\n').split('\n\n')[0]
        headers = '\n'.join(line for line in headers.split('\n') if not line.startswith('[Result '))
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
        for game, raw in importer.read_records(self.sample, 200, 1024 * 1024):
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
        sys.exit('Usage: python test_import_lichess.py path/to/sample.pgn')
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ImportValidationTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
