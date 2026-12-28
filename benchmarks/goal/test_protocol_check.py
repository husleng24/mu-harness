"""Paid protocol controls retain their bill and never count as task attempts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import protocol_check as pc

v = pc.v
ROOT = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'


class Protocol(unittest.TestCase):
    def setUp(self):
        self.plan = v.parse((ROOT/'manifest.json').read_bytes())
        self.data = v.parse((ROOT/'evidence/protocol.json').read_bytes())
        self.row, = [r for r in map(v.parse, (ROOT/'results.jsonl').read_bytes().splitlines())
                     if r['artifact'] == 'evidence/protocol.json']
        self.prior = [(pc.POSITION, 2, v.sha((ROOT/'evidence/trial-r41-t1-codex-2.json').read_bytes()), True, '')]

    def test_unissued_hold_not_usage_or_trial(self):
        pc.verify(ROOT, self.plan, self.prior, self.row, self.data)
        ledger = dict(units=0, requests=set())
        pc.account(self.data['events'], self.plan['policy'], ledger)
        self.assertEqual(ledger['requests'], {'R41-Codex-protocol-2'})
        self.assertEqual(ledger['units'], 109200)
        self.assertNotIn(v.PROTOCOL, v.ORDER)
        with self.assertRaises(ValueError):
            v.account(self.data['events'], self.plan['policy'], ledger)

    def test_no_release_of_other_holds_or_changed_charges(self):
        for index, edit in [(0, dict(reserved_ms=0)), (0, dict(proof_sha256='a'*64)), (0, dict(output=0)),
                            (1, dict(charged=0)), (1, dict(id='other')), (1, dict(settled=False))]:
            events = deepcopy(self.data['events'])
            events[index].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                pc.account(events, self.plan['policy'], dict(units=0, requests=set()))

    def test_no_reused_approval_or_modified_observation(self):
        for edit in [dict(body_sha256='b'*64), dict(shape=[{}]), dict(shape=[])]:
            changed = deepcopy(self.data)
            changed['observations'][0].update(edit)
            with self.assertRaises(ValueError):
                pc.verify(ROOT, self.plan, self.prior, self.row, changed)
        with self.assertRaises(ValueError):
            pc.verify(ROOT, self.plan, [], self.row, self.data)


if __name__ == '__main__':
    unittest.main()
