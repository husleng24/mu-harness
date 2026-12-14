"""No network or model credential required."""
import csv
import io
import json
import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import report
import runner


class TestMeter(unittest.TestCase):
    def test_only_named_dispatch_candidate_can_call_after_twenty(self):
        tools = [dict(type='function', function=dict(name=n))
                 for n in ('read_file', 'write_file', 'edit_file', 'run_process')]
        for client, cap in [('mu', 20), ('mu-head-1024', 20), ('mu-20', 20), ('mu-40', 40)]:
            meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()), client)
            for _ in range(cap):
                self.assertIsNotNone(meter.request(dict(self.body, tools=tools)))
            self.assertIsNone(meter.request(dict(self.body, tools=tools)))
            self.assertEqual((meter.stop, len(meter.events)), ('budget', cap))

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

    def test_ambiguous_reply_never_reaches_a_worker(self):
        for fields in ('"name":"read_file","name":"write_file"', r'"name":"read_file","na\u006de":"write_file"'):
            raw = ('{"usage":{"completion_tokens":7},"choices":[{"message":{"tool_calls":['
                   '{"function":{' + fields + ',"arguments":"private-payload"}}]}}]}')
            meter = runner.Meter(lambda _: (200, raw.encode()))
            self.assertIsNone(meter.request(self.body))
            self.assertIsNone(meter.request(self.body))
            self.assertEqual((meter.stop, len(meter.events)), ('invalid_response', 1))
            self.assertEqual(meter.events[0]['output'], 7)
            self.assertNotIn('private-payload', json.dumps(meter.events))
        raw = b'{"usage":{"completion_tokens":1,"completion_tokens":5},"choices":[{"message":{}}]}'
        meter = runner.Meter(lambda _: (200, raw))
        self.assertIsNone(meter.request(self.body))
        self.assertNotIn('output', meter.events[0])

    def test_duplicate_choices_keep_independent_usage(self):
        raw = b'{"usage":{"completion_tokens":7},"choices":[],"choices":[]}'
        meter = runner.Meter(lambda _: (200, raw))
        self.assertIsNone(meter.request(self.body))
        self.assertEqual(meter.stop, 'invalid_response')
        self.assertEqual(meter.events[0]['output'], 7)

    def test_missing_usage_is_not_free(self):
        del self.reply['usage']
        meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()))
        self.assertIsNotNone(meter.request(self.body))
        self.assertNotIn('input', meter.events[0])
        self.assertNotIn('output', meter.events[0])

    def test_timeout_and_transport_do_not_retry_or_record_exceptions(self):
        for exception, reason in [(TimeoutError, 'timeout'), (OSError, 'transport')]:
            def fail(_):
                raise exception('private-payload')
            meter = runner.Meter(fail)
            self.assertIsNone(meter.request(self.body))
            self.assertIsNone(meter.request(self.body))
            self.assertEqual((meter.stop, len(meter.events)), (reason, 1))
            self.assertNotIn('private-payload', json.dumps(meter.events))

    def test_infrastructure_failure_stops_the_remaining_trials(self):
        task = next(iter(runner.TASKS))
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', BENCH_MODEL_API_KEY='fixture')
        for stop in ('timeout', 'transport', 'response_capacity', 'http_429', 'client_exit'):
            row = dict(reward=0, stop=stop, error=None, events=[{}], seconds=1)
            with patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', ['runner', 'position', task]), \
                    patch('builtins.open', return_value=io.StringIO()), patch('runner.run_trial', return_value=row) as run, \
                    patch('sys.stdout', new=io.StringIO()), self.assertRaises(SystemExit):
                runner.main()
            self.assertEqual(run.call_count, 1)

    def test_schedule_partitions_without_selection(self):
        trials = [(task, sample, agent) for stage in ('pilot', 'cohort') for task in runner.TASKS
                  for sample, agent in runner.schedule(task, stage)]
        self.assertEqual(len(trials), 90)
        self.assertEqual(len(set(trials)), 90)
        for task in runner.TASKS:
            order = [agent for t, _, agent in trials if t == task]
            self.assertEqual(set(order[::3]), {'pi', 'minimal', 'mu'})


