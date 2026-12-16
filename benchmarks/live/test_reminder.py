"""The budget reminder is a one-task experiment with one permitted message change."""
import json
import unittest
from unittest.mock import Mock, patch

import preflight
import report
import runner
import test_progress


class Reminder(unittest.TestCase):
    task = 'cobol-modernization'
    checksum = '1d068f63a7d36ec098b620a8b2062419c1a9a2eff6458bc3ff56eb325ebf5903'
    control, candidate = 'mu-reminder-control', 'mu-reminder'

    def test_frozen_pairs(self):
        a, b = self.control, self.candidate
        self.assertEqual(runner.tasks_for('reminder'), {self.task: self.checksum})
        with patch('runner.Path.is_file', return_value=False):
            self.assertEqual(runner.plan('reminder'), [self.task])
        with patch('runner.Path.is_file', return_value=True), self.assertRaisesRegex(ValueError, 'already reported'):
            runner.plan('reminder')
        slots = list(runner.batch(self.task, 'reminder', None))
        self.assertEqual(slots, [(1, a, None), (1, b, None), (2, b, None),
                                 (2, a, None), (3, a, None), (3, b, None)])
        for task, phase in [('write-compressor', None), (self.task, 'rest')]:
            with self.assertRaises(ValueError):
                list(runner.batch(task, 'reminder', phase))
        for client, binary in [(a, 'mu-worker'), (b, 'mu-reminder')]:
            self.assertEqual(runner.worker_command(client), (binary, []))
            self.assertIn(client, runner.MEASURED_CLIENTS)
            self.assertEqual(runner.request_limit(client), 20)
            self.assertEqual(runner.output_limit(client), 16384)
            self.assertEqual(runner.worker_tools(client), runner.worker_tools('mu'))
            self.assertEqual(runner.instruction_suffix(client), runner.instruction_suffix('mu'))

    def test_only_the_penultimate_request(self):
        for client in (self.control, self.candidate):
            tools = [dict(type='function', function=dict(name=n)) for n in runner.worker_tools(client)]
            system = dict(role='system', content='fixture')
            packet = dict(messages=[system], tools=tools)
            send = Mock(wraps=preflight.synthetic)
            meter = runner.Meter(send, client)
            for i in range(1, 21):
                expected = client == self.candidate and i == 19
                system['content'] = 'fixture' + (runner.REMINDER if expected else '')
                self.assertIsNotNone(meter.request(packet))
                self.assertIs(meter.events[-1]['reminder'], expected)
            self.assertIsNone(meter.request(packet))
            self.assertEqual(meter.stop, 'budget')
            self.assertEqual(send.call_count, 20)
            self.assertNotIn('fixture', json.dumps(meter.events))
            for turn, copies in [(1, 1), (19, 2), (19, int(client == self.control))]:
                meter = runner.Meter(send, client)
                meter.events = [{}] * (turn - 1)
                system['content'] = 'fixture' + runner.REMINDER * copies
                self.assertIsNone(meter.request(packet))
                self.assertEqual(meter.stop, 'bad_request')
                self.assertEqual(send.call_count, 20)

    def test_interruption_is_one_unpriced_attempt(self):
        tools = [dict(type='function', function=dict(name=n)) for n in runner.worker_tools(self.control)]
        packet = dict(messages=[dict(role='system', content='fixture')], tools=tools)
        send = Mock(side_effect=TimeoutError)
        meter = runner.Meter(send, self.control)
        self.assertIsNone(meter.request(packet))
        self.assertIsNone(meter.request(packet))
        send.assert_called_once()
        row = dict(task=self.task, checksum=self.checksum, study='reminder', sample=1, client=self.control,
                   stop=meter.stop, events=meter.events, error=None, reward=0)
        first, *pending = report.inventory('reminder', [row])
        self.assertEqual(first['state'], 'interrupted')
        self.assertEqual(first['http_attempts'], 1)
        self.assertIsNone(first['known_cny'])
        self.assertEqual([r['state'] for r in pending], ['not_started'] * 5)

    def test_all_six_scores_required_even_if_no_reminder_reached(self):
        rows = []
        for sample, client in runner.schedule(self.task, 'reminder'):
            row = test_progress.Progress.example(next(iter(runner.TASKS)), sample, client)
            row.update(study='reminder', task=self.task, checksum=self.checksum, reward=0)
            row['events'][0]['reminder'] = False
            rows.append(row)

        def load(records):
            source = Mock()
            source.read_text.return_value = '\n'.join(map(json.dumps, records))
            return report.load([source], 'reminder')

        scores = load(rows)
        self.assertEqual(len(scores), 6)
        self.assertTrue(all(r['unreturned_observations'] == r['reminders'] == r['reward'] == 0 for r in scores))
        for bad in [rows[1:], rows + rows[:1], [dict(rows[0], checksum='wrong'), *rows[1:]]]:
            with self.assertRaises(ValueError):
                load(bad)
        for value in (True, 0, None):
            rows[0]['events'][0]['reminder'] = value
            with self.assertRaisesRegex(ValueError, 'reminder'):
                load(rows)
