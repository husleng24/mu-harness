"""The mixed comparison has two modern workers and two historical references."""
import json
import unittest
from unittest.mock import patch

import report
import runner


class Progress(unittest.TestCase):
    def test_fixed_schedule_and_ceiling(self):
        with patch('runner.Path.is_file', return_value=False):
            tasks = runner.plan('progress')
        self.assertEqual(tasks, list(runner.TASKS))
        arms = ('mu-current', 'mu-guided', 'mu-original', 'pi')
        self.assertEqual(runner.STUDIES['progress'], arms)
        self.assertEqual(len({runner.instruction_suffix(c) for c in arms}), 1)
        slots = []
        for index, task in enumerate(tasks):
            expected = [(task, s, arms[(index + s - 1 + j) % 4]) for s in range(1, 4) for j in range(4)]
            actual = [(task, s, c) for s, c, _ in runner.pending(task, 'progress')]
            self.assertEqual(actual, expected)
            slots.extend(actual)
        self.assertEqual(len(slots), len(set(slots)))
        self.assertEqual(len(slots), 120)
        self.assertEqual(sum(runner.request_limit(c) for _, _, c in slots), 2400)
        for arm, binary in zip(arms, ['mu-worker', 'mu-guided', 'mu-original']):
            self.assertEqual(runner.worker_command(arm), (binary, []))
            self.assertEqual(runner.worker_tools(arm), runner.worker_tools('mu'))
        for arm in arms:
            self.assertEqual(runner.output_limit(arm), 16384)
            self.assertIn(arm, runner.MEASURED_CLIENTS)

    @staticmethod
    def example(task, sample, client):
        event = dict(utc=1797091200, status=200, input=10, hit=0, miss=10, output=5, model='deepseek-flash',
                     finish='stop', tools=[], call_groups=[], repeated=0, observations=0, elapsed_ms=2,
                     max_tokens=16384, request_bytes=500)
        row = dict(task=task, study='progress', sample=sample, client=client, checksum=runner.TASKS[task],
                   stop='complete', error=None, events=[event], reward=1, dispatches=1, observations=0,
                   agent_ms=100, seconds=1)
        if client.startswith('mu'):
            row.update(host_error=0, session_error=0, finish=0, tool_errors=0, denied=0)
        if client in ('mu-guided', 'mu-current'):
            row.update(dict.fromkeys((*runner.DIAGNOSTICS, *runner.TOOL_COUNTS), 0))
            row.update(dispatch_limit=20, steps=1, last_request_id=1, chat_error='none', outcomes=[])
        return row

    def test_no_fabricated_diagnostics_or_mixed_versions(self):
        rows = [self.example(t, s, c) for t in runner.TASKS for s, c in runner.schedule(t, 'progress')]

        class Trace:
            def read_text(self):
                return '\n'.join(map(json.dumps, rows))

        result = report.load([Trace()], 'progress')
        self.assertEqual(len(result), 120)
        for record in result:
            self.assertEqual(record.get('steps'), None if record['client'] in ('mu-original', 'pi') else 1)
        for index, change in [(0, {'steps': 0}), (1, {'outcomes': ['ok']}), (2, {'steps': 1}),
                              (2, {'finish': 3}), (3, {'dispatches': 0}), (3, {'stop': 'budget'})]:
            original = rows[index]
            rows[index] = dict(original, **change)
            with self.assertRaises(ValueError):
                report.load([Trace()], 'progress')
            rows[index] = original
        for row in rows[:4]:
            row['events'][0]['max_tokens'] = 32768
            self.assertFalse(runner.finished(row))
            row['events'][0]['max_tokens'] = 16384
        rows.pop()
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            report.load([Trace()], 'progress')

    def test_write_diagnostics_only_describe_the_proposal(self):
        args = dict(path='private-name', content='private-body')
        for raw, label in [(json.dumps(args), 'missing_overwrite'), (json.dumps(dict(args, overwrite='yes')), 'overwrite_type'),
                           (json.dumps(dict(args, overwrite=False)), 'other'),
                           (json.dumps(dict(args, path='/secret', overwrite=True)), 'absolute_path'),
                           ('{"path":', 'unparsed'), ('{}', 'fields')]:
            self.assertEqual(runner.write_shape(raw), label)
