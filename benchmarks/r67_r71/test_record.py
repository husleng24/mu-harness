"""Temporary acceptance indexes and synthetic registrations. No paid requests."""
import json
from pathlib import Path
import tempfile
import unittest

from verify_goal import object_digest
from . import record, verify, verify_plan as plan
from .test_verify import Fixture


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        f = self.f = Fixture(self.root)
        f.advance('D')
        self.pins = dict(tasks=f.m['tasks'], order=f.m['order'])
        (self.root/'manifest.json').write_bytes(record._json(plan.template()))
        grant = dict(round=plan.ROUND, cases=36, first_attempts=60, total_cny=100, trial_cny=10,
                     max_requests=70, model=plan.SERVICE['model'], effort='high')
        (self.root/'consent.json').write_bytes(record._json(grant))
        (self.root/'evidence'/'authorization.json').unlink()
        self.scope = dict(platform='test-only', input='synthetic')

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

    def test_rate_schedule(self):
        terms = record.policy(self.scope)
        plan.check_limits(terms, plan.SERVICE_START)
        for window in terms['window']:
            for now in range(window['start_ms'], window['end_ms'], 60000):
                self.assertNotIn((now//3600000 + 8) % 24, range(9, 18))
        self.assertEqual(terms['scope_sha256'], object_digest(self.scope))
