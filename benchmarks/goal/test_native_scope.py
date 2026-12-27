"""Desktop approval tests. All arguments are inert strings, never commands to run."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.native_scope import classify, Scope
from goal.journal import v
from clients import native_frames


TASK = b'Public diagnostic'
OPEN = (1, 0, 0, 0, b'open', TASK)
ALL = frozenset({'open', 'read', 'write', 'execute', 'git'})


def raw(**args):
    return v.canonical(args).encode()


def script(command):
    return raw(command=command, cwd='.')


class Classification(unittest.TestCase):
    def test_discovery_within_public_root(self):
        for directory in ('.', './', '././src', 'tests/unit'):
            self.assertEqual(classify(b'find_paths', raw(directory=directory, pattern='**/*.py')), 'search')
            self.assertEqual(classify(b'search_text', raw(directory=directory, query='查找', file_pattern='*')),
                             'search')
        for directory in ('', '/src', '../dir', './.git', 'sub/..', 'sub//a', 'a'*1024):
            self.assertEqual(classify(b'find_paths', raw(directory=directory, pattern='*')), 'deny')
        for pattern in ('', '**/', 'src/*.py', '**/a/b', '字'*86):
            self.assertEqual(classify(b'find_paths', raw(directory='.', pattern=pattern)), 'deny')
        for query in ('', 'a\rb', '\0', '\n', 'x'*257):
            self.assertEqual(classify(b'search_text', raw(directory='.', query=query, file_pattern='*')), 'deny')
        self.assertEqual(classify(b'search_text', raw(directory='.', query='x', file_pattern='**/*')), 'deny')

    def test_truncated_output_requires_its_own_page_grant(self):
        job = dict(job='ab01'*4, stream='stdout', limit=4096)
        for offset in (0, dict(find='failed', **{'from': 0})):
            args = raw(**job, offset=offset)
            self.assertEqual(classify(b'read_job', args), 'log')
            for extra, expected in [(set(), b'deny'), ({'log'}, b'approve')]:
                with patch('time.time_ns', return_value=1000):
                    grant = Scope('8', 'R34/D1/A', TASK, deadline_ms=500000, grants=ALL | extra)
                    self.assertEqual(grant(*OPEN), b'open')
                    self.assertEqual(grant(3, 2, 1, 1, b'read_job', args), expected)
        for wrong in (dict(limit=4097), dict(stream='all'), dict(offset=-1), dict(job='ab')):
            self.assertEqual(classify(b'read_job', raw(**dict(job, offset=0) | wrong)), 'deny')

    def test_native_arguments(self):
        path = 'src/one.py'
        self.assertEqual(classify(b'read_file', raw(path=path, offset=0, length=24576)), 'read')
        self.assertEqual(classify(b'write_file', raw(path=path, content='', overwrite=False)), 'write')
        self.assertEqual(classify(b'apply_edits', raw(path=path, edits=[dict(old_text='α', new_text='')])), 'write')
        self.assertEqual(classify(b'read_evidence', raw(source_revision=11, record=2)), 'evidence')
        for name, args in ((b'read_job', b'{}'), (b'open', TASK), (b'bash', b'{"cwd":".","cwd":".","command":"ls"}'),
                           (b'bash', raw(cwd='src', command='ls')), (b'bash', raw(cwd='.', command='ls', extra=False)),
                           (b'write_file', raw(path=path, content='new', overwrite=0)),
                           (b'read_file', raw(path=path, offset=False, length=1)),
                           (b'read_file', raw(path=path, offset=0, length=24577)),
                           (b'apply_edits', raw(path=path, edits=[dict(old_text='', new_text='')])),
                           (b'write_file', raw(path=path, content='\0', overwrite=True)),
                           (b'apply_edits', b'['*2000+b']'*2000)):
            self.assertEqual(classify(name, args), 'deny')
        for bad in ('.git/index', '/src/a', '..', 'x/../a', 'x//a', 'x/.', 'x\\y', 'x\0', 'x\n', 'a'*1024):
            self.assertEqual(classify(b'write_file', raw(path=bad, content='x', overwrite=True)), 'deny')

    def test_only_worktree_execution(self):
        for command in ('git status --porcelain', 'git diff --stat && git diff -- src/one.py',
                        "rg -n 'example\\(' tests | head -40", 'ls -la', "sed -n '2,12p' file",
                        'python -m pytest tests -q 2>&1 | tail -20', 'npm run build', 'npm test -- --runInBand',
                        'go test ./...', 'go build ./...', 'python3 -m py_compile file.py'):
            self.assertEqual(classify(b'bash', script(command)), 'execute', command)
        for command in ('git push', 'git add x && pytest', 'git commit -m "message" ; ls',
                        'git commit --amend -m "change"', 'git -c alias.example=x status', 'cat ../other',
                        'cat /outside', 'git add .git/config', 'git commit -m "change $MESSAGE"',
                        'git\u00a0add file', 'git add -- ../file', 'git add ./../file',
                        'git add file > output', 'git add x && git add y && git commit -m "two"',
                        'git add x || git commit -m x', 'git add x && git commit -m "x" && echo done',
                        'git commit -m "x" && git commit -m "y"'):
            self.assertNotIn(classify(b'bash', script(command)), ('execute', 'git'), command)

    def test_independent_git_delivery(self):
        for command in ('git add -- src/a src/b', 'git add .', 'git add -A', 'git add -u', 'git add ./src/',
                        'git commit -m "Update parser"', "git add a b && git commit -qm 'Update: a & b'",
                        "git add -- src/a && git commit -m 'Update' && git rev-parse HEAD",
                        "git commit -am 'Update'"):
            self.assertEqual(classify(b'bash', script(command)), 'git', command)


class Vote(unittest.TestCase):
    def setUp(self):
        self.now = self.enterContext(patch('time.time_ns', return_value=1000_000_000))

    def scope(self, grants=ALL, reviewer=None):
        return Scope('123', 'R34/D1/A', TASK, deadline_ms=5000, grants=grants, reviewer=reviewer)

    def test_modes_and_separate_grants(self):
        status = (3, 2, 1, 1, b'bash', script('git status'))
        commit = (4, 3, 1, 2, b'bash', script('git commit -m update'))
        for grants, decision in ((ALL, b'git'), (ALL-{'git'}, b'deny')):
            vote = self.scope(grants)
            self.assertEqual(vote(*OPEN), b'open')
            self.assertEqual(vote(*status), b'execute')
            self.assertEqual(vote(*commit), decision)
            self.assertEqual(vote.votes[-1]['arguments_sha256'], v.sha(commit[-1]))
            self.assertEqual(vote.votes[-1]['mode'], decision.decode())
            self.assertNotIn('commit', json.dumps(vote.votes))
            with self.assertRaises(ValueError):
                vote(*commit)
            with self.assertRaises(ValueError):
                vote(6, 5, 4, 1, *status[-2:])

    def test_no_implicit_write_execute_disclose_or_git(self):
        vote = self.scope(frozenset({'open', 'read'}))
        self.assertEqual(vote(*OPEN), b'open')
        self.assertEqual(vote(3, 2, 1, 1, b'read_file', raw(path='file', offset=0, length=10)), b'approve')
        self.assertEqual(vote(4, 3, 1, 2, b'write_file', raw(path='file', content='x', overwrite=True)), b'deny')
        self.assertEqual(vote(5, 4, 1, 3, b'bash', script('git status')), b'deny')
        self.assertEqual(vote(6, 5, 1, 4, b'read_evidence', raw(record=1, source_revision=11)), b'deny')
        vote.close()
        with self.assertRaises(ValueError):
            vote(7, 6, 1, 5, b'bash', script('git add file'))

    def test_exception_requires_manual_review_and_never_unlocks_git(self):
        args = (3, 2, 1, 1, b'bash', script('python check.py'))
        self.assertEqual(classify(*args[-2:]), 'review')
        vote = self.scope()
        self.assertEqual(vote(*OPEN), b'open')
        self.assertEqual(vote(*args), b'deny')
        review = Mock(side_effect=lambda display, ticket, deadline: b'yes '+ticket+b'\n')
        manual = self.scope(reviewer=review)
        self.assertEqual(manual(*OPEN), b'open')
        self.assertEqual(manual(*args), b'execute')
        self.assertTrue(manual.votes[-1]['human'])
        self.assertEqual(review.call_count, 2)
        self.assertEqual(manual(4, 3, 1, 2, b'bash', script('git push')), b'deny')
        complex_test = script("python - <<'PY'\nprint('synthetic')\nPY")
        self.assertEqual(manual(5, 4, 1, 3, b'bash', complex_test), b'execute')

    def test_actual_envelopes_distinguish_search_and_delivery(self):
        search = raw(directory='.', pattern='*')
        git = script('git commit -m update')
        for grants, decision in ((ALL, b'deny 3 no\n'), (ALL|{'search'}, b'approve 3 yes\n')):
            transport = Mock(side_effect=[
                b'native-1 1 open 70 393216 %d\n' % len(TASK)+TASK, b'native-2 2 model 2\n{}',
                b'native-3 3 approve 2 1 1 10 %d\nfind_paths' % len(search)+search,
                b'native-4 4 approve 3 1 2 4 %d\nbash' % len(git)+git, b'closed'])
            desktop = native_frames.Desktop(transport, self.scope(grants))
            desktop.turn(b'')
            self.assertTrue(desktop.authorize(*OPEN))
            desktop.turn(b'1 yes\n')
            desktop.turn(b'2 model 2\n{}')
            allowed = desktop.authorize(3, 2, 1, 1, b'find_paths', search)
            desktop.turn(b'3 yes\n' if allowed else b'3 no\n')
            self.assertTrue(desktop.authorize(4, 3, 1, 2, b'bash', git))
            self.assertIsNone(desktop.turn(b'4 yes\n'))
            self.assertEqual(transport.call_args_list[-2].args[0], b'native-3 '+decision)
            self.assertEqual(transport.call_args.args[0], b'native-4 git 4 yes\n')

    def test_wrong_open_clock_and_cancellation(self):
        with self.assertRaises(ValueError):
            self.scope()(*OPEN[:-1], TASK+b'!')
        vote = self.scope()
        self.assertEqual(vote(*OPEN), b'open')
        self.now.return_value = 5000_000_000
        with self.assertRaises(ValueError):
            vote(3, 2, 1, 1, b'bash', script('ls'))
        self.assertEqual(len(vote.votes), 1)

    def test_grants_frozen_and_evidence_independent(self):
        grants = {'open', 'read', 'evidence', 'execute', 'git'}
        vote = self.scope(grants)
        grants.add('write')
        self.assertEqual(vote(*OPEN), b'open')
        self.assertEqual(vote(3, 2, 1, 1, b'read_evidence', raw(source_revision=8, record=2)), b'approve')
        self.assertEqual(vote(4, 3, 1, 2, b'bash', script('git add file')), b'deny')
        self.assertEqual(vote(5, 4, 1, 3, b'bash', script('go test ./...')), b'deny')

    def test_clock_during_review_and_wrong_ticket_stop(self):
        def late(display, ticket, deadline):
            self.now.return_value = deadline*1_000_000
            return b'yes '+ticket+b'\n'

        for reviewer in (Mock(return_value=b'yes\n'), late):
            vote = self.scope(reviewer=reviewer)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    vote(*OPEN)
            self.assertEqual(vote.votes, [])


if __name__ == '__main__':
    unittest.main()