class TestReport(unittest.TestCase):
    def test_detail_requires_evidence_and_never_uses_reward(self):
        for reward in [0, 1]:
            row = dict(client='mu', reward=reward, stop='budget', session_error=3, kernel_finish=-1)
            self.assertEqual(report.stop_cause(row), 'requests')
            self.assertEqual(report.stop_cause(dict(row, session_error='0', kernel_finish='4')), 'steps')
            self.assertEqual(report.stop_cause(dict(row, session_error=None)), 'unknown_budget')
            row.update(stop='model', session_error=0, kernel_finish=3, last_finish='tool_calls')
            self.assertEqual(report.stop_cause(row), 'model_unknown')
            self.assertEqual(report.stop_cause(dict(row, chat_error='duplicate_id')), 'duplicate_id')
            self.assertEqual(report.stop_cause(dict(row, last_finish='length')), 'length')
            self.assertEqual(report.stop_cause(dict(row, chat_error='private-payload')), 'model_unknown')
            self.assertEqual(report.stop_cause(dict(row, stop='host', host_error=2)), 'host_capacity')
            self.assertEqual(report.stop_cause(dict(row, client='pi', stop='budget')), 'budget')

    def test_capacity_requires_a_known_limit(self):
        for code in ('history', 'action_limit', 'wire_capacity', 'output_capacity'):
            self.assertTrue(report.capacity_stop(dict(client='mu', stop='model', chat_error=code)))
        for code in (None, 'length', 'request', 'duplicate_id'):
            self.assertFalse(report.capacity_stop(dict(client='mu', stop='model', chat_error=code)))

    def test_last_batch_size_is_independent_of_first_error(self):
        task = next(iter(runner.TASKS))
        for count, error in [(8, 'duplicate_id'), (9, 'action_limit'), (9, 'duplicate_id')]:
            event = dict(utc=1797091200, status=200, finish='tool_calls', tools=['read_file'] * count,
                         input=100, hit=0, miss=100, output=100)
            row = dict(task=task, sample=1, client='mu', checksum=runner.TASKS[task], error=None,
                       seconds=1, stop='model', reward=0, events=[event], chat_error=error)
            self.assertEqual(report.stop_cause(row), error)
            self.assertEqual(report.trial(row)['last_calls'], count)

    def test_frozen_command_budgets(self):
        with Path(__file__).with_name('command.csv').open() as f:
            reasons = Counter(report.stop_cause(row) for row in csv.DictReader(f)
                              if row['client'] == 'mu' and row['stop'] == 'budget')
        self.assertEqual(reasons, {'requests': 9, 'steps': 2})

    def test_new_worker_measurements_are_atomic(self):
        row = dict(client='mu', stop='complete', finish=0, host_error=0, session_error=0,
                   dispatches=2, proposed=4, validated=1, authorized=1, executed=1,
                   observations=4, tool_errors=4, invalid=3, denied=0, nonzero=1,
                   last_request_id=6, steps=6, truncated=1, signals=0, timeouts=0,
                   launch=0, incomplete=0, not_started=0, cleanup_failed=0, tool_cleanup=0,
                   observation_missing=0, summary_dispatches=0, dispatch_limit=20, chat_error='none')
        report.validate_worker(row)
        for bad in ({'executed': -2}, {'executed': 2}, {'authorized': None}, {'validated': 6},
                    {'proposed': 0}, {'cleanup_failed': 3}, {'truncated': 2}, {'steps': 0},
                    {'dispatch_limit': 123}, {'chat_error': 'unrecognized'}):
            with self.assertRaises(ValueError):
                report.validate_worker({**row, **bad})
        del row['incomplete']
        with self.assertRaises(ValueError):
            report.validate_worker(row)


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
