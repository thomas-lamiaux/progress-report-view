import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from progress_viewer.checkout import DiffStats, SnapshotError, diff, snapshot


@unittest.skipUnless(shutil.which('git'), 'Git is optional')
class CheckoutTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git('init', '-q')
        self.write('.gitignore', 'ignored\n')
        self.write('existing edit', 'original\n')
        self.write('existing staged', 'original\n')
        self.write('delete.txt', 'delete me\n')
        self.write('committed.txt', 'original\n')
        self.git('add', '--all')
        self.git('commit', '-qm', 'Initial files')

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=.git/no-hooks',
                        '-C', str(self.root), *args], check=True, capture_output=True)

    def write(self, path, text):
        (self.root / path).write_bytes(text.encode('utf-8'))

    def test_diff_counts_net_changes_across_commit_and_dirty_files(self):
        self.write('existing edit', 'pre-existing edit\n')
        self.write('existing staged', 'pre-existing staged edit\n')
        self.git('add', '--', 'existing staged')
        before = snapshot(self.root)
        self.write('committed.txt', 'original\nnew line\n')
        self.git('add', '--', 'committed.txt')
        self.git('commit', '-qm', 'Commit during the job')
        (self.root / 'delete.txt').unlink()
        self.write('new café.txt', 'first\nsecond\n')
        self.write('ignored', 'leave this out\n')
        (self.root / 'new.bin').write_bytes(b'\x00\x01\x02')
        self.write('existing edit', 'temporary change\n')
        self.write('existing edit', 'pre-existing edit\n')
        index = self.root / '.git/index'
        prior_index = index.read_bytes()
        self.assertEqual(diff(before, snapshot(self.root)), DiffStats(4, 3, 1))
        self.assertEqual(index.read_bytes(), prior_index)

    def test_identical_snapshots_report_no_changes(self):
        self.write('existing edit', 'already edited\n')
        self.assertEqual(diff(snapshot(self.root), snapshot(self.root)).text(), 'No file changes')

    def test_file_directory_replacements_before_and_after_commit(self):
        path = self.root / 'committed.txt'
        original = snapshot(self.root)
        path.unlink()
        path.mkdir()
        child = path / 'nested'
        child.write_bytes(b'one\ntwo\n')
        expected = DiffStats(2, 2, 1)
        self.assertEqual(diff(original, snapshot(self.root)), expected)
        self.git('add', '--all')
        self.git('commit', '-qm', 'Replace file with directory')
        directory = snapshot(self.root)
        self.assertEqual(diff(original, directory), expected)
        child.unlink()
        path.rmdir()
        path.write_bytes(b'original\n')
        self.assertEqual(diff(directory, snapshot(self.root)), DiffStats(2, 1, 2))

    def test_requires_a_usable_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(SnapshotError):
                snapshot(Path(temp))
