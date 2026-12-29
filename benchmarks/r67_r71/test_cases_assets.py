"""Synthetic files and callbacks only. This test never starts a project or pytest."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from . import cases_assets as assets
from . import cases_demo
from check_execution import freeze


SOURCE = 'pkg/thing.py'
TEST = 'tests/test_thing.py'
NOTE = 'personal.md'


def file(text):
    return 0o644, text.encode()


def outcome(passed, total):
    return int(passed != total), f'mu-grade-v1 {passed} {total}\n'.encode(), b''


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.workspace = {SOURCE: file('original'), TEST: file('old'), NOTE: file('user'),
                          'pkg.sh': (0o755, b'mode')}
        self.deps = {'lib/a.py': file('dependency')}
        self.rubric = dict(user=NOTE, tests={TEST: file('private')},
                           reference={SOURCE: file('oracle')}, deps_sha256=assets.digest(self.deps),
                           target=[TEST + '::test_failed[a b]', TEST + '::test_changed'],
                           preserved=[TEST + '::test_existing'])
        self.raw = assets.pack(self.workspace, self.deps, self.rubric)
        self.key = sha256(self.raw).hexdigest()
        self.grant = assets.unpack(self.raw, self.key)[3]

    def test_pin_uses_production_snapshot_and_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve()
            for name, (mode, data) in self.workspace.items():
                dest = path / name
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(data)
                dest.chmod(mode)
            self.assertEqual(freeze(path).digest, self.grant['input_sha256'])
            (path / 'bundles').mkdir()
            bundle = path / 'bundles' / self.key
            bundle.write_bytes(self.raw)
            bundle.chmod(0o400)
            self.assertEqual(assets.precheck(path, self.key), assets.unpack(self.raw, self.key))
            bundle.chmod(0o600)
            bundle.write_bytes(self.raw[:-1])
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                assets.precheck(path, self.key)

    def test_client_body_has_no_grader_or_reference(self):
        raw = assets.pack_client(self.workspace, self.deps)
        pins = self.grant['input_sha256'], self.grant['deps_sha256']
        self.assertEqual(assets.unpack_client(raw, *pins), (self.workspace, self.deps))
        with self.assertRaisesRegex(ValueError, 'not a client bundle'):
            assets.unpack_client(self.raw, *pins)
        with self.assertRaisesRegex(ValueError, 'client snapshot'):
            assets.unpack_client(raw, *reversed(pins))
        with self.assertRaisesRegex(ValueError, 'bad bundle'):
            assets.unpack(raw, sha256(raw).hexdigest())
        for bad in (raw + self.raw, raw[:-1], b'broken'):
            with self.assertRaises(ValueError):
                assets.unpack_client(bad, *pins)

    def test_synthetic_input_cannot_be_replaced_by_a_case(self):
        pins = cases_demo.checked(cases_demo.example(self.deps))
        self.assertEqual((pins['target_total'], pins['preserved_total']), (1, 1))
        with self.assertRaisesRegex(ValueError, 'synthetic'):
            cases_demo.checked(self.raw)

    def test_rejects_ambiguous_layout_and_installation(self):
        for name in ('../a', '/abs', 'a//b', 'pkg', 'PKG/other', '.git/index', 'pkg/.git/f', 'dir/a\0'):
            with self.subTest(path=name), self.assertRaises(ValueError):
                assets.digest({**self.workspace, name: file('conflict')})
        with self.assertRaises(ValueError):
            assets.digest({'a': (0o4777, b'x')})
        with self.assertRaisesRegex(ValueError, 'transfer mismatch'):
            assets.unpack(self.raw + b' ', self.key)
        with self.assertRaisesRegex(ValueError, 'wrong toolchain'):
            assets.pack(self.workspace, {'x': file('different')}, self.rubric)
        with self.assertRaisesRegex(ValueError, 'duplicate test'):
            assets.pack(self.workspace, self.deps, dict(self.rubric, preserved=self.rubric['target']))
        with self.assertRaisesRegex(ValueError, 'node'):
            assets.pack(self.workspace, self.deps, dict(self.rubric, target=['../other.py::test']))

    def test_four_distinct_checks_preserve_user_and_exclude_reference_from_grading(self):
        checks = []

        def run(snapshot, cwd, command):
            self.assertEqual(cwd, '.')
            self.assertEqual(snapshot[NOTE], self.workspace[NOTE])
            self.assertEqual(snapshot[TEST], file('private'))
            checks.append(snapshot)
            if '::test_existing' in command:
                return outcome(1, 1)
            self.assertIn('::test_changed', command)
            return outcome(2 if snapshot[SOURCE] == file('oracle') else 0, 2)

        results = assets.calibrate(self.grant, self.workspace, self.rubric, run)
        self.assertEqual(results, dict(nop=dict(target_passed=0, preserved_passed=1),
                                       oracle=dict(target_passed=2, preserved_passed=1)))
        self.assertEqual(len({id(check) for check in checks}), 4)
        self.assertEqual(self.workspace[TEST], file('old'))
        candidate = {**self.workspace, SOURCE: file('unsolved')}
        self.assertEqual(assets.grade(self.grant, self.workspace, self.rubric, candidate, run),
                         results['nop'])
        self.assertEqual(checks[-1][SOURCE], file('unsolved'))

    def test_drift_blocks_execution(self):
        run = Mock()
        for key in self.grant:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'unbound'):
                assets.calibrate({**self.grant, key: None}, self.workspace, self.rubric, run)
        for path in (NOTE, TEST, 'conftest.py'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                assets.grade(self.grant, self.workspace, self.rubric,
                             {**self.workspace, path: file('changed')}, run)
        run.assert_not_called()

    def test_no_success_from_exit_or_partial_test_results(self):
        for result in ((0, b'', b''), (1, b'mu-grade-v1 2 2\n', b''), outcome(1, 1),
                       (0, b'mu-grade-v1 2 2\n' * 2, b''), (0, b'mu-grade-v1 2 2\n', b'x' * 65536),
                       (101, b'mu-grade-v1 2 2\n', b'')):
            run = Mock(return_value=result)
            with self.assertRaises(ValueError):
                assets.calibrate(self.grant, self.workspace, self.rubric, run)
            self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()
