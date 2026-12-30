"""Temporary acceptance indexes and synthetic registrations. No paid requests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verify_goal import object_digest
from . import record, verify, verify_plan as plan
from .test_verify import Fixture


def local_scope(root, local, version, policy):
    """A synthetic build with the same receipt shape as the independent Linux control."""
    config = plan.launch_config('mu run', policy)
    version['config_sha256'] = object_digest(config)
    scope = dict(local=local, grant=plan.CONSENT, baseline=version,
                 calibration='c'*64, grader='d'*64, demo='e'*64)
    measured = dict(commit=version['commit'], calibration=scope['calibration'], grader=scope['grader'],
                    executor_sha256=version['executor_sha256'], manifest_sha256=version['source_sha256'])
    receipt = dict(config=config, manifest_sha256=version['source_sha256'],
                   product_sha256=version['product_sha256'], binary_sha256=version['binary_sha256'])
    raw = record._json(dict(local=local, executor=measured, version=receipt, synthetic=scope['demo'], cleaned=True))
    (root/'evidence/local-build.json').write_bytes(raw)
    return dict(scope, build_sha256=plan.sha(raw))


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        f = self.f = Fixture(self.root)
        f.advance('D')
        self.pins = dict(tasks=f.m['tasks'], order=f.m['order'])
        (self.root/'manifest.json').write_bytes(record._json(plan.template()))
        # Only the already published terms, never an actual account or ledger.
        terms = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/consent.json'
        self.grant = json.loads(terms.read_bytes())
        (self.root/'consent.json').write_bytes(record._json(self.grant))
        (self.root/'evidence'/'authorization.json').unlink()
        self.scope = dict(platform='test-only', input='synthetic')
        f.versions['B']['config_sha256'] = object_digest(plan.launch_config('mu run', record.policy(self.scope)))

    def test_closed_registration_and_immutable_prefix(self):
        report = record.register(self.root, self.pins, self.scope)
        self.assertEqual(report['missing'][0], 'D')
        self.assertEqual(report['summary']['remaining_units'], 10**10)
        initial = verify._audit(self.root)
        with self.assertRaises(ValueError):
            record.register(self.root, self.pins, self.scope)
        with self.assertRaises(ValueError):
            record.freeze(self.root, 'V', {}, self.f.now)
        frozen = record.freeze(self.root, 'D', {'B': self.f.versions['B']}, self.f.now)
        self.assertEqual(frozen['missing'][0], 'cal-D01')
        self.assertEqual(frozen, verify.verify(self.root))
        with self.assertRaises(ValueError):
            record._publish(self.root, initial, 'manifest.json', b'not registered', {})
        self.assertEqual(frozen, verify.verify(self.root))

    def test_invalid_pin_does_not_replace_index(self):
        previous = (self.root/'results.jsonl').read_bytes()
        for name in ('../secret', 'final', 'R67'):
            with self.assertRaises((ValueError, FileExistsError)):
                record.append(self.root, dict(id=name, sha256=object_digest({})), {name+'.json': b'{}'})
        self.assertEqual((self.root/'results.jsonl').read_bytes(), previous)
        self.assertFalse((self.root/'evidence'/'final.json').exists())

    def test_changed_grant_stops_before_publication(self):
        original = (self.root/'manifest.json').read_bytes()
        for key, value in (
                ('max_ms', 1000), ('max_protocol_requests', 0), ('max_replacements', 0),
                ('max_replacements_per_position', 2), ('account', 'another'), ('clients', ['mu']),
                ('api_model', 'other'), ('authorized_window_utc', []), ('max_requests', 71),
                ('max_reservation_per_request_cny', '1'), ('price_ceiling_cny_per_million', {}),
                ('replacement_requires', []), ('scope', []), ('desktop_only', []),
                ('allowed_for_model', []), ('excluded', []), ('decision', 'withdrawn')):
            changed = dict(self.grant)
            changed[key] = value
            (self.root/'consent.json').write_bytes(record._json(changed))
            with self.subTest(key=key), self.assertRaises(ValueError):
                record.register(self.root, self.pins, self.scope)
            self.assertEqual((self.root/'manifest.json').read_bytes(), original)
            self.assertFalse((self.root/'evidence'/'authorization.json').exists())

    def test_disclose_only_a_commitment_to_private_scope(self):
        scope = dict(self.scope, review='private review detail')
        record.register(self.root, self.pins, scope)
        auth = (self.root/'evidence'/'authorization.json').read_bytes()
        self.assertEqual(set(json.loads(auth)), {'round', 'approved_ms', 'plan_sha256', 'grant_sha256'})
        manifest = (self.root/'manifest.json').read_bytes()
        self.assertEqual(json.loads(manifest)['policy']['scope_sha256'], object_digest(scope))
        self.assertNotIn(b'private review detail', auth + manifest + (self.root/'summary.json').read_bytes())

    def test_unchanged_grant_does_not_approve_policy_drift(self):
        terms = record.policy(self.scope)
        for key, value in (('max_ms', 10800001), ('max_replacements', 4), ('api_model', 'other'),
                           ('trial_units', 10**9 + 1), ('total_units', 10**10 + 1),
                           ('hold_units', 524288001), ('reserve_rates', dict(terms['reserve_rates'], output=801))):
            changed = dict(terms)
            changed[key] = value
            with self.subTest(key=key), patch.object(record, 'policy', return_value=changed):
                with self.assertRaisesRegex(ValueError, 'different authorization'):
                    record.register(self.root, self.pins, self.scope)
        self.assertFalse((self.root/'evidence'/'authorization.json').exists())

    def test_mu_product_pin_required_before_freeze(self):
        record.register(self.root, self.pins, self.scope)
        manifest = self.root/'manifest.json'
        previous = manifest.read_bytes()
        version = self.f.versions['B']
        missing = version.copy()
        del missing['product_sha256']
        for candidate in (missing, dict(version, product_sha256='not-a-digest')):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                record.freeze(self.root, 'D', {'B': candidate}, self.f.now)
            self.assertEqual(manifest.read_bytes(), previous)
        record.freeze(self.root, 'D', {'B': version}, self.f.now)
        self.assertEqual(verify._audit(self.root).versions['B'], version)

    def test_rate_schedule(self):
        terms = record.policy(self.scope)
        plan.check_limits(terms, plan.SERVICE_START)
        for window in terms['window']:
            for now in range(window['start_ms'], window['end_ms'], 60000):
                self.assertNotIn((now//3600000 + 8) % 24, range(9, 18))
        self.assertEqual(terms['scope_sha256'], object_digest(self.scope))

    def test_local_deployment_is_a_separate_scope_with_a_fixed_grant_and_build(self):
        approval = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/local-consent.json'
        path = self.root/'local-consent.json'
        path.write_bytes(approval.read_bytes())
        local = dict(commit='c'*40, platform_sha256='a'*64, grant_sha256=plan.LOCAL_GRANT)
        baseline = self.f.versions['B']
        scope = local_scope(self.root, local, baseline, record.policy(self.scope))
        with self.assertRaisesRegex(ValueError, 'scope detail'):
            record.register(self.root, self.pins, dict(scope, review='private'))
        self.assertFalse((self.root/'evidence/local-scope.json').exists())
        record.register(self.root, self.pins, scope)
        with self.assertRaisesRegex(ValueError, 'local baseline'):
            record.freeze(self.root, 'D', {'B': dict(baseline, executor_sha256='1'*64)}, self.f.now)
        record.freeze(self.root, 'D', {'B': baseline}, self.f.now)
        for item in (path, self.root/'evidence/local-scope.json', self.root/'evidence/local-build.json'):
            data = item.read_bytes()
            item.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'local'):
                verify.verify(self.root)
            item.write_bytes(data)
        self.assertEqual(verify._audit(self.root).m['policy']['local'], local)
