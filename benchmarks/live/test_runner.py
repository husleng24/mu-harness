"""No network or model credential required."""
import json
import unittest

import report
import runner


class TestMeter(unittest.TestCase):
    def setUp(self):
        self.body = dict(model='untrusted', max_tokens=999999, stream=True, url='untrusted',
                         messages=[{'role': 'user', 'content': 'private-payload'}],
                         tools=[dict(type='function', function=dict(name='bash'))])
        self.reply = dict(model='deepseek-flash', choices=[dict(finish_reason='stop',
                          message={'role': 'assistant', 'content': 'private-payload'})],
                          usage=dict(prompt_tokens=220, completion_tokens=90, prompt_cache_hit_tokens=128,
                                     prompt_cache_miss_tokens=92, total_tokens=310))

    def test_fixed_endpoint_payload_and_bounded_results(self):
        def send(payload):
            parsed = json.loads(payload)
            self.assertEqual(set(parsed), {'model', 'messages', 'tools', 'stream', 'reasoning_effort',
                                           'max_tokens', 'tool_choice'})
            self.assertEqual((parsed['model'], parsed['reasoning_effort'], parsed['stream'], parsed['max_tokens']),
                             ('deepseek-flash', 'max', False, 16384))
            return 200, json.dumps(self.reply).encode()
        meter = runner.Meter(send)
        for _ in range(20):
            self.assertEqual(json.loads(meter.request(self.body)), self.reply)
        self.assertIsNone(meter.request(self.body))
        self.assertEqual(meter.stop, 'budget')
        self.assertEqual(len(meter.events), 20)
        self.assertEqual(meter.events[0]['hit'], 128)
        self.assertNotIn('private-payload', json.dumps(meter.events))

    def test_fail_closed(self):
        for status in [401, 402, 403, 429, 503]:
            meter = runner.Meter(lambda _: (status, b'private-payload'))
            self.assertIsNone(meter.request(self.body))
            self.assertIsNone(meter.request(self.body))
            self.assertEqual(meter.stop, f'http_{status}')
            self.assertEqual(len(meter.events), 1)
            self.assertNotIn('private-payload', json.dumps(meter.events))
            self.assertNotIn('output', meter.events[0])
        meter = runner.Meter(lambda _: self.fail('malformed tools reached the provider'))
        self.assertIsNone(meter.request({**self.body, 'tools': [{'type': 'web_search'}]}))
        self.assertEqual(len(meter.events), 0)

    def test_missing_usage_is_not_free(self):
        del self.reply['usage']
        meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()))
        self.assertIsNotNone(meter.request(self.body))
        self.assertNotIn('input', meter.events[0])
        self.assertNotIn('output', meter.events[0])

    def test_schedule_partitions_without_selection(self):
        trials = [(task, sample, agent) for stage in ('pilot', 'cohort') for task in runner.TASKS
                  for sample, agent in runner.schedule(task, stage)]
        self.assertEqual(len(trials), 90)
        self.assertEqual(len(set(trials)), 90)
        for task in runner.TASKS:
            order = [agent for t, _, agent in trials if t == task]
            self.assertEqual(set(order[::3]), {'pi', 'minimal', 'mu'})


class TestReport(unittest.TestCase):
    def test_pricing_and_missing_usage(self):
        event = dict(utc=1797091200, input=1000, hit=500, miss=500, output=2000)
        self.assertAlmostEqual(report.amount(event), 0.00851)
        self.assertIsNone(report.total([report.amount(event), report.amount({**event, 'output': None})]))
        with self.assertRaises(ValueError):
            report.amount({**event, 'hit': 200})

    def test_independent_grade_and_failed_attempts(self):
        task = next(iter(runner.TASKS))
        event = dict(utc=1797091200, status=200, input=100, hit=0, miss=100, output=100)
        row = dict(task=task, sample=1, client='mu', checksum=runner.TASKS[task], error=None,
                   seconds=10, stop='budget', reward=1, events=[event] * 20)
        self.assertEqual(report.trial(row)['reward'], 1)
        failure = report.trial({**row, 'stop': 'complete', 'reward': 0})
        self.assertEqual(failure['reward'], 0)
        self.assertAlmostEqual(failure['cny'], .01)
        for bad in ({'checksum': 'other'}, {'error': 'setup'}, {'events': [event] * 21},
                    {'events': [{**event, 'status': 402}]}):
            with self.assertRaises(ValueError):
                report.trial({**row, **bad})


if __name__ == '__main__':
    unittest.main()
