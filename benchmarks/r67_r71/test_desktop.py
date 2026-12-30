"""Only temporary synthetic queues and mock hosted calls, with real enrollment and replay."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import desktop as d, test_screening_runner


class Desktop(unittest.TestCase):
    def setUp(self):
        f = self.f = test_screening_runner.Screening()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.root = f.root
        path = 'evidence/trial-demo3.log'
        self.log = self.root/path
        self.log.write_bytes((d.ROOT_EVIDENCE/path).read_bytes())
        measured = d.parse(self.log.read_bytes().split(b'R67 synthetic trial PASS ')[1])
        self.deployment = dict(manifest_sha256=measured['manifest_sha256'], executor_sha256='a'*64,
                               grader_sha256='e'*64, template='e'*40)
        self.enterContext(patch.object(d.prepare_hosted, 'preflight', return_value=self.deployment))
        def publish(pub, mode, pin, count, *, current):
            current()
            f.publish(pin, count)
        self.enterContext(patch.object(d.prepare_hosted, 'publish', side_effect=publish))
        self.enterContext(patch.object(d.ledger, '_folder', return_value=f.home/'testing-only'))
        self.enterContext(patch.object(d.ledger, '_now', return_value=f.index.f.now))
        self.enterContext(patch.object(d.protocol.service,
                                       'DeepSeek', side_effect=AssertionError('unexpected model')))

    def task(self, action, **options):
        return d.operate(self.f.runner, SimpleNamespace(action=action, **options))

    def test_staged_enrollment_and_separate_ledger(self):
        self.task('demo')
        for size in (24, 6, 6):
            self.assertEqual(self.task('batch', limit=36)['events'], {'eligible': size})
        self.assertEqual(self.task('seal'), dict(sealed=36, positions=60))
        self.assertEqual(self.task('register'), ['D', 'cal-D01'])
        self.assertEqual(self.task('freeze'), ['cal-D01', 'D01/B'])
        self.assertEqual(self.task('status')['ledger'], None)
        self.assertEqual(self.task('create-ledger')['charged'], 0)
        self.task('calibrate', slot='D01')
        self.assertEqual(self.task('status')['unfiled_calibration'], 'cal-D01')
        with patch.object(d.protocol, 'observe') as paid, self.assertRaisesRegex(ValueError, 'calibration'):
            self.task('probe', name='protocol-01')
        paid.assert_not_called()
        self.assertEqual(self.task('file-calibration', slot='D01')[0], 'D01/B')
        self.assertIsNone(self.task('status')['unfiled_calibration'])
        self.assertEqual(self.task('status')['first_missing'][0], 'D01/B')
        self.assertEqual(self.f.publish.call_count, 5)
        with self.assertRaises(ValueError):
            self.task('trial', position='D01/B', trial=1, plan='x')
        self.assertEqual(self.f.publish.call_count, 5)

    def test_no_implicit_external_actions(self):
        s = self.task('status')
        self.assertFalse(s['screening']['synthetic'])
        self.assertIsNone(s['ledger'])
        for action in ('seal', 'freeze', 'register'):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.task(action)
        self.f.publish.assert_not_called()

    def test_screening_replay_excludes_demo_and_requires_closed_originals(self):
        f = self.f
        f.local('demo')
        f.local(limit=2)
        f.change = lambda row: dict({k: v for k, v in row.items() if k != 'controls'}, error='tests')
        f.local(limit=1)
        with patch('r67_r71.local_platform.measure', side_effect=AssertionError('guest not required')):
            report = self.task('screening-report', local=True)
        self.assertEqual(report['candidate_counts'], {'eligible': 2, 'tests': 1})
        self.assertEqual(report['deployment'], dict(commit='1'*40, platform_sha256='2'*64))
        self.assertEqual(report['jobs'][0]['name'], 'demo')
        for job in report['jobs']:
            self.assertEqual(set(job), {'name', 'guest_count', 'events', 'cleaned', 'closure_sha256',
                                        'started_ms', 'ended_ms'})
            self.assertTrue(job['cleaned'])
        self.assertEqual(len(report['jobs']), 3)
        f.runner.pending.mkdir()
        with self.assertRaisesRegex(ValueError, 'unfinished'):
            self.task('screening-report', local=True)
        f.runner.pending.rmdir()
        next(f.runner.jobs.glob('batch-*/observed-0')).unlink()
        with self.assertRaises(FileNotFoundError):
            self.task('screening-report', local=True)
        f.publish.assert_not_called()

    def test_pending_batch_only_reports_provisional_count(self):
        folder = self.f.runner.pending
        folder.mkdir(mode=0o700, parents=True)
        self.assertEqual(self.task('status', local=True)['screening'], dict(pending=True, received=False))
        intent = dict(name='batch', platform={'commit': 'a'*40}, items=['private']*3)
        d.cases_registration._store(folder/'intent', intent)
        d.cases_registration._store(folder/'observed-0', {'private': 'unconfirmed'})
        report = self.task('status', local=True)
        self.assertEqual(report['screening'], dict(pending=True, received=False, batch_size=3,
                                                  provisional_files=1))
        self.assertEqual(report['valid'], 0)
        self.assertNotIn('private', d.canonical(report))
        self.f.publish.assert_not_called()

    def test_reject_drift_before_freeze(self):
        self.deployment['manifest_sha256'] = 'f'*64
        with self.assertRaises(ValueError):
            self.task('status')
        self.log.write_bytes(b'')
        with self.assertRaises(ValueError):
            self.task('status')
        self.f.publish.assert_not_called()

    def test_stop_before_anonymous_job(self):
        (self.f.home/'STOP').touch()
        with self.assertRaises(ValueError):
            self.task('demo')
        self.f.publish.assert_not_called()

    def test_local_uses_one_measured_platform_and_no_publisher(self):
        from . import local_platform as local
        approval = d.ROOT_EVIDENCE/'local-consent.json'
        (self.root/approval.name).write_bytes(approval.read_bytes())
        f = self.f
        deployment = local.Deployment(f, f.home/'inputs', '1'*40, '2'*64)
        measure = self.enterContext(patch.object(local, 'measure', return_value=deployment))
        executor = dict(self.deployment, calibration='f'*64, grader='c'*64, commit='7'*40)
        self.enterContext(patch.object(local, 'check_baseline'))
        self.enterContext(patch('r67_r71.local_products.prepare', return_value={'mu': b'test'}))
        self.enterContext(patch.object(local, 'executor', return_value=executor))
        self.enterContext(patch('r67_r71.calibration.worker', side_effect=f.worker))
        version = d.parse(self.log.read_bytes().split(b'R67 synthetic trial PASS ')[1])
        build = self.enterContext(patch('r67_r71.trial_demo.exercise', return_value=version))
        self.assertIsNone(self.task('status', local=True)['baseline'])
        measure.assert_not_called()
        self.task('demo', local=True)
        with self.assertRaisesRegex(ValueError, 'different calibration platform'):
            self.task('seal')
        with self.assertRaises(FileNotFoundError):
            self.task('seal', local=True)
        expected = self.task('build-control', local=True)
        build.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'existing control'):
            self.task('build-control', local=True)
        for count in (24, 6, 6):
            self.assertEqual(self.task('batch', local=True, limit=36)['events'], {'eligible': count})
        for name in ('seal', 'register', 'freeze', 'create-ledger'):
            self.task(name, local=True)
        self.assertEqual(self.task('status', local=True)['baseline'], expected)
        self.task('calibrate', slot='D01', local=True)
        self.assertEqual(self.task('file-calibration', slot='D01', local=True)[0], 'D01/B')
        measure.return_value = local.Deployment(f, f.home/'inputs', '1'*40, '3'*64)
        with self.assertRaisesRegex(ValueError, 'different calibration platform'):
            self.task('probe', local=True)
        self.f.publish.assert_not_called()


class RegisteredPositions(unittest.TestCase):
    """Exercise the actual frozen schedule without opening a real task or an account."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        from . import local_platform, test_verify
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.fixture = test_verify.Fixture(self.base)
        self.runner = Mock(root=self.base, base=self.base/'assets', pending=self.base/'pending')
        self.deployment = local_platform.Deployment(object(), self.base, '1'*40, '2'*64)
        self.runner._demo.return_value = self.deployment.platform_sha256
        ctx = self.enterContext
        self.manifest = ctx(patch.object(local_platform, 'client_manifest', return_value='3'*64))
        self.probe = ctx(patch.object(d.protocol, 'observe', return_value=True))
        self.dispatch = ctx(patch.object(d.dispatch, 'run', return_value='synthetic'))
        ctx(patch.object(d.ledger, 'Ledger'))
        ctx(patch.object(d.cases, '_read', return_value={}))

    def run_step(self, action, position):
        args = SimpleNamespace(action=action, name='protocol-03', terms=self.base/'terms',
                               plan=self.fixture.m['plan_sha256'], position=position, trial=1)
        with patch.object(d, '_active', return_value=d.verify._audit(self.base)):
            d._metered(self.runner, self.base/'attempts', args, 'synthetic', self.deployment)

    def test_frozen_order_selects_arm_and_endpoint(self):
        for position in ('V01/B', 'V01/C', 'V02/C', 'V02/B', 'T01/F', 'T01/Pi', 'T01/Codex'):
            with self.subTest(position=position):
                self.fixture.advance(position)
                slot, arm = position.split('/')
                self.run_step('probe', position)
                expected = 'responses' if arm == 'Codex' else 'chat'
                self.assertEqual(self.probe.call_args.kwargs['protocol'], expected)
                self.run_step('trial', position)
                version = self.fixture.versions[arm]
                self.manifest.assert_called_with(self.deployment, version)
                self.assertEqual(self.runner.verify_calibration.call_args.args[1], slot)
                self.assertEqual(self.dispatch.call_args.args[1:], (position, 1))
                args = self.dispatch.call_args.kwargs
                self.assertIsNone(args['manifest'])
                self.assertEqual(args['executor'], version['executor_sha256'])
                self.assertIsNone(args['publish'])
        self.assertEqual(self.dispatch.call_count, 7)
        self.assertEqual(self.manifest.call_count, 7)

    def test_native_probe_before_task_calibration_cannot_dispatch_trial(self):
        self.fixture.advance('R71-Codex')
        self.run_step('probe', None)
        self.assertEqual(self.probe.call_args.kwargs['protocol'], 'responses')
        self.runner.verify_calibration.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_step('trial', 'T01/Codex')
        self.dispatch.assert_not_called()

    def test_started_client_control_keeps_the_observed_service_binding(self):
        self.fixture.advance('R71-Codex')
        folder = self.base/'R71-Codex'
        folder.mkdir()
        (folder/'start-1').touch()
        with self.assertRaisesRegex(ValueError, 'existing client control'):
            self.run_step('probe', None)
        self.probe.assert_not_called()

    def test_no_client_choice_or_drift(self):
        self.fixture.advance('V01/C')
        with self.assertRaises(ValueError):
            self.run_step('trial', 'V01/B')
        self.manifest.side_effect = ValueError('changed product')
        with self.assertRaisesRegex(ValueError, 'changed product'):
            self.run_step('probe', 'V01/C')
        self.dispatch.assert_not_called()
        self.probe.assert_not_called()
        self.runner.verify_calibration.assert_not_called()

    def test_review_rechecks_original_baseline_in_later_stages(self):
        self.fixture.advance('V01/C')
        review = d.verify._audit(self.base)
        baseline = review.versions['B']
        scope = dict(local=self.deployment.binding(), baseline=baseline)
        review.m['policy'] = d.record.policy(scope)
        with patch.object(d.verify, '_audit', return_value=review), \
                patch.object(d.verify_plan, 'local_scope', return_value=scope), \
                patch.object(d, '_scope', side_effect=AssertionError('current checkout used as B')):
            self.assertIs(d._active(self.runner, self.deployment), review)
            self.manifest.assert_called_once_with(self.deployment, baseline)
            self.manifest.side_effect = ValueError('drift')
            with self.assertRaisesRegex(ValueError, 'drift'):
                d._active(self.runner, self.deployment)
