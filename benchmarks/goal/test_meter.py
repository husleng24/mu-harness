"""Synthetic transports only. Never inspect accounts, environment variables or protected trials."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import journal, meter
from goal.test_goal import experiment
import verify_goal as v

POSITION = 'R34/D1/A'
ALIAS = 'deepseek-flash'
MODEL = 'DeepSeek-V4.1-Flash-1214'
HOLD = 524288000


def wire(protocol):
    if protocol == 'chat':
        query = dict(messages=[dict(role='user', content='fixture')], max_tokens=20, reasoning_effort='high')
        usage = dict(prompt_tokens=8, completion_tokens=3, prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=6)
        reply = dict(choices=[dict(finish_reason='stop', message=dict(role='assistant', content='ok'))])
    else:
        query = dict(input=[dict(role='user', content='fixture')], max_output_tokens=20, reasoning=dict(effort='high'))
        usage = dict(input_tokens=8, output_tokens=3, input_tokens_details=dict(cached_tokens=2))
        reply = dict(status='completed', output=[dict(type='message', role='assistant', content=[])])
    query.update(model=ALIAS, stream=False)
    reply.update(model=ALIAS, usage=dict(usage, total_tokens=11))
    return query, reply


def payload(value):
    return v.canonical(value).encode()


class MeterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.manifest = experiment()
        self.manifest['policy'].update(model=MODEL, effort='high', service='DeepSeek',
            authorization_sha256=v.sha(meter.APPROVAL.read_bytes()), max_requests=70,
            max_ms=10800000, trial_units=1000000000, total_units=3000000000,
            reserve_rates=dict(hit=4, miss=200, output=800), rates=dict(hit=2, miss=100, output=400),
            window=dict(start_ms=1000, end_ms=5000))
        self.manifest['plan_sha256'] = v.plan_digest(self.manifest)
        self.book = journal.create(self.folder, self.manifest)
        self.sent = []
        self.now = 1000
        clock = patch('time.time_ns', side_effect=lambda: self.now*1000000)
        clock.start()
        self.addCleanup(clock.stop)

    def approve(self, position, protocol, rid, outbound):
        return dict(plan_sha256=self.book.plan, position=position, protocol=protocol, id=rid,
                    body_sha256=v.sha(outbound), model=MODEL, effort='high', service='DeepSeek', deadline_ms=4999,
                    input_bound=128, isolated=True, authorized=True, grader_ready=True, price_current=True)

    def send(self, protocol, body, deadline):
        self.assertEqual(deadline, 4999)
        self.sent.append(body)
        self.assertEqual(self.book.status()['reserved'], HOLD)
        self.now += 100
        return 200, payload(wire(protocol)[1])

    def test_two_protocols_same_usage_and_durable_precommit(self):
        for i, protocol in enumerate(('chat', 'responses'), 1):
            query, reply = wire(protocol)
            gate = meter.Meter(self.book, POSITION, protocol, self.approve, self.send)
            self.assertEqual(gate.exchange(str(i), payload(query)), payload(reply))
            self.assertEqual(self.book.status()['charged'], 1804*i)
            self.assertIsNone(self.book.status()['pending'])
        events = journal.Journal(self.folder, self.manifest).events(POSITION)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(events[0]['model'], MODEL)
        self.assertEqual(events[0]['reserved'], HOLD)
        self.assertNotIn('fixture', v.canonical(events))
        self.assertEqual(v.account(events, self.book.policy, dict(units=0, requests=set())), 3608)

    def test_replacement_requires_matching_amendment_grant_and_request_id(self):
        def approve(*args):
            return dict(self.approve(*args), trial=2)

        query, reply = map(payload, wire('chat'))
        self.assertEqual(meter.Meter(self.book, POSITION, 'chat', self.approve, self.send).exchange('first', query),
                         reply)
        self.book.finish(POSITION, 'a'*64, invalid=True)
        with self.assertRaisesRegex(meter.Stopped, 'reservation'):
            meter.Meter(self.book, POSITION, 'chat', approve, self.send, trial=2).exchange('second', query)
        amendment = dict(position=POSITION, plan_sha256=self.book.plan, authorization_sha256='b'*64,
                         original_sha256='a'*64)
        revised = journal.Journal(self.folder, dict(self.manifest, amendments=[amendment]))
        with self.assertRaisesRegex(meter.Stopped, 'preflight'):
            meter.Meter(revised, POSITION, 'chat', self.approve, self.send, trial=2).exchange('second', query)
        with self.assertRaisesRegex(meter.Stopped, 'preflight'):
            meter.Meter(revised, POSITION, 'chat', approve, self.send).exchange('second', query)
        with self.assertRaisesRegex(meter.Stopped, 'reservation'):
            meter.Meter(revised, POSITION, 'chat', approve, self.send, trial=2).exchange('first', query)
        self.assertEqual(self.sent, [query])
        gate = meter.Meter(revised, POSITION, 'chat', approve, self.send, trial=2)
        self.assertEqual(gate.exchange('second', query), reply)
        self.assertEqual(self.sent, [query, query])
        self.assertEqual([e['id'] for e in revised.events(POSITION)], ['first'])
        self.assertEqual([e['id'] for e in revised.events(POSITION, trial=2)], ['second'])
        self.assertEqual(revised.status()['charged'], 3608)

    def test_reject_invalid_attempt_numbers_before_sending(self):
        for number in (0, True, 2.0, 3):
            with self.subTest(number=number), self.assertRaises(ValueError):
                meter.Meter(self.book, POSITION, 'chat', self.approve, self.send, trial=number)
        self.assertFalse(self.sent)

    def test_frozen_limit_precedes_disclosure_and_holds_for_both_protocols(self):
        folder = self.folder/'limits'
        folder.mkdir(mode=0o700)
        plan = dict(self.manifest, policy=dict(self.manifest['policy'], max_tokens=21))
        plan['plan_sha256'] = v.plan_digest(plan)
        book = journal.create(folder, plan)
        for protocol in ('chat', 'responses'):
            with patch.object(self, 'approve', wraps=self.approve) as review:
                gate = meter.Meter(book, POSITION, protocol, review, self.send)
                with self.assertRaises(meter.Stopped):
                    gate.exchange('changed', payload(wire(protocol)[0]))
                review.assert_not_called()
        self.assertFalse(self.sent)
        self.assertFalse(book.events(POSITION))

    def test_disjoint_frozen_windows_share_one_budget_without_extending_attempts(self):
        folder = self.folder/'windows'
        folder.mkdir(mode=0o700)
        windows = [dict(start_ms=1000, end_ms=5000), dict(start_ms=9000, end_ms=15000)]
        plan = dict(self.manifest, policy=dict(self.manifest['policy'], window=windows))
        plan['plan_sha256'] = v.plan_digest(plan)
        self.book = journal.create(folder, plan)
        body = payload(wire('chat')[0])
        first, second = v.ORDER[:2]
        meter.Meter(self.book, first, 'chat', self.approve, self.send).exchange('a', body)
        for instant in (5000, 8000, 9000):
            self.now = instant
            with self.subTest(instant=instant), self.assertRaises(ValueError):
                journal.Journal(folder, plan).reserve(first, 'b', 10, 2)
        self.assertEqual(len(self.book.events(first)), 1)
        self.book.finish(first, 'a'*64)

        def approve(*args):
            return dict(self.approve(*args), deadline_ms=15000)
        def send(protocol, data, deadline):
            self.assertEqual(deadline, 15000)
            return 200, payload(wire(protocol)[1])
        self.book = journal.Journal(folder, plan)
        meter.Meter(self.book, second, 'chat', approve, send).exchange('b', body)
        one, two = self.book.events(first), self.book.events(second)
        self.assertEqual(self.book.status()['charged'], 3608)
        self.assertEqual(self.book.status()['remaining'], 3000000000-3608)
        with self.assertRaises(ValueError):
            v.account(one+two, plan['policy'], dict(units=0, requests=set()))
        with self.assertRaises(ValueError):
            v.check_time(plan['policy'], 4998, 9000)
        for bad in [[], windows[::-1], windows*2, [windows[0], dict(start_ms=4999, end_ms=5001)],
                    [windows[0], dict(start_ms=9000, end_ms=9000)], [windows[0], 1]]:
            with self.assertRaises(ValueError):
                v.reserve_rates(dict(plan['policy'], window=bad))

    def test_reopened_attempt_cannot_renew_its_clock(self):
        # Only one millisecond remains in the attempt, but two in the price window.
        folder = self.folder/'short'
        folder.mkdir(mode=0o700)
        plan = dict(self.manifest, policy=dict(self.manifest['policy'], max_ms=3999))
        plan['plan_sha256'] = v.plan_digest(plan)
        self.book = journal.create(folder, plan)
        body = payload(wire('chat')[0])
        reply = payload(wire('chat')[1])
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, self.send)
        self.assertEqual(gate.exchange('first', body), reply)
        before = self.book.status()
        self.now = 4998

        def extend(*args):
            return dict(self.approve(*args), deadline_ms=5000)

        def instant(protocol, data, deadline):
            self.sent.append(deadline)
            return 200, reply

        for book in (self.book, journal.Journal(folder, plan)):
            with self.assertRaisesRegex(meter.Stopped, 'reservation'):
                meter.Meter(book, POSITION, 'chat', extend, instant).exchange('late', body)
            self.assertEqual(book.status(), before)
            self.assertEqual(len(book.events(POSITION)), 1)
            self.assertEqual(self.sent, [body])

        reopened = journal.Journal(folder, plan)
        gate = meter.Meter(reopened, POSITION, 'chat', self.approve, instant)
        self.assertEqual(gate.exchange('just-in-time', body), reply)
        self.assertEqual(self.sent, [body, 4999])
        self.assertEqual([e['reserved_ms'] for e in reopened.events(POSITION)], [1000, 4998])

    def test_expiry_while_waiting_for_reservation_creates_no_hold(self):
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, self.send)
        with patch('time.time_ns', side_effect=[1_000_000_000, 4_999_000_000]):
            with self.assertRaisesRegex(meter.Stopped, 'reservation'):
                gate.exchange('expired', payload(wire('chat')[0]))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.book.status()['pending'])
        self.assertEqual(self.book.events(POSITION), [])

    def test_review_sees_exact_outbound_bytes_before_any_hold(self):
        query = payload(wire("chat")[0])
        reviews = []

        def review(position, protocol, rid, outbound):
            reviews.append((outbound, self.book.status()["pending"]))
            grant = self.approve(position, protocol, rid, outbound)
            return dict(grant, authorized=outbound is query)

        gate = meter.Meter(self.book, POSITION, "chat", review, self.send)
        with self.assertRaisesRegex(meter.Stopped, "preflight"):
            gate.exchange("different", query+b" ")
        self.assertEqual(reviews, [(query+b" ", None)])
        self.assertFalse(self.sent)
        self.assertEqual(self.book.events(POSITION), [])
        gate = meter.Meter(self.book, POSITION, "chat", review, self.send)
        gate.exchange("approved", query)
        self.assertEqual(reviews[-1], (query, None))
        self.assertIs(self.sent[0], reviews[-1][0])

    def test_preflight_scope_price_and_identity(self):
        base = payload(wire('chat')[0])
        for change in [dict(authorized=False), dict(isolated=False), dict(grader_ready=False),
                       dict(price_current=False), dict(model='different'), dict(effort='max'),
                       dict(service='other'), dict(plan_sha256='1'*64), dict(position='R34/D3/A'),
                       dict(id='other'), dict(body_sha256='3'*64), dict(deadline_ms=5001),
                       dict(input_bound=1048577), dict(input_bound=True)]:
            def fail(*args):
                return dict(self.approve(*args), **change)
            with self.subTest(change=change), self.assertRaises(meter.Stopped):
                meter.Meter(self.book, POSITION, 'chat', fail, self.send).exchange('req', base)
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.book.status()['pending'])

    def test_request_cannot_override_approval(self):
        for protocol, change in [('chat', dict(stream=True)), ('chat', dict(n=2)),
                                 ('chat', dict(reasoning_effort='max')), ('chat', dict(model='other')),
                                 ('chat', dict(max_tokens=393217)), ('chat', dict(max_tokens=True)),
                                 ('responses', dict(reasoning=dict(effort='low'))),
                                 ('responses', dict(max_output_tokens=0)), ('responses', dict(store=True))]:
            with self.subTest(change=change), self.assertRaises(meter.Stopped):
                gate = meter.Meter(self.book, POSITION, protocol, self.approve, self.send)
                gate.exchange('req', payload(dict(wire(protocol)[0], **change)))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.book.status()['pending'])

    def test_manifest_cannot_raise_limits_or_change_rates(self):
        for index, change in enumerate([dict(max_requests=71), dict(max_ms=10800001), dict(effort='max'),
                dict(trial_units=1000000001), dict(total_units=3000000001), dict(model='other'),
                dict(authorization_sha256='1'*64), dict(rates=dict(hit=2, miss=101, output=400)),
                dict(service='other'), dict(reserve_rates=dict(hit=5, miss=200, output=800))]):
            data = dict(self.manifest, policy=dict(self.manifest['policy'], **change))
            data['plan_sha256'] = v.plan_digest(data)
            folder = self.folder/str(index)
            folder.mkdir(mode=0o700)
            book = journal.create(folder, data)
            with self.subTest(change=change), self.assertRaises(meter.Stopped):
                meter.Meter(book, POSITION, 'chat', self.approve, self.send).exchange('req', payload(wire('chat')[0]))
            self.assertIsNone(book.status()['pending'])
        self.assertEqual(self.sent, [])

    def test_interruption_and_restart_do_not_replay(self):
        def interrupt(*args):
            self.sent.append(True)
            raise TimeoutError('sensitive-provider-detail')
        query = payload(wire('chat')[0])
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, interrupt)
        with self.assertRaises(meter.Stopped) as caught:
            gate.exchange('lost', query)
        self.assertNotIn('sensitive-provider-detail', str(caught.exception))
        for job in (gate, meter.Meter(journal.Journal(self.folder, self.manifest), POSITION, 'chat',
                                      self.approve, self.send)):
            with self.assertRaises(meter.Stopped):
                job.exchange('next', query)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.book.status()['reserved'], HOLD)

    def test_ambiguous_usage_is_not_released(self):
        for protocol, changes in [('responses', dict(input_tokens_details={})),
                                  ('responses', dict(input_tokens_details=dict(cached_tokens=9))),
                                  ('chat', dict(prompt_cache_hit_tokens=7)), ('chat', dict(total_tokens=12)),
                                  ('chat', dict(completion_tokens=True)), ('chat', dict(prompt_tokens=-1))]:
            reply = wire(protocol)[1]
            reply['usage'].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                meter.usage(protocol, reply)

    def test_window_and_budget_block_transport_before_dispatch(self):
        for clock in [999, 5000]:
            self.now = clock
            with self.assertRaises(meter.Stopped):
                meter.Meter(self.book, POSITION, 'chat', self.approve, self.send).exchange('x', payload(wire('chat')[0]))
        self.now = 1000
        m = dict(self.manifest, policy=dict(self.manifest['policy'], total_units=HOLD-1))
        m['plan_sha256'] = v.plan_digest(m)
        folder = self.folder/'insufficient'
        folder.mkdir(mode=0o700)
        self.book = journal.create(folder, m)
        with self.assertRaisesRegex(meter.Stopped, 'reservation'):
            meter.Meter(self.book, POSITION, 'chat', self.approve, self.send).exchange('x', payload(wire('chat')[0]))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.book.status()['pending'])

    def test_valid_responses_envelope_with_null_error(self):
        def answer(*args):
            return 200, payload(dict(wire('responses')[1], error=None, incomplete_details=None))
        result = meter.Meter(self.book, POSITION, 'responses', self.approve, answer)
        self.assertTrue(result.exchange('x', payload(wire('responses')[0])))

    def test_http_failure_keeps_full_hold(self):
        reply = payload(wire('chat')[1])
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, lambda *args: (429, reply))
        with self.assertRaises(meter.Stopped):
            gate.exchange('x', payload(wire('chat')[0]))
        self.assertEqual(self.book.status()['reserved'], HOLD)

    def test_request_output_ceiling_withholds_metered_response(self):
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, self.send)
        with self.assertRaisesRegex(meter.Stopped, 'release'):
            gate.exchange('x', payload(dict(wire('chat')[0], max_tokens=2)))
        self.assertEqual(self.book.status()['charged'], 1804)

    def test_above_global_ceiling_cannot_be_settled(self):
        def answer(*args):
            reply = wire('responses')[1]
            reply['usage'].update(output_tokens=393217, total_tokens=393225)
            return 200, payload(reply)
        gate = meter.Meter(self.book, POSITION, 'responses', self.approve, answer)
        with self.assertRaisesRegex(meter.Stopped, 'reconciliation'):
            gate.exchange('x', payload(wire('responses')[0]))
        self.assertEqual(self.book.status()['pending'], 'x')

    def test_http_failure_records_only_status_and_keeps_reservation(self):
        gate = meter.Meter(self.book, POSITION, 'chat', self.approve, lambda *_: (429, b'private error'))
        with self.assertRaises(meter.Stopped) as stopped:
            gate.exchange('once', payload(wire('chat')[0]))
        self.assertEqual(str(stopped.exception), 'exchange stopped at transport HTTP 429')
        self.assertEqual(self.book.status()['pending'], 'once')
        self.assertEqual(self.book.status()['reserved'], HOLD)

    def test_duplicate_response_key(self):
        def malformed(*args):
            return 200, b'{"model":"mislabelled",'+payload(wire('chat')[1])[1:]
        with self.assertRaises(meter.Stopped):
            meter.Meter(self.book, POSITION, 'chat', self.approve, malformed).exchange('x', payload(wire('chat')[0]))
        self.assertEqual(self.book.status()['pending'], 'x')

    def test_changed_model_and_time_after_reservation(self):
        def mismatch(*args):
            return 200, payload(dict(wire('responses')[1], model='other'))
        with self.assertRaises(meter.Stopped):
            meter.Meter(self.book, POSITION, 'responses', self.approve, mismatch).exchange('x', payload(wire('responses')[0]))
        self.assertEqual(self.book.status()['pending'], 'x')

    def test_cross_window_does_not_return_reply(self):
        def late(*args):
            self.now = 5000
            return 200, payload(wire('chat')[1])
        with self.assertRaises(meter.Stopped):
            meter.Meter(self.book, POSITION, 'chat', self.approve, late).exchange('x', payload(wire('chat')[0]))
        self.assertEqual(self.book.status()['reserved'], HOLD)

    def test_reply_is_withheld_on_reconciliation_failure(self):
        with patch.object(self.book, 'reconcile', side_effect=OSError('disk')):
            with self.assertRaises(meter.Stopped):
                meter.Meter(self.book, POSITION, 'chat', self.approve, self.send).exchange('x', payload(wire('chat')[0]))
        self.assertEqual(self.book.status()['pending'], 'x')

    def test_valid_usage_on_unusable_reply_is_still_debited(self):
        def incomplete(*args):
            return 200, payload(dict(wire('responses')[1], status='incomplete'))
        gate = meter.Meter(self.book, POSITION, 'responses', self.approve, incomplete)
        with self.assertRaises(meter.Stopped):
            gate.exchange('cut', payload(wire('responses')[0]))
        self.assertEqual(self.book.status()['charged'], 1804)
        with self.assertRaises(meter.Stopped):
            gate.exchange('retry', payload(wire('responses')[0]))
        self.assertEqual(len(self.book.events(POSITION)), 1)


if __name__ == '__main__':
    unittest.main()
