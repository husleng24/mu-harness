"""Invented queues and guest replies, genuine registration and public replay."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from verify_goal import parse, sha
from . import cases, cases_assets, cases_demo, cases_registration, record, screening_runner as api, verify
from . import test_cases_registration, test_record, verify_evidence


class Screening(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.private = self.home/'curation'
        assets = test_cases_registration.Enrollment()
        self.addCleanup(assets.doCleanups)
        assets.setUp()
        assets.base.rename(self.private)
        assets.base = self.private
        self.checked = self.private/'prechecked'
        for path in self.checked.iterdir():
            path.unlink()
        self.queues = assets.queue_pins[:1]
        for name, section in (('reserve-1-', slice(24, 30)), ('reserve-2-', slice(30, None))):
            order = assets.store(name+'preflight.json', cases._encode(assets.queue[section]))
            data = dict(assets.data, pool=assets.data['pool'][section])
            catalog = assets.store(name+'candidate_catalog.json', cases._encode(data))
            self.queues.append((order, catalog))
        demo = cases_demo.example({'pytest.py': (0o644, b'fixture')})
        self.demo = assets.store('synthetic.blob', demo)
        self.enterContext(patch.object(api, 'SYNTHETIC', self.demo))
        self.enterContext(patch.object(api, 'QUEUES', self.queues))
        self.index = test_record.Publication()
        self.addCleanup(self.index.doCleanups)
        self.index.setUp()
        self.root = self.index.root
        self.runner = api.Runner(self.root, self.home/'fake', self.private)
        self.enterContext(patch.object(api, '_now', return_value=self.index.f.now+100))
        self.publish = Mock()
        self.history = []
        self.change = lambda row: row
        self.enterContext(patch.object(api.hosted, '_read', side_effect=AssertionError('network forbidden')))
        self.enterContext(patch.object(api.hosted, 'connect', self.connect))
        self.confirm = self.enterContext(patch.object(api.hosted, 'confirm', return_value=None))
        self.transfer = self.enterContext(patch.object(api.link, 'calibrations', side_effect=self.exchange))

    @contextmanager
    def connect(self, public, count, publish):
        self.assertEqual(public, self.home/'fake')
        publish('a'*64, count)
        yield self.home, str(self.publish.call_count), 'b'*40

    def exchange(self, folder, run, readers):
        self.assertTrue((self.runner.pending/'launch').is_file())
        packets = []
        for read in readers:
            raw = read()
            key = sha(raw)
            self.history.append(key)
            pins = cases_assets.unpack(raw, key)[-1]
            controls = dict(nop=dict(target_passed=0, preserved_passed=1),
                            oracle=dict(target_passed=1, preserved_passed=1))
            row = dict(bundle_sha256=key, cleanup=True, pins=pins, controls=controls)
            packets.append(cases._encode(self.change(row)))
        proof = dict(run=run, tls='TLSv1.3', exchanges=20, client_sha256='1'*64,
                     server_sha256='2'*64, transcript_sha256='3'*64)
        return packets, proof

    def job(self, name='batch', limit=None):
        return self.runner.run(name, limit=limit, publish=self.publish)

    @contextmanager
    def worker(self, client, *, local):
        self.assertEqual(client, self.home/'inputs')
        self.assertIs(local, self)

        def execute(kind, raw, session):
            self.assertEqual((kind, session), ('calibrate', None))
            packets, _ = self.exchange(None, None, [lambda: raw])
            return packets[0]

        yield execute

    def local(self, name='batch', limit=None, **replace):
        kwargs = dict(client=self.home/'inputs', local=self, commit='1'*40, platform_sha256='2'*64)
        kwargs.update(replace)
        with patch('r67_r71.calibration.worker', side_effect=self.worker):
            return self.runner.run_local(name, limit=limit, **kwargs)

    def freeze_local(self, platform='2'*64):
        self.local('demo')
        self.assertEqual(self.runner._demo(), '2'*64)
        for count in (24, 6, 6):
            self.assertEqual(self.local()['events'], {'eligible': count})
        self.assertEqual(self.runner.status()['selected'], 36)
        pins = cases_registration.prepare(self.private, self.queues)
        f = self.index.f
        scope = self.index.scope
        if platform is not None:
            grant = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/local-consent.json'
            (self.root/'local-consent.json').write_bytes(grant.read_bytes())
            local = dict(commit='1'*40, platform_sha256=platform, grant_sha256=api.verify_plan.LOCAL_GRANT)
            scope = test_record.local_scope(self.root, local, f.versions['B'], record.policy(scope))
        record.register(self.root, pins, scope)
        record.freeze(self.root, 'D', {'B': f.versions['B']}, f.now)

    def test_local_calibration_to_public_replay_without_hosted_calls(self):
        self.freeze_local()
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            self.local('cal-T01')
        self.local('cal-D01')
        with self.assertRaisesRegex(ValueError, 'repeated'):
            self.local('cal-D01')
        pin, files = self.runner.calibration_files('D01')
        self.assertEqual(parse(files['cal-D01.json'])['commit'], '1'*40)
        self.assertEqual(record.append(self.root, pin, files)['missing'][0], 'D01/B')
        review = verify._audit(self.root)
        with patch.object(cases, '_open', side_effect=AssertionError('reopened seal')), \
             patch.object(api.cases_screen, '_judge', side_effect=AssertionError('reopened judge')):
            self.runner.verify_calibration(review, 'D01')
            with self.assertRaisesRegex(ValueError, 'wrong calibration slot'):
                self.runner.verify_calibration(review, 'T01')
            (self.runner.jobs/'cal-D01'/'observed-0').unlink()
            with self.assertRaises(FileNotFoundError):
                self.runner.verify_calibration(review, 'D01')
        runs = {cases._read(p, 4096)['run'] for p in self.runner.jobs.glob('*/launch')}
        self.assertEqual(len(runs), 5)
        for run in runs:
            self.assertRegex(run, r'^local-[0-9a-f]{64}$')
        self.assertEqual(len(self.history), 38)
        self.publish.assert_not_called()
        self.confirm.assert_not_called()
        self.transfer.assert_not_called()

    def test_local_calibration_cannot_open_on_an_unregistered_platform(self):
        self.freeze_local('3'*64)
        with patch.object(cases, '_open', side_effect=AssertionError('opened seal')):
            with self.assertRaisesRegex(ValueError, 'unregistered calibration'):
                self.local('cal-D01')
        self.assertEqual(len(self.history), 37)
        self.assertFalse(self.runner.pending.exists())

    def test_local_demo_does_not_override_a_hosted_registration(self):
        self.freeze_local(None)
        with self.assertRaisesRegex(ValueError, 'unregistered calibration'):
            self.local('cal-D01')
        self.assertEqual(len(self.history), 37)
        self.assertFalse(self.runner.pending.exists())

    def test_local_replay_checks_receipt_projection_and_original(self):
        self.freeze_local()
        self.local('cal-D01')
        pin, files = self.runner.calibration_files('D01')
        log, data = 'cal-D01.log', 'cal-D01.json'

        def append(row, raw):
            row['log_sha256'] = sha(raw)
            body = cases._encode(row)
            record.append(self.root, dict(pin, sha256=sha(body)), {data: body, log: raw})

        bad = parse(files[log])
        bad.update(cleaned=False)
        with self.assertRaisesRegex(ValueError, 'inconsistent local calibration'):
            append(parse(files[data]), cases._encode(bad)+b'\n')
        for change in (dict(platform_sha256='3'*64), dict(commit='f'*40),
                       dict(deps_sha256=''), dict(bundle_sha256=None), dict(receipt_sha256='1'),
                       dict(oracle=dict(target_passed=0, preserved_passed=1))):
            row = dict(parse(files[data]), **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                append(row, verify_evidence.local_calibration_log(row))
        row = dict(parse(files[data]), closure_sha256='a'*64)
        append(row, verify_evidence.local_calibration_log(row))
        # A consistent public projection must still match the private original.
        review = verify._audit(self.root)
        with self.assertRaisesRegex(ValueError, 'different local calibration'):
            self.runner.verify_calibration(review, 'D01')
        self.assertEqual(len(self.history), 38)

    def test_platform_or_executor_cannot_change_after_local_demo(self):
        with self.assertRaises(ValueError):
            self.local('demo', local=None)
        self.local('demo')
        for values in (dict(platform_sha256='3'*64), dict(commit='3'*40)):
            with self.assertRaisesRegex(ValueError, 'platform'):
                self.local(limit=1, **values)
        with self.assertRaisesRegex(ValueError, 'platform'):
            self.job(limit=1)
        self.assertEqual(self.history, [self.demo])
        self.publish.assert_not_called()

    def test_hosted_demo_cannot_unlock_local_jobs(self):
        self.job('demo')
        with self.assertRaisesRegex(ValueError, 'platform'):
            self.local(limit=1)
        self.assertFalse(self.runner.pending.exists())
        self.assertEqual(self.history, [self.demo])

    def test_local_revocation_after_first_guest_stops_release(self):
        self.local('demo')
        def withdraw(row):
            (self.home/'STOP').touch()
            return row
        self.change = withdraw
        with self.assertRaisesRegex(ValueError, 'withdrawn'):
            self.local(limit=2)
        self.assertEqual(len(self.history), 2)
        self.assertEqual(self.runner.status(), dict(pending=True, received=False))
        self.assertFalse(list(self.checked.iterdir()))
        with self.assertRaises(FileNotFoundError):
            self.runner.reconcile()
        self.confirm.assert_not_called()

    def test_local_cleanup_failure_leaves_results_unconfirmed(self):
        normal = self.worker
        @contextmanager
        def fail(*args, **kwargs):
            with normal(*args, **kwargs) as execute:
                yield execute
            raise OSError('cleanup')
        self.worker = fail
        with self.assertRaisesRegex(OSError, 'cleanup'):
            self.local('demo')
        self.assertEqual(self.runner.status(), dict(pending=True, received=False))
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.local('demo')
        self.assertEqual(self.history, [self.demo])
        self.transfer.assert_not_called()

    def test_local_recovery_verifies_observed_bytes_without_reexecution(self):
        self.local('demo')
        original = api._store
        def interrupt(path, value):
            if path.name == 'closed':
                raise OSError('interrupted')
            original(path, value)
        with patch.object(api, '_store', side_effect=interrupt), self.assertRaises(OSError):
            self.local(limit=1)
        self.assertEqual(self.runner.status(), dict(pending=True, received=True))
        packet = self.runner.pending/'observed-0'
        raw = packet.read_bytes()
        row = parse(raw)
        row['controls']['nop']['target_passed'] = 1
        packet.unlink()
        api._store(packet, row)
        with self.assertRaisesRegex(ValueError, 'transcript'):
            self.runner.reconcile()
        packet.unlink()
        api._store(packet, parse(raw))
        self.assertEqual(self.runner.reconcile()['events'], {'eligible': 1})
        self.assertEqual(len(self.history), 2)
        self.confirm.assert_not_called()

    def test_demo_uses_only_pinned_synthetic_body(self):
        self.assertFalse(self.runner.status()['synthetic'])
        with self.assertRaises(FileNotFoundError):
            self.job()
        self.publish.assert_not_called()
        (self.private/'preflight.json').unlink()
        summary = self.job('demo')
        self.assertNotIn(self.demo, str(summary))
        self.assertEqual(self.history, [self.demo])
        self.assertFalse(list(self.checked.iterdir()))
        with self.assertRaises(ValueError):
            self.job('demo')
        self.publish.assert_called_once_with('a'*64, 1)

    def test_unconfirmed_receipt_is_neither_counted_nor_retried(self):
        self.job('demo')
        self.confirm.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.job(limit=2)
        self.assertEqual(self.runner.status(), dict(pending=True, received=True))
        self.assertFalse(list(self.checked.iterdir()))
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.job()
        self.confirm.side_effect = None
        self.assertEqual(self.runner.reconcile()['events'], {'eligible': 2})
        self.assertEqual(self.runner.status()['selected'], 2)
        self.assertEqual(self.transfer.call_count, 2)
        self.assertEqual(self.publish.call_count, 2)

    def test_interruption_after_receipt_closure_recovers_without_dispatch(self):
        self.job('demo')
        original = api._store
        def interrupt(path, value):
            if path.parent == self.checked and list(self.checked.iterdir()):
                raise OSError('interrupted')
            original(path, value)
        with patch.object(api, '_store', side_effect=interrupt), self.assertRaises(OSError):
            self.job(limit=2)
        self.assertTrue(self.runner.status()['pending'])
        self.assertEqual(len(list(self.checked.iterdir())), 1)
        self.runner.reconcile()
        self.assertEqual(self.runner.status()['selected'], 2)
        self.assertEqual(self.confirm.call_count, 2)
        self.assertEqual(self.transfer.call_count, 2)

    def test_missing_reply_stays_pending(self):
        self.transfer.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.job('demo')
        self.assertEqual(self.runner.status(), dict(pending=True, received=False))
        with self.assertRaises(FileNotFoundError):
            self.runner.reconcile()
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.job('demo')
        self.transfer.assert_called_once()
        self.confirm.assert_not_called()

    def test_failed_synthetic_control_does_not_unlock_real_items(self):
        def fail(row):
            row['controls']['oracle']['target_passed'] = 0
            return row
        self.change = fail
        with self.assertRaisesRegex(ValueError, 'negative'):
            self.job('demo')
        with self.assertRaisesRegex(ValueError, 'successful synthetic'):
            self.job()
        self.assertEqual(self.history, [self.demo])

    def test_cleanup_and_measurement_mismatch(self):
        self.job('demo')
        self.change = lambda r: dict(r, cleanup=False)
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.job(limit=1)
        self.assertTrue(self.runner.status()['pending'])
        self.assertFalse(list(self.checked.iterdir()))

    def test_guest_measurements_are_compared_to_catalog(self):
        self.job('demo')
        self.change = lambda r: dict(r, pins=dict(r['pins'], input_sha256='a'*64))
        with self.assertRaisesRegex(ValueError, 'mismatched'):
            self.job(limit=1)
        self.assertFalse(list(self.checked.iterdir()))
        self.confirm.assert_called_once()

    def test_archived_demo_requires_unchanged_closure(self):
        self.job('demo')
        receipt = self.runner.jobs/'demo'/'received'
        data = parse(receipt.read_bytes())
        data['proof']['exchanges'] += 1
        receipt.unlink()
        api._store(receipt, data)
        with self.assertRaisesRegex(ValueError, 'closed job drift'):
            self.job()
        self.publish.assert_called_once()

    def test_registration_during_connection_prevents_release(self):
        self.job('demo')
        self.publish.side_effect = lambda *args: self.runner.vault.parent.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, 'preflight after registration'):
            self.job(limit=1)
        self.assertEqual(self.history, [self.demo])
        self.assertEqual(self.runner.status(), dict(pending=True, received=False))

    def test_negative_receipt_is_preserved_and_no_candidate_repeats(self):
        self.job('demo')
        def fail(row):
            del row['controls']
            return dict(row, error='tests')
        self.change = fail
        self.assertEqual(self.job(limit=1)['events'], {'tests': 1})
        self.change = lambda r: r
        self.assertEqual(self.job(limit=3)['events'], {'eligible': 3})
        self.assertEqual(self.runner.status()['events'], {'eligible': 3, 'tests': 1})
        self.assertEqual(len(set(self.history)), 5)
        next(self.checked.iterdir()).unlink()
        with self.assertRaisesRegex(ValueError, 'unreconciled'):
            self.job()
        self.assertEqual(self.publish.call_count, 3)

    def test_queue_and_approval_checked_before_dispatch(self):
        self.job('demo')
        for limit in (0, 37, True):
            with self.assertRaises(ValueError):
                self.job(limit=limit)
        (self.private/'reserve-2-preflight.json').write_bytes(b'[]')
        with self.assertRaisesRegex(ValueError, 'preflight order'):
            self.job()
        (self.root/'consent.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'changed consent'):
            self.job()
        self.assertEqual(self.publish.call_count, 1)

    def test_all_queues_then_single_separately_authorized_calibration(self):
        self.job('demo')
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            self.job('cal-D01')
        for count in (24, 6, 6):
            self.assertEqual(self.job()['events'], {'eligible': count})
        self.assertEqual(self.runner.status()['selected'], 36)
        with self.assertRaisesRegex(ValueError, 'no further'):
            self.job()
        self.assertEqual(len(set(self.history)), 37)
        pins = cases_registration.prepare(self.private, self.queues)
        record.register(self.root, pins, self.index.scope)
        f = self.index.f
        record.freeze(self.root, 'D', {'B': f.versions['B']}, f.now)
        with self.assertRaisesRegex(ValueError, 'registration'):
            self.job()
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            self.job('cal-T01')
        self.assertEqual(self.publish.call_count, 4)
        self.job('cal-D01')
        self.assertEqual(len(self.history), 38)
        self.assertIn(self.history[-1], self.history[1:-1])
        with self.assertRaisesRegex(ValueError, 'repeated'):
            self.job('cal-D01')
        pin, files = self.runner.calibration_files('D01')
        row = parse(files['cal-D01.json'])
        self.assertEqual(row['bundle_sha256'], self.history[-1])
        self.assertEqual(row['id'], 'cal-D01')
        self.assertNotIn('reference_sha256', str(files))
        self.assertEqual(record.append(self.root, pin, files)['missing'][0], 'D01/B')
        verify.next_position(self.root, 'D01/B')
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            self.runner.calibration_files('D01')
        self.assertEqual(self.publish.call_count, 5)

    def test_expired_consent_stops_before_publication(self):
        with patch.object(api, '_now', return_value=api.verify_plan.SERVICE_END), self.assertRaises(ValueError):
            self.job('demo')
        self.publish.assert_not_called()
        self.assertFalse(self.runner.pending.exists())

    def test_no_bundle_opened_can_archive_only_after_independent_cleanup(self):
        self.transfer.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.job('demo')
        with patch.object(api.hosted, 'confirm_aborted') as check:
            with self.assertRaises(ValueError):
                self.runner.archive_unopened('2')
            check.assert_not_called()
            check.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                self.runner.archive_unopened('1')
            self.assertTrue(self.runner.status()['pending'])
            check.side_effect = None
            self.runner.archive_unopened('1')
            check.assert_called_with('1', 'b'*40)
        self.assertFalse(self.runner.status()['pending'])
        self.assertFalse(self.runner.status()['synthetic'])
        self.assertTrue((self.runner.jobs/'aborted-1'/'launch').is_file())
        self.assertEqual(self.publish.call_count, 1)

    def test_unconfirmed_after_opening_any_bundle_cannot_be_archived(self):
        def lost(folder, run, readers):
            readers[0]()
            raise TimeoutError
        self.transfer.side_effect = lost
        with self.assertRaises(TimeoutError):
            self.job('demo')
        with patch.object(api.hosted, 'confirm_aborted') as check:
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.runner.archive_unopened('1')
            check.assert_not_called()
        self.assertTrue(self.runner.status()['pending'])

    def test_withdrawal_during_preparation_stops_publication(self):
        prepare = self.runner._prepare
        def stop(name, limit):
            items = prepare(name, limit)
            (self.home/'STOP').touch()
            return items
        with patch.object(self.runner, '_prepare', side_effect=stop), self.assertRaises(ValueError):
            self.job('demo')
        self.publish.assert_not_called()
        self.transfer.assert_not_called()
        self.assertFalse(self.runner.pending.exists())
