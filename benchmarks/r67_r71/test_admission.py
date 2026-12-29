"""Private admission fixtures. Actions are recorded, never executed."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from . import admission as a, cases, record


PATCH = b'diff --git a/pkg/a.py b/pkg/a.py\n--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -1 +1 @@\n-pass\n+return 1\n'


class Decisions(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.position = 'D01/B'
        self.release = dict(input_sha256='1'*64, deps_sha256='2'*64, prompt='task',
                            scope='Python only', case_sha256='3'*64)
        self.policy = record.policy(dict(scope='test'))
        self.body = a.client_body(self.release, b'fixture', self.policy)
        cfg = dict(entry='mu run', model='deepseek-flash', effort='high', requests=70,
                   max_tokens=65536, timeout_ms=120000, check_fd=True, collector=True, store=True)
        version = dict(entry='mu run', executor_sha256='4'*64, source_sha256='5'*64,
                       config_sha256=a.object_digest(cfg), binary_sha256='6'*64, product_sha256='7'*64)
        audit = SimpleNamespace(versions={'B': version}, m=dict(policy=self.policy), stamps=set(),
                                calibrations={'D01': self.release}, allow_dispatch=Mock())
        self.votes = a.Decisions(audit, self.position, 1, self.body, manifest='5'*64, executor='4'*64,
                                 record=lambda kind, event: self.events.append((kind, event)))
        self.launch = dict(case_sha256='3'*64, input_sha256='1'*64, deps_sha256='2'*64,
                           config=cfg, manifest_sha256='5'*64, binary_sha256='6'*64, product_sha256='7'*64,
                           workspace_sha256='8'*64, channel_sha256='9'*64,
                           prompt_sha256=a.sha(b'task\n\nPython only'))

    def admit(self):
        self.assertTrue(self.votes.admit(cases._encode(self.launch)))
        self.assertEqual(self.votes.approve_body(self.position, 1, b'model'), a.sha(b'model'))

    def vote(self, n, tool, **args):
        return self.votes.authorize(dict(request=n, model=1, action=n-1, tool=tool, args=args), '1'*64)

    def test_exact_revision_and_separate_vote(self):
        self.admit()
        self.assertTrue(self.vote(2, 'bash', command='check', cwd='.'))
        self.assertFalse(self.vote(3, 'write_file', path='tests/a.py'))
        self.assertTrue(self.vote(4, 'apply_edits', path='pkg/a.py'))
        self.assertTrue(self.votes.export(PATCH))
        self.assertEqual([kind for kind, _ in self.events], ['launch','model','action','action','action','export'])
        with self.assertRaises(ValueError):
            self.votes.export(PATCH)
        with self.assertRaises(ValueError):
            self.votes.approve_body(self.position, 2, b'extra')

    def test_new_files_and_paths_require_approval(self):
        self.admit()
        self.assertTrue(self.vote(2, 'apply_edits', path='pkg/a.py'))
        self.assertFalse(self.votes.export(PATCH+PATCH.replace(b'a.py', b'b.py')))

    def test_new_file_in_real_git_no_index_format(self):
        import subprocess
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'a').mkdir()
            (root/'b').mkdir()
            (root/'b'/'new.py').write_text('ready = True\n')
            diff = subprocess.run(['git', 'diff', '--no-index', '--no-prefix', '--no-renames',
                                   '--no-ext-diff', '--no-textconv', '--', 'a', 'b'],
                                  cwd=root, stdout=subprocess.PIPE)
            self.assertEqual(diff.returncode, 1)
            self.assertEqual(a._diff_paths(diff.stdout), ['new.py'])
            self.assertFalse(a._diff_paths(diff.stdout.replace(b'+++ b/new.py', b'+++ b/other.py')))
            self.admit()
            self.assertTrue(self.vote(2, 'write_file', path='new.py'))
            self.assertTrue(self.votes.export(diff.stdout))

    def test_scope_denial_and_replay(self):
        self.admit()
        for i, path in enumerate(('user-notes.txt', './a.py', '../b.py', '.git/a.py', 'setup.py',
                                  'conftest.py', 'pkg/test_old.py', 'test/a.py'), 2):
            self.assertFalse(self.vote(i, 'write_file', path=path))
        with self.assertRaises(ValueError):
            self.vote(2, 'write_file', path='ok.py')
        self.assertFalse(self.votes.export(PATCH))

    def test_launch_and_proposal_drift(self):
        with self.assertRaises(ValueError):
            self.votes.approve_body(self.position, 1, b'before')
        with self.assertRaises(ValueError):
            self.votes.admit(cases._encode(dict(self.launch, product_sha256='0'*64)))

    def test_native_patch_needs_one_supported_target(self):
        patch = '*** Begin Patch\n*** Update File: pkg/a.py\n@@\n-pass\n+return 1\n*** End Patch'
        for name in ('tests/test_x.py', 'pkg/a.py'):
            vote = dict(tool='apply_patch', args=dict(input=patch.replace('pkg/a.py', name)))
            self.assertEqual(a._vote('codex', vote)[0], name == 'pkg/a.py')
            self.assertEqual(a._vote('pi', dict(tool='edit', args=dict(path=name)))[0], name == 'pkg/a.py')

    def test_each_changed_file_belongs_to_that_request(self):
        self.admit()
        calls, observations = [], []
        for req, path in enumerate(('a.py', 'b.py'), 2):
            self.assertTrue(self.vote(req, 'write_file', path=path))
            calls.append(dict(request=req, model=1, action=req-1, before_sha256='1'*64, approved=True))
            observations.append(dict(request=req, tool='write_file', arguments=cases._encode(dict(path=path)).decode()))
        result = dict(launch=self.launch, trace=dict(turns=[dict(calls=calls)]), observations=observations,
                      delivery=dict(patch=None), changes=[dict(request=2, files={'b.py': []})])
        with self.assertRaises(ValueError):
            self.votes.confirm(cases._encode(result))
