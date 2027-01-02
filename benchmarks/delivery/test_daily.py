"""Offline trial controls. No guest, source lookup, API key or model."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'app/runtime'))
from delivery import daily, daily_guest


class Daily(unittest.TestCase):
    def test_context_policy_does_not_change_experiment_budget(self):
        for name, limits in (("daily", ("65536", "70", "630")), ("diagnostic", ("8192", "30", "270"))):
            for mode in ("decision", "capacity"):
                job = dict(memory=mode, budget=name)
                self.assertEqual(daily_guest.memory_options(job), ["--memory", mode])
                self.assertEqual(daily_guest.model_limits(job), limits)
        for job in (dict(memory="unknown"), dict(memory="decision", checkpoint=True)):
            with self.assertRaises(ValueError):
                daily_guest.memory_options(job)
        with self.assertRaises(ValueError):
            daily_guest.model_limits(dict(budget="unknown"))

    def test_published_positions_and_meter(self):
        # These are public, redacted receipts. Raw patches stay with the reviewer.
        rows = json.loads((daily.ROOT/'docs/acceptance/daily/results.json').read_bytes())
        expected = {'probe'}
        for label in daily.TASKS:
            arms = ['mu', 'mini', 'pi'] + (['old'] if label.startswith('B') else [])
            positions = [label+'-'+arm for arm in arms]
            expected.update(positions)
            tasks = {rows[p]['task_sha256'] for p in positions}
            self.assertEqual(len(tasks), 1)
            initial = {rows[p]['initial'] for p in positions if 'initial' in rows[p]}
            self.assertEqual(len(initial), 1)
        self.assertEqual(set(rows), expected)
        for position, row in rows.items():
            with self.subTest(position=position):
                self.assertEqual(row['charge'], sum(row[k]*v for k, v in daily.dm.POLICY['rates'].items()))
                self.assertLessEqual(row['charge'], daily.dm.POLICY['trial_units'])
                self.assertTrue(1 <= row['requests'] <= daily.dm.POLICY['max_requests'])
                if position == 'probe' or row['status'] == 'no-receipt':
                    self.assertNotIn('grade_exit', row)
                else:
                    self.assertEqual(bool(row['patch_sha256']), row['initial'] != row['final'])
                    self.assertEqual(row['status'] == 'patch', 'grade_exit' in row)
        self.assertLessEqual(sum(row['charge'] for row in rows.values()), daily.dm.POLICY['total_units'])

    def test_diagnosis_receipts(self):
        data = json.loads((daily.ROOT/'docs/acceptance/daily/diagnosis.json').read_bytes())
        runs = {r['position']: r for r in data['runs']}
        self.assertEqual(data['base'], daily.BASE)
        self.assertEqual(data['unsent'], ['D1'])
        self.assertEqual(set(runs), {'D'+str(i) for i in range(2, 9)})
        self.assertEqual(data['requests'], sum(r['requests'] for r in runs.values()))
        self.assertEqual(data['charge'], sum(r['charge'] for r in runs.values()))
        self.assertLessEqual(data['charge'], 25*daily.dm.CNY)
        for r in runs.values():
            with self.subTest(position=r['position']):
                rate = daily.dm.POLICY['rates']
                self.assertEqual(r['charge'], sum(r['usage'][k]*v for k, v in rate.items()))
                self.assertLessEqual(r['charge'], 6*daily.dm.CNY)
                self.assertLessEqual(r['seconds'], 900)
                self.assertEqual(bool(r['patch_sha256']), r['final'] != data['initial'])
                self.assertEqual(bool(r['patch_sha256']), r['grade_exit'] is not None)
                self.assertTrue(1 <= r['requests'] <= 30)
                self.assertEqual([t[0] for t in r['turns']], list(range(1, r['requests']+1)))
        for name in runs:
            row = runs[name]
            control = runs['D4' if row['task'] == 'A1' else 'D5']
            self.assertEqual(row['original_request_sha256'], control['request_sha256'])
            self.assertEqual(row['request_sha256'] != control['request_sha256'],
                             row['variant'] == 'public_note')

        # Only the two unmodified short-window runs have the reported denominator.
        windows = []
        for name in ('D4', 'D5'):
            turns = runs[name]['turns']
            windows.extend(turns[i-1:i+2] for i in range(1, len(turns)-1) if turns[i][1])
        self.assertEqual(len(windows), 16)
        self.assertEqual([[sum(w[t][k] for w in windows) for k in (2, 3, 4)] for t in range(3)],
                         [[15, 2, 50], [2, 28, 61], [15, 2, 52]])

    def test_checkpoint_varies_only_the_mu_history_policy_on_fresh_tasks(self):
        for label in ('B1', 'B2', 'B3'):
            base, new, pi, mini = [daily.job_for(label+'-'+arm, {}, live=True)
                                   for arm in ('old', 'mu', 'pi', 'mini')]
            self.assertEqual(base['agent'], 'mu')
            self.assertEqual(new, dict(base, checkpoint=True))
            self.assertEqual(pi, dict(base, agent='pi'))
            self.assertEqual(mini, dict(base, agent='mini'))
            self.assertEqual(daily_guest.memory_options(base), [])
            self.assertEqual(daily_guest.memory_options(new), [
                '--memory', 'checkpoint', '--memory-trigger-groups', '4', '--memory-keep-groups', '2'])
        self.assertEqual(daily_guest.memory_options(daily.job_for('A1-mu', {}, live=True)), [])
        with self.assertRaises(ValueError):
            daily.job_for('A1-old', {}, live=True)

    def test_feedback_must_come_from_tool(self):
        trial = daily.Trial(dict(agent='pi'), None)
        turns = [dict(role='assistant', content='echo confirmed2'), dict(role='tool', content='failed')]
        with self.assertRaises(ValueError):
            trial.exchange(3, daily.encoded(dict(messages=turns)))
        turns[-1]['content'] = 'confirmed2'
        self.assertEqual(trial.exchange(3, daily.encoded(dict(messages=turns)))[0], 200)

    def test_refuse_local_limits_without_losing_control_channel(self):
        for size, count, code in [(daily_guest.LIMIT+1, 31, 413), (1, 70, 400)]:
            with self.subTest(size=size):
                handler = object.__new__(daily_guest.Handler)
                handler.path = '/v1/chat/completions'
                handler.headers = {'Content-Length': str(size)}
                handler.rfile = io.BytesIO(b'a'*size)
                handler.server = Mock(stop=None)
                handler.server.peer.models = count
                handler.send_error = Mock()
                handler.do_POST()
                self.assertEqual(handler.send_error.call_args.args[0], code)
                self.assertTrue(handler.server.stop)
                handler.server.peer.exchange.assert_not_called()


if __name__ == '__main__':
    unittest.main()
