"""Run collection and independent reconstruction on inert local Git fixtures."""
from pathlib import Path
import hashlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import collect
import grade


class Collection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(HOME=tmp.name, PATH='/usr/bin:/bin', GIT_CONFIG_GLOBAL='/dev/null',
                        GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0', TMPDIR=tmp.name)
        self.repo = self.root/'client checkout'
        self.out = self.root/'private'
        self.out.mkdir(mode=0o700)
        self.clean = self.root/'clean'
        self.git('init', '-q', self.repo, cwd=self.root)
        (self.repo/'input').write_bytes(b'\0initial')
        self.commit('baseline')
        self.base = self.oid('HEAD')
        self.git('clone', '--no-local', '-qn', self.repo, self.clean, cwd=self.root)

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.repo, env=self.env)

    def oid(self, ref):
        return self.git('rev-parse', ref).decode().strip()

    def commit(self, message):
        self.git('add', '-A')
        self.git('-c', 'user.name=client', '-c', 'user.email=fixture@invalid',
                 'commit', '-qm', message, '--allow-empty')

    def edit(self):
        (self.repo/'input').write_bytes(b'\0after')
        (self.repo/'line').write_bytes(b'no final newline')
        self.commit('client change')

    def run_collection(self, *, base=None, out=None):
        script = collect.script(base or self.base)
        run = subprocess.run(['/bin/bash', '-eu', '-c', script, 'collect', self.repo, out or self.out],
                             env=self.env, cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        self.assertEqual((run.stdout, run.stderr), (b'', b''))
        return run.returncode

    def accept(self):
        return collect.read(self.base, self.run_collection(), self.out)

    def expect(self, reason):
        with self.assertRaisesRegex(collect.Unavailable, '^'+reason+'$'):
            self.accept()
        self.assertFalse((self.out/'collection/candidate.bundle').exists())

    def test_binary_client_commit_round_trip(self):
        self.edit()
        self.git('checkout', '-q', '--detach')
        tip, tree = self.oid('HEAD'), self.oid('HEAD^{tree}')
        diff = self.git('diff', '--binary', self.base, tip)
        (self.repo/'input').write_bytes(b'staged replacement')
        self.git('add', 'input')
        (self.repo/'input').write_bytes(b'unstaged replacement')
        (self.repo/'new').write_text('untracked')
        (self.repo/'.gitattributes').write_text('* -diff\n')
        self.git('config', 'diff.external', '/bin/false')
        self.git('config', 'color.ui', 'always')
        before = self.git('status', '--porcelain')
        delivery, bundle = self.accept()
        self.assertEqual(delivery, dict(base=self.base, tip=tip, tree=tree,
                         patch_sha256=grade.v.sha(diff), bundle_sha256=grade.v.sha(bundle)))
        self.assertEqual(self.oid('HEAD'), tip)
        self.assertEqual(self.git('status', '--porcelain'), before)
        self.assertEqual((self.repo/'input').read_bytes(), b'unstaged replacement')
        script = grade.commit_script(self.base[:7], delivery, bundle)
        subprocess.run(['/bin/bash','-eu','-c',script,'verify', self.clean,
                        self.out/'collection/candidate.bundle',self.root/'replay.patch'],
                       env=self.env, cwd=self.root, check=True, capture_output=True, timeout=15)
        self.assertEqual((self.root/'replay.patch').read_bytes(), diff)
        self.assertEqual(self.git('rev-parse','HEAD',cwd=self.clean).decode().strip(), self.base)

    def test_never_commit_staged_or_untracked_content(self):
        (self.repo/'input').write_bytes(b'changed')
        self.git('add', 'input')
        (self.repo/'new').write_text('untracked')
        self.expect('no_commit')
        self.assertEqual(self.oid('HEAD'), self.base)

    def test_empty_commit(self):
        self.commit('no changes')
        self.expect('empty_commit')

    def test_reversion_to_baseline_is_empty(self):
        self.edit()
        self.git('restore','--source='+self.base,'--staged','--worktree','.')
        self.commit('revert')
        self.expect('empty_commit')

    def test_unrelated_history(self):
        self.git('checkout', '-q', '--orphan', 'other')
        self.edit()
        self.expect('non_ancestor')

    def test_capacity_is_not_partial_delivery(self):
        self.edit()
        with patch.object(grade, 'BUNDLE_BYTES', 128):
            self.expect('bundle_capacity')

    def test_missing_base_or_nonrepo_is_execution_failure(self):
        invalid = 'a'*40
        self.assertNotEqual(self.run_collection(base=invalid), 0)
        with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
            collect.read(invalid, 1, self.out)
        with self.assertRaises(ValueError):
            collect.script('HEAD')
        self.repo = self.root/'empty'
        self.repo.mkdir()
        other = self.root/'separate'
        other.mkdir(mode=0o700)
        self.assertNotEqual(self.run_collection(out=other), 0)

    def test_missing_blob_is_not_a_delivery(self):
        self.edit()
        blob = self.oid('HEAD:line')
        (self.repo/'.git/objects'/blob[:2]/blob[2:]).unlink()
        self.expect('execution_failed')
        self.assertFalse((self.out/'collection/receipt.json').exists())

    def test_refuse_old_or_unconfirmed_results(self):
        self.edit()
        self.accept()
        self.assertNotEqual(self.run_collection(), 0)
        for code in (1, 12, -9, False):
            with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
                collect.read(self.base, code, self.out)
        with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
            collect.read('f'*40, 0, self.out)
        path = self.out/'collection/candidate.bundle'
        path.write_bytes(b'drift')
        with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
            collect.read(self.base, 0, self.out)

    def test_exact_fit_or_one_byte_too_long(self):
        self.edit()
        delivery, bundle = self.accept()
        for remaining in (0, -1):
            self.out = self.root/str(remaining)
            self.out.mkdir(mode=0o700)
            with patch.object(grade, 'BUNDLE_BYTES', len(bundle)+remaining):
                if remaining == 0:
                    self.assertEqual(self.accept(), (delivery, bundle))
                else:
                    self.expect('bundle_capacity')

    def test_read_only_snapshot_and_private_output(self):
        self.edit()
        # No index operations or project configuration are needed to read Git objects.
        (self.repo/'.git/index').write_bytes(b'invalid index')
        (self.repo/'input').write_bytes(b'uncommitted')
        paths = [self.repo, *self.repo.rglob('*')]
        modes = {p:p.stat().st_mode & 0o777 for p in paths}
        previous = {p:p.read_bytes() for p in paths if p.is_file()}
        try:
            for p, mode in modes.items():
                p.chmod(mode & ~0o222)
            delivery, _ = self.accept()
            self.assertEqual(delivery['tip'], self.oid('HEAD'))
            self.assertFalse((self.out/'collection').stat().st_mode & 0o077)
            self.assertEqual({p:p.read_bytes() for p in self.repo.rglob('*') if p.is_file()}, previous)
        finally:
            for p, mode in modes.items():
                p.chmod(mode)

    def test_symlink_or_missing_transfer_fails(self):
        self.edit()
        self.accept()
        target = self.out/'collection/candidate.bundle'
        saved = target.rename(self.root/'saved')
        with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
            collect.read(self.base, 0, self.out)
        target.symlink_to(saved)
        with self.assertRaisesRegex(collect.Unavailable, 'execution_failed'):
            collect.read(self.base, 0, self.out)

    def test_real_limit(self):
        (self.repo/'large').write_bytes(hashlib.shake_256(b'fixture').digest(grade.BUNDLE_BYTES+4096))
        self.commit('too large')
        self.expect('bundle_capacity')


if __name__ == '__main__':
    unittest.main()
