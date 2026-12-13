"""Single-factor schedule and guardrails. No inference or credentials."""
import collections
import json
import unittest
from unittest.mock import patch

import report
import runner


class Ablation(unittest.TestCase):
    def test_published_studies_cannot_start_again(self):
        with patch('runner.Path.is_file', return_value=True):
            for stage in ('pilot', 'cohort', *runner.STUDIES):
                with self.assertRaisesRegex(ValueError, 'already reported'):
                    runner.plan(stage)
        with patch('runner.Path.is_file', return_value=False):
            self.assertEqual(runner.plan('memory'), ['cancel-async-tasks'])
            self.assertEqual(runner.plan('prompt'), list(runner.TASKS))
            with self.assertRaises(ValueError):
                runner.plan('unknown')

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

    def test_prompt_pair(self):
        slots = [s for task in runner.TASKS for s in runner.pending(task, 'prompt')]
        self.assertEqual(len(slots), 60)
        self.assertEqual(collections.Counter(arm for _, arm, _ in slots[::2]), {'mu': 15, 'mu-short': 15})
        self.assertTrue(all(prior is None for _, _, prior in slots))

    def test_budget_pair_has_independent_transport_and_session_guards(self):
        slots = [arm for task in runner.TASKS for _, arm, _ in runner.pending(task, 'budget')]
        self.assertEqual(collections.Counter(slots), {'mu-20': 30, 'mu-40': 30})
        self.assertEqual(sum(map(runner.request_limit, slots)), 1800)
        packet = dict(messages=[dict(role='user', content='test')], tools=[
            dict(type='function', function=dict(name=name))
            for name in ('read_file', 'write_file', 'edit_file', 'run_process')])
        response = json.dumps(dict(choices=[dict(message={}, finish_reason='stop')])).encode()
        for client, limit in (('mu', 20), ('mu-20', 20), ('mu-40', 40)):
            meter = runner.Meter(lambda _: (200, response), client)
            for _ in range(limit):
                self.assertIsNotNone(meter.request(packet))
            self.assertIsNone(meter.request(packet))
            self.assertEqual(len(meter.events), limit)
            self.assertEqual(meter.stop, 'budget')

    def test_stop_cause_does_not_infer_exhaustion_from_call_count(self):
        row = dict(stop='budget', session_error=3, finish=-1)
        self.assertEqual(report.stop_cause(row), 'requests')
        self.assertEqual(report.stop_cause(dict(row, session_error=0, finish=4)), 'steps')
        with self.assertRaises(ValueError):
            report.stop_cause(dict(row, session_error=0))
        self.assertEqual(report.stop_cause(dict(row, stop='complete')), 'complete')
        for finish, calls, expected in [('length', 0, 'length'), ('tool_calls', 8, 'model_unknown'),
                                        ('tool_calls', 9, 'oversized_batch')]:
            event = dict(finish=finish, tools=['run_process'] * calls)
            self.assertEqual(report.stop_cause(dict(stop='model', events=[event])), expected)

    def test_no_tool_summary_is_bounded_and_not_a_general_fallback(self):
        sent = []
        def send(body):
            sent.append(json.loads(body))
            return 200, json.dumps(dict(choices=[dict(message={}, finish_reason='stop')])).encode()
        main = dict(messages=[dict(role='user', content='task')], tools=[
            dict(type='function', function=dict(name=n))
            for n in ('read_file', 'write_file', 'edit_file', 'run_process')])
        helper = dict(messages=[dict(role='system', content='Summarize historical evidence for a continuing task. You have no tools.'),
                                dict(role='user', content='private-evidence')])
        for client, n, request in [('mu-keep', 5, helper), ('mu-adaptive', 4, helper),
                                   ('mu-adaptive', 5, dict(helper, tools=[])), ('mu-adaptive', 5, {'messages': main['messages']})]:
            meter = runner.Meter(send, client)
            for _ in range(n):
                self.assertIsNotNone(meter.request(main))
            self.assertIsNone(meter.request(request))
            self.assertEqual(meter.stop, 'bad_request')
            self.assertEqual(len(meter.events), n)
        meter = runner.Meter(send, 'mu-adaptive')
        for _ in range(5):
            self.assertIsNotNone(meter.request(main))
        self.assertIsNotNone(meter.request(helper))
        self.assertNotIn('tools', sent[-1])
        self.assertNotIn('tool_choice', sent[-1])
        self.assertNotIn('private-evidence', json.dumps(meter.events))
        self.assertTrue(meter.events[-1]['summary'])
        self.assertFalse(meter.events[0]['summary'])
        for _ in range(14):
            self.assertIsNotNone(meter.request(main))
        self.assertIsNone(meter.request(main))
        self.assertEqual(meter.stop, 'budget')

    def test_memory_counts_all_published_observations_and_summary_spend(self):
        self.assertEqual(runner.STUDIES['memory'], ('mu-keep', 'mu-adaptive'))
        event = dict(utc=1797091200, input=100, hit=0, miss=100, output=100, summary=False)
        row = dict(client='mu-adaptive', dispatches=6, summary_dispatches=1, generations=1,
                   summary_finish=0, summary_error=0, archived_records=0,
                   events=[event] * 5 + [dict(event, summary=True), event])
        metrics = report.memory_metrics(row)
        self.assertEqual(metrics['summary_requests'], 1)
        self.assertEqual(metrics['summary_cny'], 0.0005)
        for bad in [dict(client='mu-keep'), dict(summary_dispatches=0), dict(archived_records=1),
                    dict(dispatches=5), dict(dispatches=20), dict(events=[{}])]:
            with self.assertRaises(ValueError):
                report.memory_metrics(dict(row, **bad))

    def test_capture_rotates_all_three_positions(self):
        for task in runner.TASKS:
            series = list(runner.schedule(task, 'capture'))
            self.assertEqual(len(series), 9)
            for i in range(3):
                self.assertCountEqual([a for _, a in series[i::3]], ['mu-2k', 'mu-16k', 'mu-64k'])

    def test_capture_recovery_is_fixed_and_excludes_all_completed_slots(self):
        slots = [(task, sample, arm, prior) for task in runner.TASKS
                 for sample, arm, prior in runner.pending(task, 'capture')]
        self.assertEqual(len({(t, s, a) for t, s, a, _ in slots}), 71)
        self.assertEqual(collections.Counter(p for _, _, _, p in slots), {'interrupted': 10, 'not_started': 61})
        self.assertNotIn(('cancel-async-tasks', 1, 'mu-2k'), [x[:3] for x in slots])
        self.assertIn(('cancel-async-tasks', 1, 'mu-16k', 'interrupted'), slots)
        self.assertIn(('regex-log', 1, 'mu-64k', 'interrupted'), slots)
        with patch('runner.Path.read_bytes', return_value=b'corrupt'):
            with self.assertRaises(ValueError):
                list(runner.pending('fix-git', 'capture'))

    def test_memory_resume_retains_all_nine_complete_shards(self):
        pending = [(t, s, a, prior) for t in runner.TASKS for s, a, prior in runner.pending(t, 'memory')]
        self.assertEqual(len(pending), 6)
        self.assertEqual(pending[0], ('cancel-async-tasks', 1, 'mu-keep', 'interrupted'))
        self.assertTrue(all(t == 'cancel-async-tasks' and state == 'not_started'
                            for t, _, _, state in pending[1:]))

    def test_transport_failure_keeps_reward_but_cannot_win_a_slot(self):
        task = next(iter(runner.TASKS))
        event = dict(utc=1797091200, status=200, model='deepseek-flash', input=20, hit=0, miss=20, output=5)
        cut = dict(study='memory', task=task, sample=1, client='mu-keep', checksum=runner.TASKS[task],
                   error=None, reward=1, stop='transport', events=[event, dict(elapsed_ms=21)])
        slots = report.inventory('memory', [cut])
        self.assertEqual([s['state'] for s in slots[:2]], ['interrupted', 'not_started'])
        self.assertEqual(slots[0]['observed_reward'], 1)
        self.assertEqual(slots[0]['known_cny'], 0.00004)
        with self.assertRaises(ValueError):
            report.inventory('memory', [dict(cut, events=[event])])
        with self.assertRaises(ValueError):
            report.inventory('memory', [dict(cut, events=[event, dict(status=429)])])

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

    def test_interruption_is_not_a_valid_trial_or_a_free_retry(self):
        task = next(iter(runner.TASKS))
        good = dict(utc=1797091200, status=200, input=10, hit=0, miss=10, output=5, model='deepseek-flash')
        row = dict(task=task, sample=1, client='mu-2k', seconds=1, events=[good], reward=1,
                   stop='complete', error=None, checksum=runner.TASKS[task], study='capture')
        cut = dict(row, client='mu-16k', stop='http_402', events=[good, {'status': 402}])
        inventory = report.inventory('capture', [row, cut])
        self.assertEqual(len(inventory), 90)
        self.assertEqual([r['state'] for r in inventory[:3]], ['finished', 'interrupted', 'not_started'])
        self.assertEqual(inventory[1]['observed_reward'], 1)
        self.assertEqual(inventory[1]['known_cny'], 0.00003)
        self.assertEqual(inventory[1]['http_attempts'], 2)
        self.assertEqual(inventory[1]['priced_responses'], 1)
        self.assertIsNone(inventory[2]['observed_reward'])
        frozen = [{k: '' if v is None else str(v) for k, v in r.items()} for r in inventory]
        replacement = dict(row, client='mu-16k', resumed_from='interrupted', reward=0)
        with patch('report.frozen_inventory', return_value=frozen):
            self.assertEqual(list(report.reconcile('capture', [row, cut, replacement])), [row, replacement])
            self.assertEqual(list(report.reconcile('capture', [replacement, row, cut])), [replacement, row])
            with self.assertRaises(ValueError):
                list(report.reconcile('capture', [row, cut, dict(replacement, resumed_from='not_started')]))
            with self.assertRaises(ValueError):
                list(report.reconcile('capture', [row, cut, dict(replacement, client='mu-2k')]))
            with self.assertRaises(ValueError):
                list(report.reconcile('capture', [row, dict(cut, reward=0), replacement]))
        with self.assertRaises(ValueError):
            report.inventory('capture', [cut])
        with self.assertRaises(ValueError):
            report.inventory('capture', [row, cut, dict(row, client='mu-64k')])
        with self.assertRaises(ValueError):
            report.inventory('capture', [row, row])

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
        for stop in ('bridge', 'transport', 'bad_request', 'http_402', 'client_closed'):
            with self.assertRaises(ValueError):
                report.trial(dict(row, stop=stop))
        for change in ({'model': 'other'}, {'miss': None}, {'output': -1}):
            row['events'] = [dict(event, **change)]
            with self.assertRaisesRegex(ValueError, 'model or usage'):
                report.load([Artifact()], 'command')
        row['study'] = 'cohort'
        with self.assertRaisesRegex(ValueError, 'study'):
            report.load([Artifact()], 'command')


if __name__ == '__main__':
    unittest.main()
