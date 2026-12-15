"""The four-way comparison and the follow-up on write_file proposals."""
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
        if client in runner.WRITE_CLIENTS:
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
                           ('{"path":', 'unparsed'), ('{"path":"a","path":"b"}', 'unparsed'),
                           ('{}', 'fields')]:
            self.assertEqual(runner.write_shape(raw), label)

    def test_only_observed_rejections_count_as_invalid_writes(self):
        row = self.example(next(iter(runner.TASKS)), 1, 'mu-current')
        row.update(outcomes=['invalid', 'ok', 'replaced'], observations=3, invalid=1, tool_errors=1,
                   proposed=3, authorized=2, validated=2, executed=2, dispatches=2, steps=5, last_request_id=5)
        end = row['events'][0]
        first = dict(end, finish='tool_calls', tools=['write_file', 'run_process', 'write_file'],
                     call_groups=[1, 2, 3], write_shapes=['absolute_path', 'other'])
        row['events'] = [first, dict(end, observations=3)]
        record = report.trial(row)
        self.assertEqual(record['invalid_write_absolute_path'], 1)
        self.assertEqual(record['invalid_write_other'], 0)
        self.assertEqual(record['replacements'], 1)
        for shapes in ([], ['other'], ['absolute_path', 'private-text'], ['other', 'other', 'other']):
            with self.assertRaisesRegex(ValueError, 'write diagnostics'):
                report.trial(dict(row, events=[dict(first, write_shapes=shapes), row['events'][1]]))
        # A length stop may include an unaccepted write proposal with no observation.
        row['events'][-1].update(finish='length', tools=['write_file'], call_groups=[4], write_shapes=['unparsed'])
        row.update(stop='model', finish=3, chat_error='length')
        self.assertEqual(report.trial(row)['invalid_write_unparsed'], 0)

    def test_path_study_is_balanced_and_closed_by_its_own_report(self):
        arms = ('mu-current', 'mu-path', 'mu-feedback')
        self.assertEqual(runner.STUDIES['path'], arms)
        with patch('runner.Path.is_file', return_value=False):
            tasks = runner.plan('path')
        slots = [(t, n, c) for t in tasks for n, c, _ in runner.pending(t, 'path')]
        self.assertEqual(len(slots), 90)
        self.assertEqual(set(slots), {(t, n, c) for t in runner.TASKS for n in (1, 2, 3) for c in arms})
        self.assertEqual(sum(runner.request_limit(c) for _, _, c in slots), 1800)
        self.assertEqual([runner.worker_command(c) for c in arms],
                         [('mu-worker', []), ('mu-path', []), ('mu-feedback', [])])
        for task in tasks:
            orders = [[c for t, s, c in slots if t == task and s == n] for n in (1, 2, 3)]
            for position in zip(*orders):
                self.assertCountEqual(position, arms)
        self.assertEqual(len({runner.instruction_suffix(c) for c in arms}), 1)
        for c in arms:
            self.assertEqual(runner.output_limit(c), 16384)
            self.assertEqual(runner.worker_tools(c), runner.worker_tools('mu'))
        with patch('runner.Path.is_file', return_value=True), self.assertRaisesRegex(ValueError, 'already reported'):
            runner.plan('path')

    def test_path_rejections_and_later_writes_are_different_events(self):
        # A second call in the same response cannot see the first call's result.
        bad = (1, 'absolute_path', 'invalid')
        replaced = (1, 'other', 'replaced')
        facts = report.write_metrics([bad, replaced])
        self.assertEqual(facts['first_write_absolute'], 1)
        self.assertEqual(facts['write_after_absolute'], 0)
        self.assertEqual(facts['write_observations'], 2)
        self.assertEqual(facts['write_replacements'], 1)
        self.assertEqual(facts['invalid_write_absolute_path'], 1)
        facts = report.write_metrics([replaced, bad, (2, 'other', 'error'), (3, 'other', 'replaced')])
        self.assertEqual(facts['first_write_absolute'], 0)
        self.assertEqual(facts['write_after_absolute'], 1)
        self.assertEqual(facts['write_next_turn'], 0)
        facts = report.write_metrics([bad, bad, (2, 'other', 'replaced')])
        self.assertEqual(facts['write_next_turn'], 2)
        self.assertEqual(facts['write_after_absolute'], 2)
        self.assertEqual(facts['write_replacements'], 1)
        self.assertFalse(any(report.write_metrics([]).values()))
        with self.assertRaisesRegex(ValueError, 'absolute write passed validation'):
            report.write_metrics([(1, 'absolute_path', 'replaced')])

    def test_path_report_needs_all_three_new_arms(self):
        rows = [dict(self.example(t, n, c), study='path', reward=0)
                for t in runner.TASKS for n, c in runner.schedule(t, 'path')]

        class Trace:
            def read_text(self):
                return '\n'.join(map(json.dumps, reversed(rows)))

        records = report.load([Trace()], 'path')
        self.assertEqual(len(records), 90)
        self.assertTrue(all(r['write_observations'] == r['reward'] == 0 for r in records))
        first = rows[0]
        rows[0] = dict(first, study='progress')
        with self.assertRaisesRegex(ValueError, 'mismatched study'):
            report.load([Trace()], 'path')
        rows[0] = rows[1]
        with self.assertRaisesRegex(ValueError, 'repeated observation'):
            report.load([Trace()], 'path')
        rows[0] = first
        rows[:] = [r for r in rows if r['client'] != 'mu-path']
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            report.load([Trace()], 'path')
