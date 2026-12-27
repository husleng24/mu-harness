"""A real temporary journal and synthetic model transport. No credentials or guest."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import attempt, journal, meter, transport
from goal.journal import v
from goal.test_goal import experiment
from goal.test_mu_chat import encode, request, response


class Attempt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = experiment()
        raw = meter.APPROVAL.read_bytes()
        terms = v.parse(raw)
        policy = self.plan['policy']
        policy.update({k: terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates',
                                             'trial_units', 'total_units', 'max_requests')})
        policy.update(service='DeepSeek', authorization_sha256=v.sha(raw), accelerator='kvm',
                      window=dict(start_ms=1000, end_ms=5000))
        self.plan['plan_sha256'] = v.plan_digest(self.plan)
        self.book = journal.create(self.root, self.plan)
        self.launch = dict(self.plan['tasks']['D1'])
        self.launch.update({k: policy[k] for k in attempt.PLATFORM})
        self.enterContext(patch('time.time_ns', return_value=1000*1_000_000))
        self.review = self.enterContext(patch.object(v, 'next_trial', return_value=(self.plan, [])))
        self.send = self.enterContext(patch.object(transport, '_exchange', return_value=(200, encode(response()))))
        self.proofs = []

    def approve(self, position, protocol, rid, body):
        self.proofs.append(body)
        return dict(plan_sha256=self.book.plan, position=position, protocol=protocol, id=rid,
                    body_sha256=v.sha(body), service='DeepSeek', model=self.book.policy['model'], effort='high',
                    deadline_ms=4999, input_bound=128, authorized=True, isolated=True, grader_ready=True,
                    price_current=True)

    def start(self):
        return attempt.Attempt(self.root, self.root, v.ORDER[0], self.launch, self.approve,
                               key='synthetic-only', max_tokens=4096)

    def test_send_once_consume_receipts_no_restart(self):
        gate = self.start()
        body = encode(request())
        wire, receipt = gate.exchange(body)
        self.assertEqual(wire, encode(response()))
        self.assertEqual(self.proofs, [body])
        self.assertEqual(self.send.call_args.args[2], body)
        self.assertEqual(receipt['request_sha256'], v.sha(body))
        self.assertEqual(self.book.events(v.ORDER[0])[0]['id'], receipt['id'])
        with self.assertRaises(ValueError):
            self.start()
        gate.stop()
        with self.assertRaises(meter.Stopped):
            gate.exchange(body)
        self.assertEqual(self.send.call_count, 1)

    def test_unknown_charge_cannot_dispatch_again(self):
        self.send.side_effect = TimeoutError
        gate = self.start()
        for _ in range(2):
            with self.assertRaises(meter.Stopped):
                gate.exchange(encode(request()))
        self.assertTrue(self.book.status()['pending'])
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.send.call_count, 1)

    def test_mismatch_never_binds_a_transport(self):
        with patch.object(transport, 'deepseek_meter') as bind:
            for field in (*attempt.PLATFORM, *v.TASK_DIGESTS):
                old, self.launch[field] = self.launch[field], 'wrong'
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.start()
                self.launch[field] = old
            self.review.return_value = self.plan, [('unmatched', 1, 'a'*64, False, 'b'*64)]
            with self.assertRaises(ValueError):
                self.start()
            bind.assert_not_called()
        self.assertFalse(self.proofs)
        self.assertFalse(self.book.events(v.ORDER[0]))


if __name__ == '__main__':
    unittest.main()
