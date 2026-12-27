"""A real temporary journal and synthetic model transport. No credentials or guest."""
from io import BytesIO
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
        self.plan['tasks']['D1']['prompt_sha256'] = v.sha(b'public')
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

    def serve(self, *, task=b'public', vote=True, proposal=None, change_body=False, save=None, replies=None, sink=None):
        self.send.side_effect = replies or [(200, encode(response())), (200, encode(response('done')))]
        self.sink, self.audit, self.votes = sink or BytesIO(), [], []
        self.gate = self.start()
        prompt = request()
        prompt['messages'][1]['content'] = v.canonical(dict(task='drift' if change_body else task.decode()))
        first = encode(prompt)
        call = response()['choices'][0]['message']['tool_calls'][0]['function']
        args = call['arguments'].encode() if proposal is None else proposal
        prompt['messages'].extend([response()['choices'][0]['message'],
                                   dict(role='tool', tool_call_id='call_0', content='synthetic observation')])
        second = encode(prompt)
        frames = (b'1 open 70 4096 %d\n' % len(task)+task+b'2 model %d\n' % len(first)+first
                  +b'3 approve 2 1 1 9 %d\nread_file' % len(args)+args+b'4 model %d\n' % len(second)+second)

        def approve(*fields):
            self.votes.append(fields)
            return fields[0] == 1 or vote

        def record(item):
            self.audit.append(item)
            return True

        return self.gate.serve_submission(BytesIO(frames), self.sink, task=task, authorize=approve,
                                          record=save or record)

    def test_native_pipe_requires_per_action_grants_and_settlement(self):
        self.assertEqual(self.serve(vote=False), (2, 0, 1))
        self.assertEqual([v[4] for v in self.votes], [b'open', b'read_file'])
        self.assertIn(b'3 no\n4 model ', self.sink.getvalue())
        self.assertTrue(self.sink.getvalue().endswith(encode(response('done'))))
        self.assertEqual([r['kind'] for r in self.audit], ['authorization', 'model', 'authorization', 'model'])
        self.assertFalse(self.audit[2]['allowed'])
        self.assertNotIn('sample', v.canonical(self.audit))
        self.assertNotIn('public', v.canonical(self.audit))
        self.assertEqual([r['id'] for r in self.audit if r['kind'] == 'model'],
                         [row['id'] for row in self.book.events(v.ORDER[0])])
        with self.assertRaises(meter.Stopped):
            self.gate.exchange(encode(request()))

    def test_native_pipe_rejects_changed_task_before_transmission(self):
        for opts in [dict(task=b'other'), dict(change_body=True)]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.serve(**opts)
            self.assertFalse(self.send.call_count)
            self.assertFalse(self.book.events(v.ORDER[0]))

    def test_native_pipe_never_asks_about_substituted_arguments(self):
        with self.assertRaises(ValueError):
            self.serve(proposal=b'{"path":"other"}')
        self.assertEqual(len(self.votes), 1)
        self.assertNotIn(b'3 yes\n', self.sink.getvalue())
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(self.book.status()['pending'])
        with self.assertRaises(meter.Stopped):
            self.gate.exchange(encode(request()))

    def test_unconfirmed_record_stops_before_response_release(self):
        with self.assertRaises(ValueError):
            self.serve(save=lambda item: item['kind'] != 'model')
        self.assertEqual(self.sink.getvalue(), b'1 yes\n')
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(self.book.status()['pending'])
        self.assertEqual(len(self.book.events(v.ORDER[0])), 1)

    def test_stopped_before_release_does_not_send_an_action(self):
        def revoke(row):
            if row['kind'] == 'authorization' and row['action'] == 1:
                self.gate.stop()
            return True

        with self.assertRaises(ValueError):
            self.serve(save=revoke)
        self.assertEqual(len(self.votes), 2)
        self.assertNotIn(b'3 yes', self.sink.getvalue())
        self.assertEqual(self.send.call_count, 1)

    def test_broken_pipe_after_settlement_does_not_restart_or_lose_charge(self):
        class Broken(BytesIO):
            def write(self, data):
                if data.startswith(b'2 model '):
                    raise BrokenPipeError
                return super().write(data)

        with self.assertRaises(BrokenPipeError):
            self.serve(sink=Broken())
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(self.book.events(v.ORDER[0])), 1)
        self.assertIsNone(self.book.status()['pending'])
        with self.assertRaises(ValueError):
            self.start()

    def test_pipe_drops_reply_and_retains_hold_after_unknown_charge(self):
        with self.assertRaises(meter.Stopped):
            self.serve(replies=[TimeoutError()])
        self.assertTrue(self.book.status()['pending'])
        self.assertEqual(self.sink.getvalue(), b'1 yes\n')
        self.assertEqual(len(self.votes), 1)
        self.assertEqual(self.send.call_count, 1)
        with self.assertRaises(ValueError):
            self.start()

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
