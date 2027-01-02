"""Daily comparison controls. No real ledger, credential, project or HTTP call."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import daily_model as model
from goal import meter


TASK = 'Find the regression.'
KEY = 'synthetic-test-key'


def packet(content=TASK, **changes):
    fields = dict(model='deepseek-flash', reasoning_effort='high', stream=False,
                  max_tokens=65536, messages=[dict(role='user', content=content)])
    return meter.v.canonical(fields | changes).encode()


def reply(hit=10, miss=20, out=6, **changes):
    choice = dict(message=dict(role='assistant', content='READY'), finish_reason='stop')
    data = dict(model='deepseek-flash', choices=[choice], usage=dict(
        prompt_cache_hit_tokens=hit, prompt_cache_miss_tokens=miss, prompt_tokens=hit+miss,
        completion_tokens=out, total_tokens=hit+miss+out))
    return dict(status=200, outcome='complete'), meter.v.canonical(data | changes).encode()


class Budget(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        folder = patch.object(model, 'DIRECTORY', self.directory)
        folder.start()
        self.addCleanup(folder.stop)
        sender = patch.object(model.transport, 'exchange_once', return_value=reply())
        self.post = sender.start()
        self.addCleanup(sender.stop)

    def session(self, label='P0-mu', task=TASK):
        return model.Session(self.directory, label, task, KEY)

    def test_hold_precedes_delivery_and_billing_survives_restart(self):
        def respond(path, key, body, deadline):
            self.assertEqual((path, key, body), ('/chat/completions', KEY, packet()))
            state = model.status(self.directory)
            self.assertEqual(state['reserved'], 262144000)
            self.assertIsNotNone(state['pending'])
            return reply()

        self.post.side_effect = respond
        with self.session() as s:
            self.assertEqual(s.exchange(1, packet()), reply()[1])
            self.assertEqual((s.requests, s.cost_units), (1, 8840))
            self.assertEqual(s.usage, dict(hit=10, miss=20, input=30, output=6))
        with self.assertRaises(ValueError), self.session():
            self.fail('duplicate')
        with self.session('A1-pi') as s:
            s.exchange(1, packet())
        state = model.status(self.directory)
        self.assertIsNone(state['pending'])
        self.assertEqual(state['charged'], 17680)
        stored = (self.directory/'daily.sqlite3').read_bytes()
        for text in (KEY, TASK, 'READY'):
            self.assertNotIn(text.encode(), stored)

    def test_invalid_request_stops_before_post(self):
        for body in (packet('unrelated'), packet(TASK+KEY), packet(TASK+'sk-'+'x'*32),
                     packet(tools=[dict(type='web_search')]),
                     packet([dict(type='text', text=TASK), dict(type='image_url', image_url='remote')]),
                     packet(stream=True), packet(reasoning_effort='low'), packet(max_tokens=65537),
                     packet(model='other'), b'{invalid'):
            with self.subTest(body=body), self.session() as s:
                self.assertRaises(meter.Stopped, s.exchange, 1, body)
                self.assertRaises(meter.Stopped, s.exchange, 1, packet())
        with self.session() as s:
            self.assertRaises(meter.Stopped, s.exchange, 2, packet())
        with self.session() as s, patch.object(model.time, 'monotonic_ns', return_value=2**63):
            self.assertRaises(meter.Stopped, s.exchange, 1, packet())
        self.post.assert_not_called()

    def test_probe_and_trial_limits(self):
        with self.session('probe', model.PROBE) as s:
            s.exchange(1, packet(model.PROBE))
            self.assertRaises(meter.Stopped, s.exchange, 2, packet(model.PROBE))
        with self.session('P0-mini') as s:
            for seq in range(1, 71):
                s.exchange(seq, packet())
            self.assertRaises(meter.Stopped, s.exchange, 71, packet())
        self.assertEqual(self.post.call_count, 71)

    def test_three_client_openings_and_model_mismatch(self):
        for client, content in (('mu', meter.v.canonical(dict(task=TASK, workspace_rules=None))),
                                ('pi', [dict(type='text', text=TASK)]), ('mini', 'Task: '+TASK)):
            with self.session('A2-'+client) as s:
                self.assertEqual(s.exchange(1, packet(content)), reply()[1])
        self.post.return_value = reply(model_version='different')
        with self.session('B3-old') as s:
            self.assertRaises(meter.Stopped, s.exchange, 1, packet())
        self.assertEqual(model.status(self.directory)['charged'], 4*8840)

    def test_trial_and_total_caps_include_every_outstanding_reservation(self):
        self.post.return_value = reply(0, 1048576, 65536)
        names = [f'{batch}{n}-{agent}' for batch in 'AB' for n in '123' for agent in ('mu', 'pi', 'mini')]
        for index, name in enumerate(names[:13]):
            with self.session(name) as s:
                count = 3 if index < 12 else 2
                for seq in range(1, count+1):
                    s.exchange(seq, packet())
                self.assertRaises(meter.Stopped, s.exchange, count+1, packet())
        self.assertEqual(self.post.call_count, 38)
        self.assertEqual(model.status(self.directory)['charged'], 38*262144000)

    def test_incomplete_reply_is_billable_but_never_released(self):
        self.post.return_value = reply(choices=[])
        with self.session() as s:
            self.assertRaises(meter.Stopped, s.exchange, 1, packet())
            self.assertRaises(meter.Stopped, s.exchange, 2, packet())
        self.assertEqual(model.status(self.directory)['charged'], 8840)
        self.post.assert_called_once()

    def assert_receipt(self, session, reason):
        event, = session.receipts
        self.assertEqual(event['finish_reason'], reason)
        with model._Book(self.directory).transaction() as db:
            stored, = db.execute('SELECT event FROM requests WHERE position=?', (session.position,)).fetchone()
        self.assertEqual(stored, meter.v.canonical(event))

    def test_output_at_limit_requires_a_complete_finish(self):
        body = packet(max_tokens=4096)
        self.post.return_value = reply(out=4096)
        with self.session() as complete:
            self.assertEqual(complete.exchange(1, body), self.post.return_value[1])
        self.post.return_value = reply(out=4096, choices=[dict(
            message=dict(role='assistant', content='READY'), finish_reason='length')])
        with self.session('A1-mu') as incomplete:
            with self.assertRaisesRegex(model.Truncated, 'at release'):
                incomplete.exchange(1, body)
            self.assertRaises(meter.Stopped, incomplete.exchange, 2, body)
        self.assert_receipt(complete, 'stop')
        self.assert_receipt(incomplete, 'length')
        self.assertEqual(incomplete.usage, complete.usage)
        self.assertEqual(model.status(self.directory)['charged'], 2*complete.cost_units)
        self.assertIsNone(model.status(self.directory)['pending'])

    def test_length_cannot_hide_a_different_release_failure(self):
        body = packet(max_tokens=4096)
        choice = dict(message=dict(role='assistant', content='partial'), finish_reason='length')
        for name, change in zip(('A1-mu', 'A2-mu', 'A3-mu'), (
                dict(model_version='different'), dict(error='service'), dict(out=4097)), strict=True):
            self.post.return_value = reply(choices=[choice], **change)
            with self.session(name) as session, self.assertRaises(meter.Stopped) as raised:
                session.exchange(1, body)
            self.assertNotIsInstance(raised.exception, model.Truncated)
            self.assert_receipt(session, 'length')

    def test_only_known_finish_reasons_persist_even_on_malformed_choices(self):
        message = dict(role='assistant', content='private text', reasoning_content='private reasoning')
        choice = dict(message=message, finish_reason='tool_calls')
        self.post.return_value = reply(choices=[choice])
        with self.session() as session:
            self.assertEqual(session.exchange(1, packet()), self.post.return_value[1])
        self.assert_receipt(session, 'tool_calls')

        cases = [([dict(choice, finish_reason=reason)], reason) for reason in ('content_filter', 'sensitive')]
        cases.extend((choices, 'unknown') for choices in (
            None, [], [None], [choice, choice], [dict(message=message)],
            [dict(choice, finish_reason='private reason')], [dict(choice, finish_reason=['stop'])]))
        positions = (f'A{n}-{client}' for n in '123' for client in ('mu', 'pi', 'mini'))
        for choices, reason in cases:
            self.post.return_value = reply(choices=choices)
            with self.subTest(choices=choices), self.session(next(positions)) as session:
                with self.assertRaisesRegex(meter.Stopped, 'at release'):
                    session.exchange(1, packet())
                self.assert_receipt(session, reason)
        self.assertNotIn(b'private', (self.directory/'daily.sqlite3').read_bytes())
        self.assertEqual(model.status(self.directory)['charged'], (1+len(cases))*8840)

    def test_unknown_cost_stops_other_positions(self):
        self.post.return_value = dict(status=None, outcome='timeout'), b''
        with self.session() as s:
            self.assertRaises(meter.Stopped, s.exchange, 1, packet())
        with self.assertRaises(ValueError), self.session('B1-old'):
            self.fail('unsettled dispatch')
        self.assertEqual(model.status(self.directory)['reserved'], 262144000)
        self.post.assert_called_once()


if __name__ == '__main__':
    unittest.main()
