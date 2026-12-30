"""Temporary local repositories, with no guest, remote, or model."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import prepare_hosted, product_snapshot, trial_runner


SUPPORT = 'benchmarks/r67_r71/trial_guest.py'
SHARED = 'app/runtime/supervisor.py'


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(trial_runner, 'ROOT', self.root))
        self.enterContext(patch.object(trial_runner.trial_console, 'SOURCES', (SUPPORT,)))
        self.enterContext(patch.object(trial_runner, 'GRADER', (SHARED, 'other/grader.py')))
        self.git('init', '--quiet', '--template=')
        self.git('config', 'user.email', 'snapshot@example.invalid')
        self.git('config', 'user.name', 'Local fixture')
        self.git('config', 'core.filemode', 'true')
        self.files = {SUPPORT: (0o100644, b'guest'), SHARED: (0o100644, b'owner'),
                      'CMakeLists.txt': (0o100644, b'build'), 'app/main.c': (0o100644, b'B\0\n'),
                      'app/obsolete.c': (0o100644, b''), 'examples/main.c': (0o100644, b'example'),
                      'tests/fake_adapters.h': (0o100644, b'header')}
        for name, (_, data) in self.files.items():
            self.write(name, data)
        self.write('tests/outside.c', b'not a trial input')
        self.baseline = self.commit()

    def git(self, *args):
        return prepare_hosted._git(self.root, *args)

    def write(self, name, data):
        path = self.root/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)

    def commit(self):
        self.git('add', '--all')
        self.git('commit', '--quiet', '--no-gpg-sign', '-m', 'Synthetic input')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def test_alternate_commits_without_reading_current_product(self):
        (self.root/'app/obsolete.c').unlink()
        self.write('app/main.c', b'C')
        self.write('host/more.c', b'new')
        (self.root/'host/more.c').chmod(0o755)
        candidate = self.commit()
        self.write('app/main.c', b'uncommitted')
        self.write('env/untracked', b'untracked')
        trusted = self.files | {'app/main.c': (0o100644, b'worktree')}
        self.git('replace', self.baseline, candidate)
        expected = dict(self.files)
        del expected['app/obsolete.c']
        expected['app/main.c'] = (0o100644, b'C')
        expected['host/more.c'] = (0o100755, b'new')
        for commit, files in ((self.baseline, self.files), (candidate, expected), (self.baseline, self.files)):
            self.assertEqual(product_snapshot.sources(commit, trusted=trusted), files)
        self.assertEqual(trusted['app/main.c'][1], b'worktree')

    def test_reject_support_drift_including_shared_runtime(self):
        for name in (SUPPORT, SHARED):
            for change in (None, (0o100644, b'drift'), (0o100755, self.files[name][1])):
                trusted = dict(self.files)
                if change is None:
                    del trusted[name]
                else:
                    trusted[name] = change
                with self.subTest(name=name, change=change), self.assertRaises(ValueError):
                    product_snapshot.sources(self.baseline, trusted=trusted)
        (self.root/SUPPORT).unlink()
        with self.assertRaises(ValueError):
            product_snapshot.sources(self.commit(), trusted=self.files)

    def test_reject_link_in_commit_even_after_worktree_repair(self):
        target = self.root/'app/main.c'
        target.unlink()
        target.symlink_to('obsolete.c')
        linked = self.commit()
        target.unlink()
        target.write_bytes(b'fixed')
        with self.assertRaises(ValueError):
            product_snapshot.sources(linked, trusted=self.files)

    def test_stale_support_snapshot_cannot_hide_a_worktree_change(self):
        self.write(SHARED, b'changed after measurement')
        with self.assertRaises(ValueError):
            product_snapshot.sources(self.baseline, trusted=self.files)

    def test_damaged_batch_does_not_fall_back_to_local_bytes(self):
        oid = self.git('rev-parse', 'HEAD:app/main.c').strip()
        tree = {'app/main.c': (0o100644, oid)}
        packet = oid + b' blob 3\nB\0\n\n'
        for reply in (packet[:-1], packet.replace(b'B', b'C'), packet + b'extra'):
            with patch.object(product_snapshot.subprocess, 'check_output', return_value=reply):
                with self.assertRaises(ValueError):
                    product_snapshot._blobs(tree)

    def test_only_complete_commit_objects(self):
        tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        for value in ('HEAD', self.baseline[:12], '0'*40, tree):
            with self.subTest(value=value), self.assertRaises(ValueError):
                product_snapshot.sources(value, trusted=self.files)
