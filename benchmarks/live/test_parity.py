"""An independent five-arm replication. No credential, model or Docker required."""
from collections import Counter
import hashlib
import json
import unittest
from unittest.mock import patch

import preflight
import report
import runner
import test_progress


class Parity(unittest.TestCase):
    # Recreate the original launch before any observation existed. A frozen
    # continuation has a different, strictly smaller schedule.
    @patch.dict(runner.FROZEN, clear=True)
    def test_pilot_is_included_exactly_once(self):
        arms = ('mu-read-control', 'mu-path', 'mu-files', 'pi', 'codex')
        self.assertEqual(runner.STUDIES['parity'], arms)
        with patch('runner.Path.is_file', return_value=False):
            tasks = runner.plan('parity')
        self.assertEqual(len(tasks), 10)
        self.assertFalse(set(tasks) & runner.TASKS.keys())
        pilot = [(tasks[0], n, c) for n, c, _ in runner.batch(tasks[0], 'parity', 'pilot')]
        rest = [(t, n, c) for t in tasks for n, c, _ in runner.batch(t, 'parity', 'rest')]
        self.assertEqual(pilot, [(tasks[0], 1, c) for c in arms])
        self.assertEqual(len(rest), 145)
        self.assertEqual(set(pilot + rest), {(t, n, c) for t in tasks for n in (1, 2, 3) for c in arms})
        self.assertEqual(sum(runner.request_limit(c) for _, _, c in pilot + rest), 3000)
        self.assertEqual({runner.output_limit(c) for c in arms}, {16384})
        self.assertEqual(len({runner.instruction_suffix(c) for c in arms}), 1)
        for i in range(5):
            self.assertEqual(Counter(c for _, _, c in (pilot + rest)[i::5]), Counter(dict.fromkeys(arms, 6)))
        for task, phase in [(tasks[1], 'pilot'), (tasks[0], None), (tasks[0], 'other')]:
            with self.assertRaises(ValueError):
                list(runner.batch(task, 'parity', phase))
        with self.assertRaises(ValueError):
            list(runner.schedule(next(iter(runner.TASKS)), 'parity'))

    def test_first_batch_preserves_the_entire_schedule_and_all_attempts(self):
        rows = runner.frozen_inventory('parity')
        self.assertEqual([(r['task'], int(r['sample']), r['client']) for r in rows],
                         [(t, n, c) for t in runner.HOLDOUT for n, c in runner.schedule(t, 'parity')])
        self.assertEqual(Counter(r['state'] for r in rows), {'finished': 100, 'interrupted': 3, 'not_started': 47})
        self.assertEqual(sum(int(r['http_attempts'] or 0) for r in rows), 1421)
        self.assertEqual(sum(int(r['priced_responses'] or 0) for r in rows), 1418)
        for r in rows:
            if r['state'] == 'interrupted':
                self.assertEqual(r['stop'], 'http_402')
                self.assertEqual(int(r['http_attempts']), int(r['priced_responses']) + 1)
            if r['state'] == 'not_started':
                self.assertEqual((r['http_attempts'], r['observed_reward']), ('', ''))

    def test_fixed_continuation_includes_only_the_three_authorized_replacements(self):
        with patch('runner.Path.is_file', return_value=False):
            tasks = runner.plan('parity')
        pending = [(t, n, c, prior) for t in tasks for n, c, prior in runner.batch(t, 'parity', 'rest')]
        rows = runner.frozen_inventory('parity')
        self.assertEqual(pending, [(r['task'], int(r['sample']), r['client'], r['state'])
                                   for r in rows if r['state'] != 'finished'])
        self.assertEqual(Counter(s for _, _, _, s in pending), {'not_started': 47, 'interrupted': 3})
        self.assertEqual([(t, n, c) for t, n, c, s in pending if s == 'interrupted'], [
            ('query-optimize', 2, 'mu-files'), ('write-compressor', 2, 'mu-read-control'),
            ('path-tracing', 1, 'mu-files')])
        self.assertEqual(sum(runner.request_limit(c) for _, _, c, _ in pending), 1000)
        with patch('runner.Path.is_file', return_value=True), self.assertRaisesRegex(ValueError, 'already reported'):
            runner.plan('parity')

    def test_recovery_rejects_charged_or_unexplained_gaps(self):
        task = next(iter(runner.HOLDOUT))
        slots = list(runner.schedule(task, 'parity'))
        prefix = 'task,sample,client,state,http_attempts\n'
        for i, (n, c) in enumerate(slots):
            state = 'finished,4' if i < 5 else 'not_started,'
            prefix += f'{task},{n},{c},{state}\n'
        for tag in ('not_started,', 'not_started,1', 'interrupted,1'):
            data = prefix.replace('not_started,', tag, 1).encode()
            with patch.dict(runner.FROZEN, {'parity': hashlib.sha256(data).hexdigest()}), \
                    patch('runner.Path.read_bytes', return_value=data):
                if tag == 'interrupted,1':
                    # Auditing an interruption does not authorize repeating the slot.
                    self.assertEqual(runner.frozen_inventory('parity')[5]['state'], 'interrupted')
                if tag == 'not_started,':
                    self.assertEqual(list(runner.batch(task, 'parity', 'pilot')), [])
                    self.assertEqual(list(runner.batch(task, 'parity', 'rest')),
                                     [(n, c, 'not_started') for n, c in slots[5:]])
                else:
                    with self.assertRaisesRegex(ValueError, 'untouched'):
                        list(runner.pending(task, 'parity'))

    @patch.dict(runner.FROZEN, clear=True)
    def test_complete_balanced_table(self):
        rows = []
        for task, checksum in runner.HOLDOUT.items():
            for sample, client in runner.schedule(task, 'parity'):
                row = test_progress.Progress.example(next(iter(runner.TASKS)), sample, client)
                row.update(study='parity', task=task, checksum=checksum)
                rows.append(row)

        class Trace:
            def read_text(self):
                return '\n'.join(map(json.dumps, rows))

        records = report.load([Trace()], 'parity')
        self.assertEqual(len(records), 150)
        for r in records:
            self.assertEqual('executed' in r, r['client'].startswith('mu'))
        for change in [dict(task=next(iter(runner.TASKS))), dict(checksum='wrong'), dict(study='reading'),
                       dict(observations=1), dict(dispatches=2), dict(steps=1), dict(stop='budget')]:
            original = rows[4]
            rows[4] = dict(original, **change)
            with self.assertRaises(ValueError):
                report.load([Trace()], 'parity')
            rows[4] = original
        rows.append(rows[0])
        with self.assertRaisesRegex(ValueError, 'repeated'):
            report.load([Trace()], 'parity')
        del rows[-2:]
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            report.load([Trace()], 'parity')

    def setUp(self):
        self.packet = dict(model='deepseek-flash', reasoning=dict(effort='max'), tool_choice='auto',
                           input=[dict(type='message', role='user', content='private-prompt')], stream=True,
                           tools=[dict(type=t, name=n) for t, n in sorted(runner.CODEX_TOOLS)])
        self.reply = json.loads(preflight.synthetic_responses(self.packet)[1])

    def test_native_feedback_and_redaction(self):
        sent = []

        def send(body):
            sent.append(json.loads(body))
            return preflight.synthetic(body)

        meter = runner.Meter(send, 'codex')
        packet = dict(self.packet, max_output_tokens=9999999, previous_response_id='private-id',
                      tools=self.packet['tools'] + [dict(type='namespace', name='message_user')])
        reply = json.loads(meter.request(packet))
        self.assertEqual(reply, self.reply)
        self.assertEqual(sent[0]['tools'], self.packet['tools'])
        self.assertEqual(sent[0]['max_output_tokens'], 16384)
        self.assertFalse(sent[0]['stream'])
        self.assertNotIn('previous_response_id', sent[0])
        packet['input'] += reply['output'] + [dict(type='function_call_output', call_id='call_0',
                                                   output='Process exited with code 0\n/app/private-text')]
        self.assertIsNotNone(meter.request(packet))
        self.assertEqual(sent[1]['input'], packet['input'])
        first, last = meter.events
        self.assertEqual(first['tools'], ['exec_command'])
        self.assertEqual((last['observations'], last['reasoning_replays'], last['finish']), (1, 1, 'stop'))
        for text in ('private-', 'pwd', 'call_0', 'working directory'):
            self.assertNotIn(text, json.dumps(meter.events))

    def test_reject_unapproved_request_before_spending(self):
        tools = self.packet['tools']
        for bad in (dict(model='other'), dict(reasoning=dict(effort='low')), dict(input=[]),
                    dict(input=[dict(type='message', content=[dict(type='input_image', image_url='private-url')])]),
                    dict(tools=tools[:-1]), dict(tools=tools + [tools[0]]),
                    dict(tools=tools + [dict(type='web_search')]), dict(tool_choice='none')):
            meter = runner.Meter(lambda _: self.fail('unexpected HTTP'), 'codex')
            self.assertIsNone(meter.request(dict(self.packet, **bad)))
            self.assertEqual((meter.stop, meter.events), ('bad_request', []))

    def test_invalid_arguments_are_measured_without_repair(self):
        client = 'mu-read-control'
        request = dict(messages=[dict(role='user', content='fixture')],
                       tools=[dict(type='function', function=dict(name=t)) for t in runner.worker_tools(client)])
        for raw, issue in [(r'{"a":"\q"}', 'escape'), ('{"a":"\n"}', 'control'), ('{"x":"a', 'unterminated'),
                           ('{}{}', 'extra'), ('{"a":1 "b":2}', 'delimiter'), ('{', 'syntax'),
                           ('[]', 'not_object'), (None, 'not_string'), ('{"x":1,"x":2}', 'unparsed')]:
            reply = json.loads(preflight.synthetic(json.dumps(request))[1])
            calls = reply['choices'][0]['message']['tool_calls']
            calls.append(dict(id='private-call', type='function', function=dict(name='run_process', arguments=raw)))
            meter = runner.Meter(lambda _: (200, json.dumps(reply).encode()), client)
            self.assertEqual(json.loads(meter.request(request)), reply)
            self.assertEqual(meter.events[0]['argument_issue'], issue)
            self.assertEqual(meter.events[0]['argument_index'], 1)
            self.assertNotIn('private-call', json.dumps(meter.events))

    def test_custom_calls_and_hard_cap(self):
        item = dict(type='custom_tool_call', name='apply_patch', call_id='call_0', input='private-patch')
        self.reply['output'] = [item]
        self.reply['usage']['input_tokens_details']['cached_tokens'] = 6
        meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()), 'codex')
        for _ in range(20):
            self.assertEqual(json.loads(meter.request(self.packet))['output'], [item])
        self.assertIsNone(meter.request(self.packet))
        self.assertEqual((meter.stop, len(meter.events)), ('budget', 20))
        last = meter.events[-1]
        self.assertEqual((last['hit'], last['miss'], last['repeated'], last['tools']), (6, 4, 1, ['apply_patch']))
        self.assertNotIn('private-', json.dumps(meter.events))

    def test_incomplete_and_inconsistent_usage(self):
        reply = dict(self.reply, status='incomplete', output=self.reply['output'][:1])
        meter = runner.Meter(lambda _: (200, json.dumps(reply).encode()), 'codex')
        self.assertIsNotNone(meter.request(self.packet))
        self.assertEqual(meter.events[0]['finish'], 'length')
        for bad in [dict(total_tokens=13), dict(input_tokens_details={}), dict(input_tokens_details={'cached_tokens': 11}),
                    dict(output_tokens=True), dict(output_tokens=16385, total_tokens=16395)]:
            reply = dict(self.reply, usage=dict(self.reply['usage'], **bad))
            meter = runner.Meter(lambda _: (200, json.dumps(reply).encode()), 'codex')
            self.assertIsNone(meter.request(self.packet))
            self.assertIsNone(meter.request(self.packet))
            self.assertEqual((meter.stop, len(meter.events)), ('invalid_metering', 1))

    def test_pi_limit_preserves_exit_and_independent_reward(self):
        task = next(iter(runner.HOLDOUT))
        row = test_progress.Progress.example(next(iter(runner.TASKS)), 1, 'pi')
        row.update(study='parity', task=task, checksum=runner.HOLDOUT[task], stop='client_exit')
        event = row['events'][0]
        event.update(finish='length', output=16384, total=16394)
        for reward in (0, 1):
            result = dict(row, reward=reward)
            self.assertTrue(runner.finished(result))
            self.assertEqual(report.stop_cause(result), 'length')
            self.assertEqual(report.trial(result)['reward'], reward)
            self.assertEqual(report.trial(result)['stop'], 'client_exit')
        for changes in [dict(finish='stop'), dict(tools=['bash']), dict(output=16383, total=16393),
                        dict(total=1), dict(status=500), dict(observations=1)]:
            with self.assertRaises(ValueError):
                report.trial(dict(row, events=[dict(event, **changes)]))
        for changes in [dict(error='VerifierOrHarborFailure'), dict(dispatches=2), dict(client='codex'),
                        dict(stop='bridge'), dict(reward=None), dict(cleanup_failed=1)]:
            with self.assertRaises(ValueError):
                report.trial(dict(row, **changes))


if __name__ == '__main__':
    unittest.main()
