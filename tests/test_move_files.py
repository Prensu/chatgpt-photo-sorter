import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from move_files import create_journal, execute, undo, trash, JOURNAL

class MoveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.src = root / 'source'; self.src.mkdir()
        self.dest = root / 'sorted'; self.dest.mkdir()
        self.a = self.src / 'photo.jpg'; self.a.write_bytes(b'photo-data')
        self.b = self.dest / '_Review' / 'duplicates' / 'photo.jpg'; self.b.parent.mkdir(parents=True)
        self.entry = {'id': 1, 'source': str(self.a), 'target': str(self.b), 'sha256': hashlib.sha256(b'photo-data').hexdigest()}
    def plan(self, convert=False):
        create_journal(self.src, self.dest, [self.entry], convert=convert)
    def test_move_undo(self):
        inode = self.a.stat().st_ino
        self.plan(); execute(self.dest)
        self.assertFalse(self.a.exists()); self.assertEqual(self.b.stat().st_ino, inode)
        self.assertEqual(undo(self.dest), {'restored': 1, 'conflicts': []})
        self.assertTrue(self.a.exists()); self.assertFalse(self.b.exists())
    def test_collision_preflight(self):
        self.b.write_bytes(b'other')
        with self.assertRaises(ValueError): self.plan()
        self.assertEqual(self.a.read_bytes(), b'photo-data'); self.assertEqual(self.b.read_bytes(), b'other')
    def test_undo_collision(self):
        self.plan(); execute(self.dest); self.a.write_bytes(b'other')
        self.assertTrue(undo(self.dest)['conflicts']); self.assertEqual(self.a.read_bytes(), b'other'); self.assertTrue(self.b.exists())
    def test_changed_source(self):
        self.a.write_bytes(b'bad')
        with self.assertRaises(ValueError): self.plan()
        self.assertFalse((self.dest / JOURNAL).exists())
    def test_convert_existing(self):
        self.b.write_bytes(self.a.read_bytes()); self.plan(True); execute(self.dest)
        self.assertFalse(self.a.exists()); self.assertEqual(self.b.read_bytes(), b'photo-data')
        self.assertEqual(undo(self.dest)['restored'], 1)
    def test_convert_mismatch(self):
        self.b.write_bytes(b'wrong')
        with self.assertRaises(ValueError): self.plan(True)
        self.assertTrue(self.a.exists())
    def test_interrupted_link(self):
        self.plan(); os.link(self.a, self.b)
        self.assertFalse(undo(self.dest)['conflicts']); self.assertTrue(self.a.exists()); self.assertFalse(self.b.exists())
    def test_missing_target(self):
        self.plan(); execute(self.dest); self.b.unlink()
        self.assertTrue(undo(self.dest)['conflicts'])
    def test_trash_calls_gio_only(self):
        self.plan(); execute(self.dest)
        with patch('move_files.shutil.which', return_value='/usr/bin/gio'), patch('move_files.subprocess.run') as run:
            trash(self.dest, 1)
            self.assertEqual(run.call_args.args[0], ['/usr/bin/gio', 'trash', '--', str(self.b)])
        self.assertTrue(self.b.exists())
    def test_trash_unavailable(self):
        self.plan(); execute(self.dest)
        with patch('move_files.shutil.which', return_value=None):
            with self.assertRaises(ValueError): trash(self.dest, 1)
        self.assertTrue(self.b.exists())

if __name__ == '__main__': unittest.main()
