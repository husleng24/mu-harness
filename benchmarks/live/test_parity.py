"""An independent five-arm replication. No credential, model or Docker required."""
from collections import Counter
import json
import unittest
from unittest.mock import patch

import preflight
import report
import runner
import test_progress


class Parity(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
