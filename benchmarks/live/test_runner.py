"""No network or model credential required."""
import json
import unittest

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


if __name__ == '__main__':
    unittest.main()
