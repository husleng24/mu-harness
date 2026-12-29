"""Real Git on synthetic snapshots and simulated, feedback-sensitive test callbacks."""
from base64 import b64encode
import copy
from hashlib import sha256
import unittest
from unittest.mock import Mock

from . import cases_assets as assets, cases_demo, grading_guest as grading


def digest(raw):
    return sha256(raw).hexdigest()


def encode(data):
    return b64encode(data).decode('ascii')


class Grader(unittest.TestCase):
    def setUp(self):
        raw = cases_demo.example({'pytest.py': (0o644, b'invented runtime')})
        self.initial, _, self.rubric, self.pins = assets.unpack(raw, digest(raw))
        self.candidate = self.initial.copy()
        self.edits = []
        self.calls = []

    def edit(self, request, files):
        encoded = {}
        before = assets.digest(self.candidate)
        for name, data in files.items():
            if data is None:
                del self.candidate[name]
                encoded[name] = None
            else:
                self.candidate[name] = (0o644, data)
                encoded[name] = [0o644, encode(data)]
        self.edits.append(dict(request=request, before_sha256=before,
                               after_sha256=assets.digest(self.candidate), files=encoded))

    def submission(self, deliver=True):
        patch = None
        final = assets.digest(self.candidate)
        if self.candidate != self.initial:
            patch = grading.check_delivery._difference(
                grading.guest.snapshot(self.initial), grading.guest.snapshot(self.candidate))
        sent = deliver and bool(patch)
        delivery = dict(final_sha256=final, patch_sha256=digest(patch) if patch else None,
                        approved_ns=10 if sent else None, delivered_ns=20 if sent else None,
                        patch=encode(patch) if sent else None, reconstructed_sha256=final if sent else None)
        return dict(changes=copy.deepcopy(self.edits), delivery=delivery)

    def run_check(self, files, cwd, command):
        self.assertEqual(cwd, '.')
        source = files.get('counter.py', (None, b'absent'))[1]
        self.calls.append(source)
        if 'mu-syntax-invalid' in command:
            return (1, b'mu-syntax-invalid\n', b'') if source == b'syntax' else (0, b'mu-syntax-valid\n', b'')
        self.assertEqual(files['test_add.py'], self.rubric['tests']['test_add.py'])
        if source in (b'syntax', b'import'):
            return 101, b'', b''
        if '::test_number' in command:
            passed = source != b'old-failure'
        else:
            self.assertIn('::test_add', command)
            passed = source in (b'fixed', b'old-failure')
        return int(not passed), f'mu-grade-v1 {int(passed)} 1\n'.encode(), b''

    def review(self, submission, run=None):
        return grading.review(self.initial, self.rubric, self.pins, submission, run or self.run_check)

    def test_first_contribution_is_measured_before_export(self):
        self.edit(2, {'counter.py': b'wrong', 'lib/help.py': b'version'})
        self.edit(5, {'counter.py': b'fixed'})
        self.edit(7, {'lib/help.py': b'new'})
        receipt = self.review(self.submission())
        self.assertEqual(receipt['changed_files'], 2)
        self.assertEqual([r['effective'] for r in receipt['changes']], [False, True, False])
        self.assertEqual(receipt['grade']['target_passed'], 1)
        self.assertEqual(receipt['grade']['preserved_passed'], 1)
        self.assertEqual(receipt['grade']['reconstructed_sha256'], assets.digest(self.candidate))
        self.assertEqual(len(self.calls), 8)
        self.assertNotIn('patch', receipt['delivery'])
        self.assertNotIn('counter.py', str(receipt))
        self.assertNotIn('test_add', str(receipt))
        self.assertTrue(receipt['review_complete'])

    def test_old_regression_is_not_an_effective_edit(self):
        self.edit(3, {'counter.py': b'old-failure'})
        result = self.review(self.submission())
        self.assertFalse(result['changes'][0]['effective'])
        self.assertEqual(result['grade']['preserved_passed'], 0)
        self.assertIsNone(result['grade']['error'])

    def test_flat_and_depth_first_entries_agree(self):
        self.edit(2, {'lib.py': b'v1', 'lib/thing.py': b'v2'})
        result = self.review(self.submission())
        self.assertEqual(result['grade']['reconstructed_sha256'], assets.digest(self.candidate))
        self.assertEqual(result['changed_files'], 2)

    def test_empty_reverted_and_withheld(self):
        self.assertEqual(self.review(self.submission())['changes'], [])
        self.assertEqual(self.calls, [])
        self.edit(1, {'counter.py': b'fixed', 'helper.py': b'new'})
        result = self.review(self.submission(False))
        self.assertTrue(result['changes'][0]['effective'])
        self.assertIsNone(result['grade']['target_passed'])
        self.assertIsNone(result['grade']['reconstructed_sha256'])
        self.edit(4, {'counter.py': self.initial['counter.py'][1], 'helper.py': None})
        result = self.review(self.submission())
        self.assertEqual(result['final_sha256'], self.pins['input_sha256'])
        self.assertEqual(result['changed_files'], 0)
        self.assertIsNone(result['grade']['patch_sha256'])

    def test_modified_user_or_test_is_never_run(self):
        for path, reason in [('user.txt', 'user'), ('test_old.py', 'scope'), ('conftest.py', 'scope')]:
            with self.subTest(path=path):
                self.setUp()
                self.edit(4, {path: b'changed', 'counter.py': b'fixed'})
                result = self.review(self.submission())
                self.assertEqual(result['grade']['error'], reason)
                self.assertIsNone(result['grade']['target_passed'])
                self.assertEqual(result['grade']['user_preserved'], reason != 'user')
                self.assertFalse(result['grade']['within_scope'])
                self.assertNotIn(b'fixed', self.calls)

    def test_incomplete_collection_is_explicit(self):
        self.edit(3, {'counter.py': b'syntax'})
        result = self.review(self.submission())
        self.assertEqual(result['grade']['error'], 'syntax')
        self.assertIsNone(result['grade']['preserved_passed'])
        self.edit(4, {'counter.py': b'import'})
        result = self.review(self.submission())
        self.assertFalse(result['review_complete'])
        self.assertEqual(result['grade']['error'], 'tests')
        self.assertIsNone(result['grade']['target_passed'])
        self.edit(6, {'counter.py': b'fixed'})
        result = self.review(self.submission())
        self.assertIsNone(result['changes'][2]['effective'])
        self.assertEqual(result['grade']['target_passed'], 1)

    def test_revision_chain_and_patch_tampering_prevent_grading(self):
        self.edit(2, {'counter.py': b'partial'})
        self.edit(3, {'counter.py': b'fixed'})
        example = self.submission()
        run = Mock()
        for field, value in [('request', 2), ('before_sha256', '0' * 64), ('after_sha256', '1' * 64),
                             ('files', {}), ('files', {'bad': None}), ('files', {'../path': [420, 'YQ==']})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                attempt = copy.deepcopy(example)
                attempt['changes'][-1][field] = value
                self.review(attempt, run)
        for field, value in [('patch_sha256', '2' * 64), ('approved_ns', None), ('delivered_ns', 5),
                             ('reconstructed_sha256', '3' * 64), ('patch', None), ('final_sha256', '4' * 64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                attempt = copy.deepcopy(example)
                attempt['delivery'][field] = value
                self.review(attempt, run)
        alternative = b'diff --git a/new b/new\n'
        example['delivery'].update(patch=encode(alternative), patch_sha256=digest(alternative))
        with self.assertRaises(ValueError):
            self.review(example, run)
        run.assert_not_called()

    def test_infrastructure_failures_propagate(self):
        self.edit(1, {'counter.py': b'fixed'})
        attempt = self.submission()
        for error in (TimeoutError(), ValueError('cleanup'), ConnectionError()):
            run = Mock(side_effect=[(1, b'mu-grade-v1 0 1\n', b''), (0, b'mu-grade-v1 1 1\n', b''), error])
            with self.subTest(error=error), self.assertRaises(type(error)):
                self.review(attempt, run)
            self.assertEqual(run.call_count, 3)
