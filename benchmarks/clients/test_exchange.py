"""Synthetic requests and an isolated temporary journal. No guest, account or transport."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients.exchange import ClientExchange
from goal import cli_request, journal, meter, streaming
from goal.journal import v
from goal.test_cli_request import codex, pi, wire
from goal.test_goal import experiment
from goal.test_mu_chat import request, response
from goal.test_streaming import chat, result


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = experiment()
        raw = meter.APPROVAL.read_bytes()
        self.terms = v.parse(raw)
        self.plan['policy'].update({k: self.terms[k] for k in (
            'model', 'effort', 'rates', 'reserve_rates', 'trial_units', 'total_units', 'max_requests')})
        self.plan['policy'].update(service='DeepSeek', authorization_sha256=v.sha(raw),
                                   window=dict(start_ms=1000, end_ms=5000))
        self.plan['plan_sha256'] = v.plan_digest(self.plan)
        self.book = journal.create(self.folder, self.plan)
        clock = patch('time.time_ns', return_value=1000*1_000_000)
        clock.start()
        self.addCleanup(clock.stop)
        self.proofs, self.sent = [], []
        self.allowed = True
        self.reply = wire(chat())

    def preflight(self, position, protocol, rid, outbound):
        stamp = v.sha(outbound)
        self.proofs.append(stamp)
        return dict(position=position, protocol=protocol, id=rid, body_sha256=stamp,
                    plan_sha256=self.book.plan, service='DeepSeek', model=self.terms['model'],
                    effort='high', deadline_ms=4999, input_bound=128, authorized=self.allowed,
                    isolated=True, grader_ready=True, price_current=True)

    def send(self, protocol, body, deadline):
        self.sent.append(body)
        self.assertEqual(self.proofs[-1], v.sha(body))
        self.assertEqual(self.book.status()['reserved'], self.terms['hold_units'])
        return 200, self.reply

    def bind(self, name, protocol='chat', limit=4096, position='R34/A/linux/feedback'):
        gate = meter.Meter(self.book, position, protocol, self.preflight, self.send)
        return ClientExchange(name, gate, max_tokens=limit)

    def test_native_multi_turn_with_observations_and_durable_receipts(self):
        binding = self.bind('mu', limit=8192, position='R34/D1/A')
        packet = dict(request(), max_tokens=8192)
        for i in range(5):
            key = 'native-'+str(i)
            data = response('finished' if i == 4 else None)
            if i < 4:
                data['choices'][0]['message']['tool_calls'][0]['id'] = 'call_'+str(i)
            self.reply = wire(data)
            body = wire(packet)
            reply, receipt = binding.exchange(key, body)
            self.assertIs(self.sent[-1], body)
            self.assertIs(reply, self.reply)
            self.assertEqual(receipt, dict(id=key, protocol='chat', client_sha256=v.sha(body),
                                           request_sha256=v.sha(body), reply_sha256=v.sha(reply),
                                           wire_sha256=v.sha(reply)))
            if i < 4:
                message = v.parse(reply)['choices'][0]['message']
                packet['messages'].extend([message, dict(role='tool', tool_call_id=message['tool_calls'][0]['id'],
                                                        content='observation '+str(i))])
        reopened = journal.Journal(self.folder, self.plan)
        self.assertEqual([e['id'] for e in reopened.events('R34/D1/A')], ['native-'+str(i) for i in range(5)])
        self.assertIsNone(reopened.status()['pending'])

    def test_cli_releases_only_rendered_stream_and_digests(self):
        for name, protocol, raw, data in [('pi', 'chat', wire(dict(pi(), max_completion_tokens=8192)), chat()),
                                          ('codex', 'responses', wire(codex()), result())]:
            binding = self.bind(name, protocol, limit=8192)
            self.reply = wire(data)
            stream, receipt = binding.exchange(name, raw)
            expected = cli_request.upstream(name, raw, max_tokens=8192)
            self.assertEqual(self.sent[-1], expected)
            self.assertEqual(stream, streaming.frames(protocol, self.reply))
            self.assertEqual(receipt, dict(id=name, protocol=protocol, client_sha256=v.sha(raw),
                                           request_sha256=v.sha(expected), reply_sha256=v.sha(self.reply),
                                           wire_sha256=v.sha(stream)))

    def test_cli_callbacks_are_bound_to_settled_streams_and_the_exact_request(self):
        from goal import cli_scope
        from goal.test_cli_scope import proposal
        from goal.test_streaming import calls

        for name, protocol, prompt, action, args in [
                ('pi', 'chat', pi(), 'bash', dict(command='git status --short')),
                ('codex', 'responses', codex(), 'exec_command', dict(cmd='git status --short'))]:
            binding = self.bind(name, protocol)
            call = proposal(name, action, args)
            reply = calls() if name == 'pi' else result()
            if name == 'pi':
                message = reply['choices'][0]['message']
                message['tool_calls'] = [call]
            else:
                reply['output'] = [call]
            self.reply = wire(reply)
            raw = wire(prompt)
            stream, receipt = binding.exchange(name+'-first', raw)
            self.assertIsNone(self.book.status()['pending'])
            batch = cli_scope.Batch(name, name+'-first', raw, stream, receipt)
            self.assertFalse(batch.consumed)
            matched = batch.match('one', action, wire(args))
            self.assertEqual(matched['scope'], 'execute')
            self.assertTrue(batch.consumed)
            self.assertNotIn('git status', v.canonical(matched))
            # Only synthetic feedback. Matching a proposal cannot run it.
            if name == 'pi':
                prompt['messages'].extend([dict(role='assistant', content=None, tool_calls=[call]),
                                           dict(role='tool', tool_call_id='one', content='fixture-result')])
                self.reply = wire(chat())
            else:
                prompt['input'].extend([call, dict(type='function_call_output', call_id='one',
                                                   output='fixture-result')])
                self.reply = wire(result())
            followup = wire(prompt)
            batch.check_feedback(followup, {'one': v.object_digest('fixture-result')})
            self.assertIn(b'fixture-result', cli_request.upstream(name, followup, max_tokens=4096))
            final = cli_scope.Batch(name, name+'-last', followup, *binding.exchange(name+'-last', followup))
            self.assertTrue(final.consumed)
            self.assertIn(b'fixture-result', self.sent[-1])
        self.assertEqual(len(self.sent), 4)
        self.assertIsNone(self.book.status()['pending'])

    def test_wrong_binding_never_reaches_preflight(self):
        for name, protocol, limit in [('mu', 'responses', 4096), ('pi', 'responses', 4096),
                                      ('codex', 'chat', 4096), ('other', 'chat', 4096),
                                      ('codex', 'responses', True), ('pi', 'chat', self.terms['max_output']+1)]:
            with self.subTest(name=name, protocol=protocol), self.assertRaises(ValueError):
                self.bind(name, protocol, limit)
        self.assertFalse(self.proofs)

    def test_malformed_or_oversized_input_closes_binding_before_preflight(self):
        for name, bad, valid in [('mu', b'{', wire(request())), ('pi', wire(pi()) + b' '*1048576, wire(pi()))]:
            binding = self.bind(name)
            for body in (bad, valid):
                with self.assertRaises(meter.Stopped):
                    binding.exchange(name, body)
        self.assertFalse(self.proofs)
        self.assertFalse(self.sent)

    def test_preflight_denial_and_duplicate_ids_do_not_dispatch(self):
        self.allowed = False
        denied = self.bind('pi')
        with self.assertRaises(meter.Stopped):
            denied.exchange('a', wire(pi()))
        self.allowed = True
        with self.assertRaises(meter.Stopped):
            denied.exchange('b', wire(pi()))
        self.assertFalse(self.sent)
        binding = self.bind('pi')
        binding.exchange('c', wire(pi()))
        for rid in ('c', 'd'):
            with self.assertRaises(meter.Stopped):
                binding.exchange(rid, wire(pi()))
        self.assertEqual(len(self.sent), 1)

    def test_unknown_usage_retains_hold_and_stops(self):
        binding = self.bind('pi')
        self.reply = b'{}'
        for rid in ('unknown', 'retry'):
            with self.assertRaises(meter.Stopped):
                binding.exchange(rid, wire(pi()))
        self.assertEqual(len(self.sent), 1)
        state = journal.Journal(self.folder, self.plan).status()
        self.assertEqual((state['pending'], state['reserved']), ('unknown', self.terms['hold_units']))

    def test_post_settlement_stream_failure_cannot_be_retried(self):
        binding = self.bind('codex', 'responses')
        self.reply = wire(dict(result(), object='unrenderable'))
        with self.assertRaisesRegex(meter.Stopped, 'invalid client stream'):
            binding.exchange('settled', wire(codex()))
        self.reply = wire(result())
        with self.assertRaises(meter.Stopped):
            binding.exchange('retry', wire(codex()))
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.book.status()['pending'])
        self.assertGreater(self.book.status()['charged'], 0)


if __name__ == '__main__':
    unittest.main()
