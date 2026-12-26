"""No service access. Keep the failed action and fail closed on missing proof."""
import copy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recheck


class Recheck(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in (HERE/'live.jsonl').read_text().splitlines()]

    def audit(self, rows):
        return recheck.audit(rows, True, self.rows[0]['sha'])

    def corrupt(self, kind, request=None, **changes):
        rows = copy.deepcopy(self.rows)
        row = next(r for r in rows if r['kind']==kind and (request is None or r['request']==request))
        row.update(changes)
        with self.assertRaises((AssertionError, KeyError, ValueError)):
            self.audit(rows)

    def test_actual_optional_read_error_remains_visible(self):
        report = self.audit(self.rows)
        self.assertFalse(report['all_actions_ok'])
        self.assertEqual(report['read_errors'], [3])
        self.assertEqual(report['estimate_cny'], '0.01120288')

    def test_no_failed_read_can_supply_required_evidence(self):
        self.corrupt('observation', 2, status='error')
        self.corrupt('observation', 2, source='unknown')
        self.corrupt('observation', 3, source=self.rows[1]['sha256'])
        self.corrupt('observation', 3, attempted=False)
        self.corrupt('observation', 3, status='denied')

    def test_effects_and_retest_are_required(self):
        for request in (6, 8, 10):
            self.corrupt('observation', request, status='error')
            self.corrupt('review', request, allowed=False)
            self.corrupt('review', request, model=1)
        self.corrupt('observation', 6, test_exit=0)
        self.corrupt('observation', 8, durable=False)
        self.corrupt('observation', 10, test_exit=1)
        self.corrupt('verdict', wrong=1)
        self.corrupt('verdict', sha256=self.rows[1]['sha256'])

    def test_incomplete_or_simulated_is_not_paid_evidence(self):
        self.corrupt('accounting', finished=False)
        self.corrupt('accounting', http=4)
        self.corrupt('attempt', live=False)
        self.corrupt('usage', units=0)
        self.corrupt('total', measured=4)
        with self.assertRaises((AssertionError, ValueError)):
            self.audit([r for r in self.rows if r['kind']!='usage'])


if __name__=='__main__':
    unittest.main()
