"""Use inert Git objects in a private fixture. No project, account, or model."""
from pathlib import Path
from unittest.mock import patch
import subprocess
import tempfile
import unittest

import grade


class Commit(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = dict(PATH='/usr/bin:/bin', HOME=str(self.root), GIT_CONFIG_NOSYSTEM='1')
        self.repo = self.root / 'source'
        self.git('init', '-q', str(self.repo), cwd=self.root)
        (self.repo/'input').write_bytes(b'\x00before')
        self.commit('before')
        self.base = self.git('rev-parse', 'HEAD').decode().strip()
        self.git('clone', '-q', '--no-local', str(self.repo), str(self.root/'clean'))
        (self.repo/'input').write_bytes(b'\x00after')
        (self.repo/'added').write_bytes(b'no newline')
        self.commit('after')
        (self.repo/'uncommitted').write_text('must not be delivered')
        self.tip = self.git('rev-parse', 'HEAD').decode().strip()
        self.tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        self.diff = self.git('diff', '--binary', self.base, 'HEAD')
        self.git('bundle', 'create', str(self.root/'candidate.bundle'), self.base+'..HEAD')
        self.bundle = (self.root/'candidate.bundle').read_bytes()

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.repo, env=self.env)

    def commit(self, text):
        self.git('add', '-A')
        self.git('-c', 'user.name=test', '-c', 'user.email=test@local', 'commit', '-qm', text)

    def verify(self, **changes):
        args = dict(base=self.base, tip=self.tip, tree=self.tree, patch_sha256=grade.v.sha(self.diff),
                    bundle_sha256=grade.v.sha(self.bundle))
        args.update(changes)
        script = grade.commit_script(self.base[:7], args, self.bundle)
        self.assertNotIn('git commit', script)
        self.assertNotIn('reference', script)
        return subprocess.run(['/bin/bash', '-eu', '-c', script, 'verify', 'clean', 'candidate.bundle', 'out'],
                              cwd=self.root, env=self.env, capture_output=True)

    def test_committed_binary_not_worktree(self):
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root/'out').read_bytes(), self.diff)
        self.assertNotIn(b'uncommitted', self.diff)
        self.assertEqual(self.git('status', '--porcelain', cwd=self.root/'clean'), b'')
        self.assertEqual(self.git('rev-parse', 'HEAD', cwd=self.root/'clean').decode().strip(), self.base)

    def test_wrong_input_or_no_new_commit(self):
        for edit in [dict(base='f'*40), dict(tip=self.base), dict(tip='short'),
                     dict(bundle_sha256='c'*64), dict(patch_sha256=grade.v.sha(b''))]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.verify(**edit)

    def test_receipt_rejects_a_control_or_changed_patch(self):
        from test_grade import Grade
        receipt = Grade()
        raw = receipt.receipt('oracle').replace(b'a'*40, self.base.encode())
        identity = dict(head=self.base, tree='b'*40, disk_sha256='e'*64, clean=True)
        delivery = dict(tip=self.tip, base=self.base, tree=self.tree, patch_sha256=grade.v.sha(b'changes'),
                        bundle_sha256=grade.v.sha(self.bundle))
        def check(program):
            line = f'JOB {grade.v.sha(program)} MEMORY_MIB 8192 CPUS 2\n'
            return grade.commit_receipt(line.encode()+raw, None, None, receipt.task, delivery, self.bundle, identity)
        with patch.object(grade, 'job', return_value=b'candidate') as generate:
            proof = check(b'candidate')
            self.assertEqual(proof['tip'], self.tip)
            generate.assert_called_once_with(None, None, receipt.task, 'commit', delivery=delivery, bundle=self.bundle)
            with self.assertRaises(ValueError):
                check(b'oracle')
            delivery['patch_sha256'] = 'f'*64
            with self.assertRaises(ValueError):
                check(b'candidate')

    def test_wrong_commit_or_tree(self):
        for key in ['tip', 'tree']:
            with self.subTest(key=key):
                self.assertNotEqual(self.verify(**{key:'e'*40}).returncode, 0)


if __name__ == '__main__':
    unittest.main()
