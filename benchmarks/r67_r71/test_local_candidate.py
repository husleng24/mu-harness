"""Temporary public controls and byte fixtures only. No guest or account."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from verify_goal import object_digest as digest, parse, sha
from . import local_candidate as candidate, test_local_build, verify_plan as plan


@contextmanager
def sample(fixture):
    """Supply the synthetic Git measurement for the duration of a local Fixture replay."""
    policy = fixture.m['policy']
    scope = plan.local_scope(fixture.root, policy)
    version = fixture.versions['C']
    version.pop('release', None)
    version['executor_sha256'] = digest(['candidate', version['source_sha256']])
    measured = dict(commit=scope['baseline']['commit'], calibration=scope['calibration'],
                    grader=scope['grader'], manifest_sha256=version['source_sha256'],
                    executor_sha256=version['executor_sha256'])
    changes = {'app/main.c': [[0o100644, 1, sha(k)] for k in (b'B', b'C')]}
    receipt = candidate._receipt(policy, scope, version, measured, changes)
    with patch.object(candidate, '_inputs', return_value=(measured, changes)):
        yield deepcopy(receipt)


class Candidate(unittest.TestCase):
    def setUp(self):
        from .test_record import local_scope
        from .test_verify import Fixture

        self.f = f = Fixture(Path(self.enterContext(TemporaryDirectory())).resolve())
        self.deployment = d = candidate.local_platform.Deployment(object(), f.root/'linux', '1'*40, '2'*64)
        self.policy = f.m['policy']
        self.b, self.c = f.versions['B'], f.versions['C']
        self.control = b'local synthetic'
        scope = local_scope(f.root, d.binding(), self.b, self.policy)
        baseline = parse((f.evidence/'local-build.json').read_bytes())
        scope['demo'] = baseline['synthetic'] = sha(self.control)
        scope['build_sha256'] = f.write('local-build.json', baseline)
        f.write('local-scope.json', scope)
        self.policy.update(local=d.binding(), scope_sha256=digest(scope))
        self.scope = scope

    def replay(self, version, receipt):
        row = dict(commit=version['commit'], baseline_sha256=digest(self.b),
                   candidate_sha256=digest(version), build_sha256=self.f.write('R70-build.json', receipt))
        self.assertEqual(candidate.verify(self.f.root, self.policy, self.b, row), version)

    def test_even_rehashed_candidate_cannot_reuse_either_baseline_binary(self):
        with sample(self.f) as proof:
            self.replay(self.c, proof)
            for key in ('commit', 'source_sha256', 'product_sha256', 'binary_sha256', 'executor_sha256'):
                forged = dict(self.c, **{key: self.b[key]})
                receipt = deepcopy(proof)
                receipt['candidate'] = forged
                if key in receipt['rebuilt']:
                    receipt['rebuilt'][key] = receipt['launch'][key] = self.b[key]
                with self.subTest(key=key), self.assertRaises(ValueError):
                    self.replay(forged, receipt)

    def test_build_receipt_must_match_measured_sources_and_launch(self):
        with sample(self.f) as proof:
            for field in proof:
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.replay(self.c, dict(proof, **{field: None}))

    def test_only_real_product_changes_with_stable_support(self):
        inventory = candidate.trial_runner.inventory
        for name in ('app/main.c', 'app/runtime/command.c', 'app/runtime/check_launch.py', 'app/README.md',
                     'tests/fake_adapters.c', 'examples/demo.c', 'CMakeLists.txt'):
            before, after = ({name: (0o100644, k)} for k in (b'B', b'C'))
            version = dict(self.b, source_sha256=digest(inventory(before)))
            measured = dict(commit=version['commit'], manifest_sha256=digest(inventory(after)))
            with self.subTest(path=name), \
                    patch.object(candidate.trial_runner, 'sources', side_effect=[before, after]), \
                    patch.object(candidate.local_platform, 'executor', return_value=measured):
                if name == 'app/main.c':
                    self.assertIn(name, candidate._inputs(self.deployment, version, self.c['commit'])[1])
                else:
                    with self.assertRaises(ValueError):
                        candidate._inputs(self.deployment, version, self.c['commit'])

    def prepare(self):
        self.audit = SimpleNamespace(authorized=1, stage='D', remaining=['R70'], checks={'R69': {}},
                                     blocked=False, unverified=set(), root=self.f.root,
                                     versions={'B': self.b}, m=self.f.m)
        pair = {'mu': test_local_build.PRODUCT, 'mu-study': test_local_build.STUDY}
        self.c.update(product_sha256=sha(pair['mu']), binary_sha256=sha(pair['mu-study']))
        self.proof = self.enterContext(sample(self.f))
        self.calls = []

        def build(deployment, *, commit):
            self.assertEqual((deployment, commit), (self.deployment, self.c['commit']))
            self.calls.append('build')
            return pair

        def trial(client, body, session, *, installed, product, local):
            self.calls.append('trial')
            self.assertEqual((installed, product, local), (pair, self.c, self.deployment.local))
            session.step, session.votes, session.exported = 5, 3, digest('patch')
            session.launch = self.proof['launch']
            return dict(launch=session.launch, exit=0,
                        delivery=dict(patch_sha256=session.exported, final_sha256=digest('result')))

        def grade(client, control, result, *, local, expected_manifest):
            self.calls.append('grade')
            self.assertEqual((local, expected_manifest), (self.deployment.local, self.scope['grader']))
            return dict(review_complete=True, changes=[dict(effective=True)],
                        grade=dict(self.proof['grade'], patch_sha256=digest('patch'),
                                   reconstructed_sha256=digest('result')))

        ctx = self.enterContext
        ctx(patch.object(candidate.screening_runner, 'SYNTHETIC', sha(self.control)))
        ctx(patch.object(candidate.trial_demo, 'payload', return_value=b'{}'))
        ctx(patch.object(candidate.local_build, 'build', side_effect=build))
        ctx(patch.object(candidate.trial_runner, 'trial', side_effect=trial))
        ctx(patch.object(candidate.trial_runner, 'grade', side_effect=grade))

    def measure(self, current):
        return candidate.measure(self.audit, self.deployment, self.c['commit'], self.control, current=current)

    def test_both_clean_builds_precede_trial_and_independent_grade(self):
        self.prepare()
        version, receipt = self.measure(lambda: self.calls.append('check'))
        self.assertEqual(self.calls, ['check', 'build', 'check', 'build', 'check', 'trial',
                                      'check', 'grade', 'check'])
        self.assertEqual((version, receipt), (self.c, self.proof))
        self.replay(version, receipt)

    def test_no_candidate_before_diagnosis_or_after_withdrawal(self):
        self.prepare()
        self.audit.remaining = ['R69']
        with self.assertRaises(ValueError):
            self.measure(lambda: None)
        self.assertEqual(self.calls, [])
        self.audit.remaining = ['R70']
        with self.assertRaisesRegex(ValueError, 'withdrawn'):
            self.measure(lambda: False)
        self.assertEqual(self.calls, [])

        def current():
            if 'trial' in self.calls:
                raise ValueError('revoked')

        with self.assertRaisesRegex(ValueError, 'revoked'):
            self.measure(current)
        self.assertEqual(self.calls, ['build', 'build', 'trial'])

    def test_wrong_rebuild_stops_before_trial(self):
        self.prepare()
        with patch.object(candidate.local_products, 'prepare', return_value={}), \
                self.assertRaisesRegex(ValueError, 'rebuild'):
            self.measure(lambda: True)
        self.assertEqual(self.calls, ['build'])

    def test_local_preparation_stops_after_the_private_measurement(self):
        from . import ledger
        self.prepare()
        root = self.f.root
        self.audit.manifest_hash = sha((root/'manifest.json').read_bytes())
        self.audit.records = (root/'results.jsonl').read_bytes()
        runner = SimpleNamespace(root=root, base=root/'curation', pending=root/'pending', _consent=lambda: None)
        self.enterContext(patch.object(ledger, 'Ledger'))
        self.enterContext(patch.object(candidate.screening_runner, '_checked', return_value=self.control))
        self.enterContext(patch.object(candidate.local_platform, 'measure', return_value=self.deployment))
        result = candidate.prepare(runner, self.audit, self.deployment, self.c['commit'])
        raw = (root/'R70-build.json').read_bytes()
        self.assertEqual(result, dict(commit=self.c['commit'], candidate_sha256=digest(self.c), build_sha256=sha(raw)))
        self.assertEqual(parse(raw), self.proof)
        self.assertFalse((self.f.evidence/'R70-build.json').exists())
        with self.assertRaisesRegex(ValueError, 'already measured'):
            candidate.prepare(runner, self.audit, self.deployment, self.c['commit'])
        self.assertEqual(self.calls, ['build', 'build', 'trial', 'grade'])
