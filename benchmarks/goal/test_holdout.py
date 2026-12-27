"""Blinded selection tests using invented patch fragments, with no public holdouts."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch as mock_patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import holdout


def patch(files):
    return ''.join('diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n@@ -1 +1 @@\n+{1}\n'.format(k, v)
                   for k, v in files.items()).encode()


class HoldoutTests(unittest.TestCase):
    def test_defect_requires_distinct_production_paths(self):
        files = {'a.py': 'fix()', 'tests/b.py': 'test()', 'test_c.py': 'test()', 'LICENSE': 'text',
                 'e_test.go': 'test()', 'foo.spec.ts': 'test()', 'docs/example.js': 'code()'}
        self.assertIsNone(holdout.classify('bugfix', patch(files)))
        files['src/next.py'] = 'fix()'
        self.assertEqual(holdout.classify('bugfix', patch(files)), 'multi_file_bug')

    def test_feature_and_chain_require_different_evidence(self):
        files = {'a.py': 'produce()', 'lib/b.py': 'def produce(): return interpret()',
                 'lib/c.py': 'def interpret(): return value'}
        self.assertEqual(holdout.classify('feature_request', patch(files)), 'long_chain')
        files['lib/c.py'] = 'def compute(): return value'
        self.assertEqual(holdout.classify('feature_request', patch(files)), 'feature')
        self.assertIsNone(holdout.classify('enhancement', patch(files)))
        files['lib/c.py'] = 'def interpret(): return value'
        files['another.py'] = 'def interpret(): pass'
        self.assertEqual(holdout.classify('feature_request', patch(files)), 'feature')

    def test_declared_repository_history_excludes_new_variants(self):
        tasks = {'one': dict(repository='github.test/repo', image='example:unique-tag'),
                 'two': dict(repository='github.test/repo', image='example:other-tag'),
                 'three': dict(repository='github.test/unique', image='example:third-tag')}
        self.assertEqual(holdout.seen_repositories(tasks, [b'run example:unique-tag']),
                         {'github.test/repo'})
        self.assertEqual(holdout.seen_repositories(tasks, [b'https://github.test/REPO']),
                         {'github.test/repo'})

    def test_one_slot_release_checks_history_before_reading_only_its_group(self):
        v = holdout.v
        slot = 'V2'
        tasks = {key: dict(id='task-'+key, repository='example/'+key) for key in v.TASKS[3:]}
        checks = {'R40/C/linux/candidate': {}}
        attempts = {f'R40/D{i}/C': [dict(success=False)] for i in (1, 2)}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/'sealed'
            holdout.write(dest, tasks, ['0'*40])
            m = dict(plan_sha256='0'*64, holdout_commitments=holdout.public_index(dest, 'seed'),
                     tasks={slot: {k: v.object_digest([k, x]) for k, x in tasks[slot].items()}})
            (dest/'T.json').unlink()
            (dest/'T.blind').unlink()
            with mock_patch.object(v, '_review', return_value=({}, m, checks, attempts, [])):
                for result in ([], [dict(success=None)]):
                    if result:
                        attempts['R40/D3/C'] = result
                    with self.assertRaisesRegex(ValueError, 'before validation graders'):
                        holdout.release(Path(tmp), dest/'absent', slot)
                attempts['R40/D3/C'] = [dict(success=True)]
                self.assertEqual(holdout.release(Path(tmp), dest, slot), (tasks[slot], m['tasks'][slot]))
                for invalid in ('T1', 'D2', '../V', 'V4'):
                    with self.assertRaises(ValueError):
                        holdout.release(Path(tmp), dest, invalid)
                m['tasks'][slot]['repository'] = '0'*64
                with self.assertRaisesRegex(ValueError, 'changed sealed identity'):
                    holdout.release(Path(tmp), dest, slot)
                m['holdout_commitments']['slots'][slot] = '0'*64
                with self.assertRaisesRegex(ValueError, 'changed sealed slot'):
                    holdout.release(Path(tmp), dest, slot)

    def test_order_independent_commitment_and_exclusive_storage(self):
        tasks = {'V1': dict(id='unseen-one', repository='private', category='long_chain')}
        one = holdout.commitment('V1', tasks['V1'], '0'*64)
        self.assertEqual(one, holdout.commitment('V1', dict(reversed(tasks['V1'].items())), '0'*64))
        self.assertNotEqual(one, holdout.commitment('T1', tasks['V1'], '0'*64))
        self.assertNotEqual(one, holdout.commitment('V1', tasks['V1'], '1'*64))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'new'
            holdout.write(dest, tasks, ['0'*40])
            self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
            self.assertEqual((dest/'V.json').stat().st_mode & 0o777, 0o400)
            self.assertEqual((dest/'V.blind').stat().st_mode & 0o777, 0o400)
            summary = holdout.public_index(dest, 'seed')
            self.assertEqual(summary, holdout.public_index(dest, 'seed'))
            self.assertNotIn(tasks['V1']['id'], str(summary))
            with self.assertRaises(FileExistsError):
                holdout.write(dest, tasks, [])


if __name__ == '__main__':
    unittest.main()
