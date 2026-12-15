"""The one-task comparison is a diagnostic, not a ten-task screen."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import report
import runner
import test_progress


class Compressor(unittest.TestCase):
    task = 'write-compressor'
    checksum = '7aa3946dadb964150bc0e579ab3108a57e30d107d2167d59c986279b205b02b6'
    order = [(1, 'mu-current'), (1, 'mu-check'), (2, 'mu-check'),
             (2, 'mu-current'), (3, 'mu-current'), (3, 'mu-check')]

    def test_only_three_pairs(self):
        self.assertEqual(runner.tasks_for('compressor'), {self.task: self.checksum})
        with patch('runner.Path.is_file', return_value=False):
            self.assertEqual(runner.plan('compressor'), [self.task])
        self.assertEqual(list(runner.batch(self.task, 'compressor', None)),
                         [(n, c, None) for n, c in self.order])
        for client in runner.STUDIES['compressor']:
            self.assertIn(client, runner.MEASURED_CLIENTS)
            self.assertEqual(runner.request_limit(client), 20)
            self.assertEqual(runner.output_limit(client), 16384)
            self.assertEqual(runner.worker_tools(client), runner.worker_tools('mu'))
            self.assertEqual(runner.instruction_suffix(client), runner.instruction_suffix('mu'))
        self.assertEqual(runner.worker_command('mu-current'), ('mu-worker', []))
        self.assertEqual(runner.worker_command('mu-check'), ('mu-check', []))
        with self.assertRaises(ValueError):
            list(runner.batch('path-tracing', 'compressor', None))
        with self.assertRaises(ValueError):
            list(runner.batch(self.task, 'compressor', 'rest'))
        with patch('runner.Path.is_file', return_value=True), self.assertRaisesRegex(ValueError, 'already reported'):
            runner.plan('compressor')

    def test_balanced_results_without_screening(self):
        rows = [dict(test_progress.Progress.example(next(iter(runner.TASKS)), n, c),
                     task=self.task, checksum=self.checksum, study='compressor', reward=int(c == 'mu-check'))
                for n, c in self.order]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'trials.jsonl')
            for bad in [rows[:-1], rows + rows[:1], [dict(rows[0], checksum='other'), *rows[1:]]]:
                path.write_text('\n'.join(map(json.dumps, bad)))
                with self.assertRaises(ValueError):
                    report.load([path], 'compressor')
            path.write_text('\n'.join(map(json.dumps, rows)))
            out = subprocess.check_output([sys.executable, '-B', report.__file__, '--study', 'compressor', path],
                                          cwd=directory, text=True)
            self.assertIn('mu-current 000', out)
            self.assertIn('mu-check 111', out)
            self.assertNotIn('decision', out)
