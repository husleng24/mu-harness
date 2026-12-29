"""Offline controls for field hints and redacted read diagnostics."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import report
import runner
import test_progress
import tool_hints


class Reading(unittest.TestCase):
    def test_only_intended_field_descriptions_change(self):
        production = (Path(__file__).resolve().parents[2] / 'adapters/actions/local_tools.c').read_text()
        source = tool_hints.render(production, 'mu-worker')
        self.assertEqual(tool_hints.render(source, 'mu-check'), production)
        with self.assertRaisesRegex(ValueError, 'unexpected verification hint'):
            tool_hints.render(source, 'mu-worker')
        with self.assertRaisesRegex(ValueError, 'unexpected verification hint'):
            tool_hints.render(tool_hints.render(source, 'mu-shell'), 'mu-worker')
        for client, expected in (
                ('mu-read-path', {'read_file': {'path'}}),
                ('mu-read-range', {'read_file': {'offset', 'length'}}),
                ('mu-files', {'read_file': {'offset', 'length', 'path'}, 'write_file': {'path'},
                              'apply_edits': {'path', 'edits'}}),
                ('mu-shell', {'bash': {'command'}}),
                ('mu-check', {'bash': {'command'}}),
                ('mu-extra', {'bash': {'command', 'cwd'}, 'search_text': {'directory', 'query'},
                              'find_paths': {'directory', 'pattern'}})):
            self.assertEqual({k: set(v) for k, v in tool_hints.HINTS[client].items()}, expected)
            candidate = tool_hints.render(source, client)
            self.assertEqual(candidate.count('description'), source.count('description') + sum(map(len, expected.values())))
            with self.assertRaisesRegex(ValueError, 'already described'):
                tool_hints.render(candidate, client)
        self.assertNotIn('mu-extra', runner.MEASURED_CLIENTS)
        self.assertNotIn('mu-shell', runner.MEASURED_CLIENTS)
        self.assertEqual([s for s, arms in runner.STUDIES.items() if 'mu-check' in arms], ['compressor'])

    def test_same_turn_is_not_recovery(self):
        same = [(1, 'absolute_path', 'invalid'), (1, 'other', 'ok')]
        self.assertEqual(report.read_metrics(same)['read_later_ok'], 0)
        later = same + [(2, 'other', 'ok')]
        self.assertEqual(report.read_metrics(later)['read_next_ok'], 1)
        self.assertEqual(report.read_metrics(later)['read_later_ok'], 1)

    def test_four_arms_same_limits_and_tools(self):
        arms = ('mu-read-control', 'mu-read-path', 'mu-read-range', 'mu-files')
        self.assertEqual(runner.STUDIES['reading'], arms)
        with patch('runner.Path.is_file', return_value=False):
            slots = [(t, n, c) for t in runner.plan('reading') for n, c, _ in runner.pending(t, 'reading')]
        self.assertEqual(len(slots), 120)
        self.assertEqual(set(slots), {(t, n, c) for t in runner.TASKS for n in (1, 2, 3) for c in arms})
        self.assertEqual(sum(runner.request_limit(c) for _, _, c in slots), 2400)
        self.assertEqual([runner.worker_command(c) for c in arms],
                         [('mu-worker', []), *((arm, []) for arm in arms[1:])])
        for arm in arms:
            self.assertEqual(runner.worker_tools(arm), runner.worker_tools('mu'))
            self.assertEqual(runner.output_limit(arm), 16384)
            self.assertEqual(runner.instruction_suffix(arm), runner.instruction_suffix('mu-current'))
        with patch('runner.Path.is_file', return_value=True), self.assertRaisesRegex(ValueError, 'already reported'):
            runner.plan('reading')

    def test_read_shapes_and_boundaries(self):
        base = dict(path='private-dir/a', offset=0, length=4096)
        for change, expected in [
                ({}, 'other'), (dict(path='a/' + 'x'*1021, offset=2**63-1, length=1), 'other'),
                (dict(path='é'*512), 'path_size'), (dict(path=42), 'path_type'),
                (dict(path='/a', length=0), 'absolute_path'), (dict(extra=True), 'fields'),
                (dict(offset=False), 'offset_type'), (dict(offset='0'), 'offset_type'),
                (dict(offset=-1), 'offset_range'), (dict(offset=2**63), 'offset_range'),
                (dict(length=0), 'length_range'), (dict(length=4097), 'other'),
                (dict(length=24576), 'other'), (dict(length=24577), 'length_range'),
                (dict(length=1.0), 'length_type'), (dict(length=True), 'length_type'),
                (dict(path='a\0b'), 'unparsed'), (dict(path='\ud800'), 'unparsed')]:
            self.assertEqual(runner.read_shape(json.dumps(dict(base, **change))), expected, change)
        for path in ('', 'src/', 'a//b', './a', '..', 'a/../b', 'a/./b'):
            self.assertEqual(runner.read_shape(json.dumps(dict(base, path=path))), 'path_component')
        for raw in (None, '{', '{"path":"a","path":"b"}'):
            self.assertEqual(runner.read_shape(raw), 'unparsed')
        self.assertEqual(runner.read_shape('{"path":"file","offset":0}'), 'fields')
        self.assertEqual(runner.read_shape(json.dumps(base).ljust(8192)), 'other')
        self.assertEqual(runner.read_shape(json.dumps(base).ljust(8193)), 'argument_size')

    def test_read_meter_keeps_only_labels(self):
        args = dict(path='/private-name', offset=0, length=1)
        calls = [dict(function=dict(name='read_file', arguments=json.dumps(a))) for a in
                 (args, dict(args, path='private-name', length=0))]
        reply = dict(model='deepseek-flash', choices=[dict(message=dict(tool_calls=calls), finish_reason='tool_calls')],
                     usage=dict(prompt_tokens=1, completion_tokens=1, prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=1))
        for client in runner.STUDIES['reading']:
            meter = runner.Meter(lambda _: (200, json.dumps(reply).encode()), client)
            tools = [dict(type='function', function=dict(name=t)) for t in runner.worker_tools(client)]
            result = meter.request(dict(messages=[dict(role='user', content='fixture')], tools=tools))
            self.assertEqual(json.loads(result), reply)
            self.assertEqual(meter.events[0]['read_shapes'], ['absolute_path', 'length_range'])
            self.assertNotIn('private-', json.dumps(meter.events))

    def test_only_committed_results_and_later_turns_count(self):
        row = test_progress.Progress.example(next(iter(runner.TASKS)), 1, 'mu-read-control')
        row.update(study='reading', outcomes=['invalid', 'replaced', 'invalid', 'ok', 'read_offset', 'ok'],
                   observations=6, invalid=2, tool_errors=3, proposed=6, authorized=4, validated=4, executed=4,
                   dispatches=4, steps=10, last_request_id=10)
        end = row['events'][0]
        first = dict(end, finish='tool_calls', tools=['read_file', 'write_file', 'read_file', 'read_file'],
                     call_groups=[1, 2, 3, 4], read_shapes=['absolute_path', 'length_range', 'other'],
                     write_shapes=['other'])
        second = dict(end, finish='tool_calls', tools=['read_file'], observations=4,
                      call_groups=[5], read_shapes=['other'])
        row['events'] = [first, second, dict(second, observations=5, call_groups=[6]), dict(end, observations=6)]
        record = report.trial(row)
        self.assertEqual(record['read_observations'], 5)
        self.assertEqual(record['write_observations'], 1)
        self.assertEqual(record['first_read_invalid'], 1)
        self.assertEqual(record['invalid_read_absolute_path'], 1)
        self.assertEqual(record['invalid_read_length_range'], 1)
        self.assertEqual(record['read_invalid_turns'], 1)
        self.assertEqual(record['read_later_ok'], 1)
        self.assertEqual(record['read_next_ok'], 0)
        self.assertEqual(record['read_failures'], 1)
        self.assertEqual(record['read_offset'], 1)
        for shapes in ([], ['other']*4, ['other', 'other', 'private-text'], ['other', 'other', 'absolute_path']):
            with self.assertRaisesRegex(ValueError, 'read'):
                report.trial(dict(row, events=[dict(first, read_shapes=shapes), *row['events'][1:]]))
        row['events'][-1].update(finish='tool_calls', tools=['read_file'], read_shapes=['unparsed'], call_groups=[7])
        row.update(stop='model', finish=3, chat_error='arguments')
        self.assertEqual(report.trial(row)['invalid_read_unparsed'], 0)

    def test_reports_require_all_current_slots(self):
        rows = [dict(test_progress.Progress.example(t, n, c), study='reading')
                for t in runner.TASKS for n, c in runner.schedule(t, 'reading')]

        class Trace:
            def read_text(self):
                return '\n'.join(map(json.dumps, rows))

        self.assertEqual(len(report.load([Trace()], 'reading')), 120)
        rows[0]['study'] = 'path'
        with self.assertRaises(ValueError):
            report.load([Trace()], 'reading')
        rows[0]['study'] = 'reading'
        rows.append(rows[0])
        with self.assertRaises(ValueError):
            report.load([Trace()], 'reading')
        rows.pop()
        rows.pop()
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            report.load([Trace()], 'reading')
