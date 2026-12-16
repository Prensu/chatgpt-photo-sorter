"""Disposable-file tests for in-place sorting; no real Codex or system Trash."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import apply as exporter
import common
import move_files
import server
from label_chatgpt import signature


class InPlaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'photos'
        self.source.mkdir()
        self.data = self.root / 'data'
        self.labels = self.root / 'labels.json'
        self.cats = common.categories()
        self.category = self.source / 'Travel and nature'
        self.category.mkdir()
        self.original = self.source / 'a.jpg'
        self.original.write_bytes(b'original')
        self.existing = self.category / 'a.jpg'
        self.existing.write_bytes(b'existing')
        self.dupe = self.source / 'nested' / 'copy.jpg'
        self.dupe.parent.mkdir()
        self.dupe.write_bytes(b'original')
        self.records = [
            {'id': i, 'path': str(p), 'name': p.name, 'kind': 'photo', 'bytes': p.stat().st_size,
             'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
            for i, p in enumerate([self.original, self.dupe], 1)
        ]
        common.save(self.data / 'inventory.json', self.records)
        common.save(self.data / 'dupes.json', [{'keep': 1, 'dupes': [2], 'type': 'exact'}])
        common.save(self.data / 'source.json', {'source': str(self.source), 'limit': 0, 'in_place': True})
        common.save(self.labels, {'signature': signature(self.records, self.cats), 'labels': {'1': 'travel', '2': 'travel'}})
        for module, name, value in [(exporter, 'DATA', self.data), (exporter, 'LABELS', self.labels), (server, 'DATA', self.data)]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_sort(self):
        exporter.apply(str(self.source), 'inplace')

    def test_scan_excludes_categories_and_review(self):
        review = self.source / '_Review' / 'duplicates'
        review.mkdir(parents=True)
        (review / 'old.jpg').write_bytes(b'old')
        self.assertEqual(set(common.media_files(self.source, in_place=True)), {str(self.original), str(self.dupe)})
        self.assertEqual(len(list(common.media_files(self.source))), 4)

    def test_inplace_moves_originals_duplicate_collision_and_undo(self):
        inode = self.original.stat().st_ino
        (self.source / 'sorted.csv').write_text('user data')
        self.run_sort()
        target = self.category / 'a__2.jpg'
        review = self.source / '_Review/duplicates/copy.jpg'
        self.assertEqual(target.stat().st_ino, inode)
        self.assertEqual(self.existing.read_bytes(), b'existing')
        self.assertEqual(review.read_bytes(), b'original')
        self.assertFalse(self.original.exists())
        self.assertFalse(self.dupe.exists())
        self.assertEqual((self.source / 'sorted.csv').read_text(), 'user data')
        self.assertEqual(server.state()['sort_mode'], 'inplace')
        self.assertTrue(server.state()['undo_available'])
        self.assertEqual(server.record_path(self.records[0]), str(target))
        with self.assertRaisesRegex(ValueError, 'Undo'):
            self.run_sort()
        self.assertEqual(server.undo_current(), {'restored': 2, 'conflicts': []})
        self.assertEqual(self.original.stat().st_ino, inode)
        self.assertEqual(self.dupe.read_bytes(), b'original')
        self.assertFalse(target.exists())
        self.assertFalse(review.exists())
        self.assertFalse(server.state()['undo_available'])
        self.assertTrue(list(self.source.glob('.sorter-moves.jsonl.undone-*')))
        self.run_sort()  # successful undo permits a fresh in-place sort

    def test_trash_uses_system_command_and_undo_reports_missing(self):
        self.run_sort()
        with patch('move_files.shutil.which', return_value='/usr/bin/gio'), patch('move_files.subprocess.run') as run:
            move_files.trash(self.source, 2)
            target = self.source / '_Review/duplicates/copy.jpg'
            self.assertEqual(run.call_args.args[0], ['/usr/bin/gio', 'trash', '--', str(target)])
            # Simulate a successful Trash operation without touching the real system Trash.
            moved = self.root / 'mock-trash.jpg'
            target.rename(moved)
        self.assertTrue(server.undo_current()['conflicts'])
        moved.rename(target)
        self.assertEqual(server.undo_current()['conflicts'], [])

    def test_separate_modes_and_consent(self):
        with self.assertRaises(ValueError):
            common.output_path(self.source, str(self.source))
        with self.assertRaises(ValueError):
            exporter.apply(str(self.source), 'move')
        args = {'source': str(self.source), 'dest': str(self.source), 'consent': True, 'sort_mode': 'inplace'}
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            server.sort_all(args)
        with self.assertRaisesRegex(ValueError, 'full sort'):
            server.sort_all({**args, 'move_consent': True, 'limit': 20})
        with self.assertRaisesRegex(ValueError, 'selected source'):
            server.sort_all({**args, 'move_consent': True, 'dest': str(self.root / 'other')})

    def test_copy_and_move_to_separate_folder(self):
        common.save(self.data / 'source.json', {'source': str(self.source), 'limit': 0})
        copy = self.root / 'copy'
        exporter.apply(str(copy), 'copy')
        self.assertTrue(self.original.exists())
        self.assertEqual((copy / 'Travel and nature/a.jpg').read_bytes(), b'original')
        dest = self.root / 'move'
        exporter.apply(str(dest), 'move')
        self.assertFalse(self.original.exists())
        self.assertEqual((dest / 'Travel and nature/a.jpg').read_bytes(), b'original')
        self.assertEqual(server.undo_current()['conflicts'], [])
        self.assertTrue(self.original.exists())

    def test_server_dispatches_in_place_scan(self):
        args = {'source': str(self.source), 'dest': str(self.source), 'consent': True,
                'sort_mode': 'inplace', 'move_consent': True}
        with patch.object(server, 'check_login'), patch.object(server.threading, 'Thread') as thread, patch.object(server, 'job', dict(server.job)):
            server.sort_all(args)
            self.assertEqual(server.job['sort_mode'], 'inplace')
            self.assertEqual(server.job['dest'], str(self.source))
            body = thread.call_args.kwargs['target']
            with patch.object(server.subprocess, 'Popen') as popen:
                proc = popen.return_value.__enter__.return_value
                proc.stdout = []
                proc.returncode = 0
                body()
                commands = [call.args[0] for call in popen.call_args_list]
                self.assertIn('--in-place', commands[0])
                self.assertEqual(commands[-1][-2:], [str(self.source), 'inplace'])

    def test_no_overwrite_on_undo(self):
        self.run_sort()
        self.original.write_bytes(b'new unrelated photo')
        self.assertTrue(server.undo_current()['conflicts'])
        self.assertEqual(self.original.read_bytes(), b'new unrelated photo')
        self.assertEqual((self.category / 'a__2.jpg').read_bytes(), b'original')
        self.assertTrue(server.state()['undo_available'])

    def test_symlink_destination_rejected(self):
        self.existing.unlink()
        self.category.rmdir()
        outside = self.root / 'outside'
        outside.mkdir()
        self.category.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'link'):
            self.run_sort()
        self.assertEqual(list(outside.iterdir()), [])
        self.assertTrue(self.original.exists())


if __name__ == '__main__':
    unittest.main()
