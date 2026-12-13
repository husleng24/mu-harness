"""Single-factor schedule and guardrails. No inference or credentials."""
import collections
import json
import unittest

import report
import runner


class Ablation(unittest.TestCase):
    def test_command_pair(self):
        first = collections.Counter()
        for task in runner.TASKS:
            schedule = list(runner.schedule(task, 'command'))
            self.assertEqual(len(schedule), 6)
            for sample in range(1, 4):
                order = [arm for n, arm in schedule if n == sample]
                self.assertCountEqual(order, ['mu', 'mu-bash'])
                first[order[0]] += 1
        self.assertEqual(first, {'mu': 15, 'mu-bash': 15})
        with self.assertRaises(ValueError):
            list(runner.schedule(task, 'unknown'))

    def test_capture_rotates_all_three_positions(self):
        for task in runner.TASKS:
            series = list(runner.schedule(task, 'capture'))
            self.assertEqual(len(series), 9)
            for i in range(3):
                self.assertCountEqual([a for _, a in series[i::3]], ['mu-2k', 'mu-16k', 'mu-64k'])

    def test_wrong_worker_never_spends(self):
        def reject(_):
            self.fail('wrong tools reached provider')
        for arm, tool in [('mu', 'bash'), ('mu-bash', 'run_process')]:
            meter = runner.Meter(reject, arm)
            packet = dict(messages=[dict(role='user', content='test')], tools=[
                dict(type='function', function=dict(name=name))
                for name in ('read_file', 'write_file', 'edit_file', tool)])
            self.assertIsNone(meter.request(packet))
            self.assertEqual(meter.stop, 'bad_request')
            self.assertEqual(meter.events, [])

    def test_unbalanced_or_mislabeled_runs_rejected(self):
        task = next(iter(runner.TASKS))
        event = dict(utc=1797091200, status=200, input=3, hit=0, miss=3, output=4, model='deepseek-flash')
        row = dict(task=task, sample=1, client='mu', seconds=1, events=[event], reward=1,
                   stop='complete', error=None, checksum=runner.TASKS[task], study='command')
        class Artifact:
            def read_text(self):
                return json.dumps(row)
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            report.load([Artifact()], 'command')
        with self.assertRaisesRegex(ValueError, 'repeated'):
            report.load([Artifact(), Artifact()], 'command')
        row['study'] = 'cohort'
        with self.assertRaisesRegex(ValueError, 'study'):
            report.load([Artifact()], 'command')


if __name__ == '__main__':
    unittest.main()
