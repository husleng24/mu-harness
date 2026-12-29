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
