"""Single-factor schedule and guardrails. No inference or credentials."""
import collections
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import report
import runner


class Ablation(unittest.TestCase):
    def test_experiment_patches_apply_to_the_worker_control(self):
        here = Path(__file__).resolve().parent
        source = here.parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            variants = sorted(here.glob('*.patch'))
            self.assertTrue(variants)
            # Match build-pair.sh without invoking Docker or touching the checkout.
            paths = {line[6:] for variant in variants for line in variant.read_text().splitlines()
                     if line.startswith('--- a/')}
            for path in paths:
                self.assertFalse(Path(path).is_absolute() or '..' in Path(path).parts)
                (root/path).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(source/path, root/path)
            tools = 'adapters/actions/local_tools.c'
            original = (source/tools).read_bytes()
            control = subprocess.check_output([sys.executable, '-B', here/'tool_hints.py', 'mu-worker'],
                                              input=original)
            for variant in variants:
                with self.subTest(variant=variant.name):
                    (root/tools).write_bytes(original if variant.stem == 'reminder' else control)
                    subprocess.run(['git', 'apply', '--no-index', '--check', variant], cwd=root, check=True)

    def test_screen_on_paired_tasks_including_failed_trial_costs(self):
        def rows(counts, cost):
            # Charge only the failed attempts so dropping them would change the verdict.
            return [dict(task=task, reward=int(i < passed), cny=0 if i < passed else cost)
                    for task, passed in zip(runner.TASKS, counts) for i in range(3)]

        control = rows([3, 1, 0, 0] + [2] * 6, 1)
        for first, cost, decision in [([3, 1, 1, 1], 2, 'retest_quality'),
                                      ([3, 1, 0, 1], 0.5, 'keep'),
                                      ([3, 0, 3, 0], 1, 'keep'),  # Two more passes but one win and one loss.
                                      ([3, 1, 0, 0], 0.9, 'retest_cost'),
                                      ([3, 1, 0, 0], 0.90000001, 'keep'),
                                      ([2, 2, 0, 0], 0.5, 'keep')]:
            with self.subTest(first=first, cost=cost):
                result = report.screen(control, rows(first + [2] * 6, cost))
                self.assertEqual(result['decision'], decision)
                self.assertEqual(result['wins'] + result['ties'] + result['losses'], 10)
        self.assertEqual(report.screen(rows([0] * 10, 1), rows([0] * 10, 0.5))['decision'], 'keep')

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

    def check_terminal_replies(self, row):
        events = row['events']
        # A failed request builder did dispatch the adapter but never
        # exchanged the final packet. A decode error did use the network.
        before_send = dict(row, stop='model', chat_error='request', session_error=0, host_error=0,
                           finish=3, events=events[:-1], proposed=19, validated=19, authorized=19,
                           executed=19, observations=19, steps=39, last_request_id=39)
        report.validate_candidate(before_send)
        report.validate_candidate(dict(before_send, chat_error='request_capacity'))
        with self.assertRaises(ValueError):
            report.validate_candidate(dict(before_send, events=events, chat_error='request_capacity'))
        with self.assertRaises(ValueError):
            report.validate_candidate(dict(before_send, chat_error='history'))
        # A rejected final response may include a whole unaccepted batch.
        report.validate_candidate(dict(before_send, events=events, chat_error='history'))
        for code in ('action_limit', 'length'):
            with self.assertRaises(ValueError):
                report.validate_candidate(dict(before_send, events=events, chat_error=code))
        done = dict(events[-1], finish='stop', tools=[])
        completed = dict(before_send, events=events[:-1] + [done], stop='complete', chat_error='none', finish=0)
        report.validate_candidate(completed)
        refused = dict(completed, stop='refusal', finish=1)
        report.validate_candidate(dict(refused, events=events[:-1] + [dict(done, finish='content_filter')]))
        with self.assertRaises(ValueError):
            report.validate_candidate(dict(refused, events=events[:-1] + [dict(done, finish='length')]))
        with self.assertRaises(ValueError):
            report.validate_candidate(dict(completed, events=events[:-1] + [dict(done, finish='length')]))

    def check_capacity_stops(self, row):
        event = row['events'][0]
        # The Host can run out of space before the next model request
        # (dispatch already charged), or during the last tool batch.
        full = dict(row, stop='host', host_error=2, session_error=0, dispatches=8,
                    events=[dict(event, observations=8 * i, tools=['read_file'] * 8) for i in range(7)],
                    proposed=56, validated=56, authorized=56, executed=56, observations=56,
                    steps=64, last_request_id=64)
        interrupted = dict(full, dispatches=7, observations=54, validated=54, authorized=54, executed=54,
                           steps=62, last_request_id=62)
        for sample in (full, interrupted):
            with self.subTest(study=row['study'], capacity=sample['dispatches']):
                self.assertTrue(runner.finished(sample))
                report.validate_candidate(sample)
                self.assertEqual(report.stop_cause(sample), 'host_capacity')
                for change in (dict(host_error=6), dict(steps=61), dict(events=sample['events'][:-1]),
                               dict(cleanup_failed=1), dict(observation_missing=1)):
                    with self.assertRaises(ValueError):
                        report.validate_candidate(dict(sample, **change))
        report.validate_candidate(dict(full, host_error=0, stop='budget', finish=4, dispatches=11,
                                       events=[dict(event, observations=5 * i, tools=['read_file'] * 5) for i in range(11)],
                                       proposed=55, observations=53, validated=53, authorized=53, executed=53))

    def test_offline_candidates_require_matching_budget_and_full_diagnostics(self):
        class Artifact:
            def read_text(self):
                return '\n'.join(map(json.dumps, rows))

        def load():
            # These synthetic rows describe a fresh full schedule. The real
            # interrupted batches have their own immutable inventory tests.
            with patch.object(report, 'FROZEN', {}), contextlib.redirect_stdout(io.StringIO()):
                return report.load([Artifact()], study)

        event = dict(utc=1797091200, status=200, input=10, hit=0, miss=10, output=5, model='deepseek-flash',
                     finish='tool_calls', tools=['read_file'], repeated=0, observations=0, elapsed_ms=20, request_bytes=512)
        for study, count in [('position', 90), ('budget', 60), ('output', 60), ('search', 60)]:
            suffixes = {runner.instruction_suffix(arm) for arm in runner.STUDIES[study]}
            self.assertEqual(len(suffixes), 1)
            self.assertEqual('20 model turns' in suffixes.pop(), study != 'budget')
            rows = []
            for task, checksum in runner.TASKS.items():
                for sample, arm in runner.schedule(task, study):
                    limit = runner.request_limit(arm)
                    # One action per dispatch reaches the step ceiling at 32.
                    cap = min(32, limit)
                    exhausted = cap == limit
                    row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
                    row.update(task=task, sample=sample, client=arm, study=study, checksum=checksum,
                               outcomes=['ok'] * cap,
                               events=[dict(event, observations=i, max_tokens=runner.output_limit(arm), call_groups=[i+1])
                                       for i in range(cap)], seconds=1, agent_ms=800,
                               stop='budget', error=None, reward=0,
                               session_error=3 if exhausted else 0, host_error=7 if exhausted else 0,
                               finish=-1 if exhausted else 4, dispatches=cap, dispatch_limit=limit,
                               steps=cap * 2 + int(exhausted), observations=cap, denied=0, tool_errors=0, proposed=cap,
                               validated=cap, authorized=cap, executed=cap, last_request_id=cap * 2 + int(exhausted),
                               chat_error='none')
                    rows.append(row)
            scored = load()
            self.assertEqual(len(scored), count)
            for result in scored:
                expected = 'steps' if result['client'] == 'mu-40' else 'requests'
                self.assertEqual(result['stop_cause'], expected)
                if study != 'budget':
                    self.assertEqual(result['max_tokens'], 32768 if result['client'] == 'mu-output-32768' else 16384)
                    self.assertEqual(result['early_length'], 0)
            self.check_terminal_replies(rows[0])
            self.check_capacity_stops(rows[0])
            events = rows[0]['events']
            if study == 'output':
                original = rows[0]
                self.assertEqual(report.inventory(study, [original])[0]['state'], 'finished')
                for change in (dict(stop='invalid_response'), dict(outcomes=[]), dict(steps=1)):
                    with self.assertRaises(ValueError):
                        report.inventory(study, [dict(original, **change)])
                for n in (1, 3, 4):
                    last = dict(events[n - 1], finish='length', tools=['other'])
                    rows[0] = dict(original, events=[*events[:n - 1], last], stop='model', chat_error='length',
                                   session_error=0, host_error=0, finish=3, dispatches=n, proposed=n - 1,
                                   observations=n - 1, outcomes=['ok'] * (n - 1), validated=n - 1,
                                   authorized=n - 1, executed=n - 1, steps=2*n - 1, last_request_id=2*n - 1)
                    truncated = next(r for r in load() if r['stop'] == 'model')
                    self.assertEqual((truncated['early_length'], truncated['observations']), (int(n <= 3), n - 1))
                rows[0] = original
            bad_events = [[{k: v for k, v in e.items() if k != field} for e in events]
                          for field in ('tools', 'repeated', 'elapsed_ms', 'observations')]
            bad_events += [events[:-1], [dict(e, tools=[]) for e in events], [dict(e, repeated=2) for e in events]]
            bad_events += [[dict(e, tools=e['tools'] * 2) for e in events], [dict(e, observations=0) for e in events]]
            if study != 'budget':
                for field, value in (('call_groups', None), ('max_tokens', None), ('max_tokens', 32768), ('output', 16385)):
                    bad_events.append([*events[:-1], dict(events[-1], **{field: value})])
            invalid = [
                dict(dispatch_limit=123), dict(steps=None), dict(events=[event] * 25),
                dict(dispatches=19), dict(summary_dispatches=1), dict(cleanup_failed=1),
                dict(tool_cleanup=1, tool_errors=1), dict(last_request_id=0), dict(seconds=-1),
                dict(steps=40), dict(steps=64), dict(observation_missing=1),
                dict(proposed=0, validated=0, authorized=0, executed=0, observations=0,
                     events=[dict(e, tools=[], observations=0) for e in events], steps=21, last_request_id=21),
                dict(host_error=0), dict(authorized=19, executed=19, invalid=1, tool_errors=1),
                dict(stop='capacity', session_error=0, host_error=0, finish=5, steps=40, last_request_id=40),
                dict(session_error=0, host_error=0, finish=4, steps=40),
                dict(session_error=0, host_error=0, finish=4, steps=64),
                *(dict(events=bad) for bad in bad_events),
            ]
            for i, change in enumerate(invalid):
                original = rows[0]
                rows[0] = dict(original, **change)
                with self.subTest(study=study, case=i), self.assertRaises(ValueError):
                    load()
                rows[0] = original
            for row in rows:
                row['events'] = [dict(e, model='other') for e in row['events']]
            with self.assertRaises(ValueError):
                load()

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
            for name in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')])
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

    def test_legacy_stop_evidence_survives_projection(self):
        event = dict(utc=1797091200, status=200, input=3, hit=0, miss=3, output=4,
                     finish='tool_calls', tools=['run_process'] * 10, model='deepseek-flash')
        rows = [dict(task=task, sample=sample, client=arm, study='command', checksum=checksum,
                     stop='model', finish=3, error=None, reward=0, events=[event], seconds=1)
                for task, checksum in runner.TASKS.items() for sample, arm in runner.schedule(task, 'command')]

        class Artifact:
            def read_text(self):
                return '\n'.join(map(json.dumps, rows))

        result = report.load([Artifact()], 'command')
        self.assertEqual({r['stop_cause'] for r in result}, {'oversized_batch'})
        self.assertEqual({r['last_calls'] for r in result}, {10})
        for key, value in [('dispatch_limit', 123), ('chat_error', 'none'), ('summary_dispatches', 0)]:
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.load([Artifact()], 'command')
            del rows[0][key]

    def test_no_tool_summary_is_bounded_and_not_a_general_fallback(self):
        sent = []
        def send(body):
            sent.append(json.loads(body))
            return 200, json.dumps(dict(choices=[dict(message={}, finish_reason='stop')])).encode()
        main = dict(messages=[dict(role='user', content='task')], tools=[
            dict(type='function', function=dict(name=n))
            for n in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')])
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

    def test_measured_summary_failure_keeps_the_independent_verdict(self):
        task = next(iter(runner.TASKS))
        event = dict(utc=1797091200, status=200, model='deepseek-flash', input=20, hit=0, miss=20, output=5)
        row = dict(task=task, checksum=runner.TASKS[task], study='memory', client='mu-adaptive', sample=1,
                   steps=11, seconds=1, stop='host', session_error=4, host_error=7, finish=-1, error=None,
                   summary_dispatches=1, dispatches=5, reward=1, summary_error=0, summary_finish=3,
                   events=[dict(event, summary=False)] * 5 + [dict(event, summary=True, finish='stop', tools=[])])
        for finish in (0, 1, 3):
            self.assertTrue(runner.finished(dict(row, summary_finish=finish)))
        for count in (0, 1, 8, 9):
            last = dict(event, summary=True, finish='tool_calls', tools=['read_file'] * count)
            sample = dict(row, summary_finish=5, events=row['events'][:-1] + [last])
            self.assertEqual(runner.finished(sample), 1 <= count <= 8)
            self.assertFalse(runner.finished(dict(sample, summary_finish=0)))
            self.assertFalse(runner.finished(dict(sample, summary_finish=0,
                                                  events=sample['events'][:-1] + [dict(last, finish='length')])))
            self.assertEqual(runner.finished(dict(sample, summary_finish=1)), count <= 8)
            self.assertFalse(runner.finished(dict(sample, summary_error=6)))
            self.assertFalse(runner.finished(dict(sample, events=sample['events'][:-1] + [dict(last, finish='stop')])))
        self.assertEqual(report.stop_cause(row), 'summary_failed')
        self.assertEqual(report.trial(row)['reward'], 1)
        for bad in (dict(client='mu-keep'), dict(study='position'), dict(summary_dispatches=0),
                    dict(cleanup_failed=1), dict(host_error=6), dict(events=row['events'][:-1]),
                    dict(summary_error=6), dict(summary_finish=-1), dict(summary_finish=2)):
            self.assertFalse(runner.finished(dict(row, **bad)))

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

    def test_position_recovery_excludes_all_shards_that_started(self):
        # Four GitHub jobs had no runner and no steps. Every other job
        # started, so no slot in those shards may be scheduled again.
        missing = {'financial-document-processor', 'log-summary-date-ranges',
                   'multi-source-data-merger', 'sqlite-db-truncate'}
        pending = [(task, *slot) for task in runner.TASKS for slot in runner.pending(task, 'position')]
        expected = [(task, sample, arm, 'not_started') for task in runner.TASKS if task in missing
                    for sample, arm in runner.schedule(task, 'position')]
        self.assertEqual(pending, expected)
        self.assertEqual(sum(runner.request_limit(arm) for _, _, arm, _ in pending), 720)
        with patch('runner.Path.read_bytes', return_value=b'corrupt'):
            with self.assertRaises(ValueError):
                list(runner.pending('fix-git', 'position'))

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
        for reason in ('transport', 'timeout'):
            interrupted = dict(cut, stop=reason)
            slots = report.inventory('memory', [interrupted])
            self.assertEqual([s['state'] for s in slots[:2]], ['interrupted', 'not_started'])
            self.assertEqual(slots[0]['observed_reward'], 1)
            self.assertEqual(slots[0]['stop'], reason)
            self.assertEqual(slots[0]['known_cny'], 0.00004)
            self.assertEqual((slots[0]['http_attempts'], slots[0]['priced_responses']), (2, 1))
            with self.assertRaises(ValueError):
                report.trial(interrupted)
            for last in (event, dict(status=429), dict(input=10)):
                with self.assertRaises(ValueError):
                    report.inventory('memory', [dict(interrupted, events=[event, last])])
            with self.assertRaises(ValueError):
                report.inventory('memory', [dict(interrupted, events=[event])])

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



    def test_capture_merge_validates_the_full_schedule_before_ranking(self):
        event = dict(utc=1797091200, status=200, input=10, hit=0, miss=10, output=5, model='deepseek-flash')
        rows = [dict(task=t, sample=s, client=c, study='capture', checksum=runner.TASKS[t],
                     events=[event], seconds=1, stop='complete', error=None, reward=1,
                     session_error=0, host_error=0, finish=0, dispatches=1, observations=0, denied=0,
                     tool_errors=0, invalid=0, truncated=0, launch=0, nonzero=0, timeouts=0)
                for t in runner.TASKS for s, c in runner.schedule(t, 'capture')]
        cut = dict(rows[1], stop='http_429', events=[event, {'status': 429}])
        first = [rows[0], cut]
        frozen = [{k: '' if v is None else str(v) for k, v in row.items()}
                  for row in report.inventory('capture', first)]
        second = [dict(r, resumed_from=s['state'], reward=0) for r, s in zip(rows[1:], frozen[1:])]

        def merge(batch):
            class Artifact:
                def read_text(self):
                    return '\n'.join(map(json.dumps, batch + first))
            with patch('report.frozen_inventory', return_value=frozen), contextlib.redirect_stdout(io.StringIO()):
                return report.load([Artifact()], 'capture')

        result = merge(list(reversed(second)))
        self.assertEqual(len(result), 90)
        self.assertEqual(sum(r['reward'] for r in result), 1)
        self.assertEqual(collections.Counter(r['prior_state'] for r in result),
                         {'finished': 1, 'interrupted': 1, 'not_started': 88})
        with patch('report.frozen_inventory', return_value=frozen):
            retry = dict(second[0], stop='http_402', events=[event, {'status': 402}])
            audit = report.inventory('capture', first + [retry])
            self.assertEqual([s['state'] for s in audit[:3]], ['finished', 'interrupted', 'not_started'])
            self.assertEqual(audit[1]['stop'], 'http_402')
        for bad in (second[1:], second + second[:1],
                    [dict(second[0], resumed_from='not_started')] + second[1:],
                    [dict(second[0], task='unknown')] + second[1:],
                    [dict(second[0], events=[dict(event, output=None)])] + second[1:],
                    [dict(second[0], truncated=-1)] + second[1:],
                    [dict(second[0], truncated=1)] + second[1:],
                    [dict(second[0], dispatches=0)] + second[1:],
                    [dict(second[0], session_error=3, host_error=7, finish=-1, stop='budget')] + second[1:],
                    [dict(second[0], host_error=-1, stop='host')] + second[1:],
                    [dict(second[0], session_error=6, stop='host')] + second[1:],
                    [dict(second[0], invalid=1, observations=1)] + second[1:],
                    [dict(second[0], session_error=3, finish=4)] + second[1:],
                    [dict(second[0], finish=4)] + second[1:],
                    [dict(second[0], stop='bridge')] + second[1:]):
            with self.assertRaises(ValueError):
                merge(bad)

    def test_inventory_counts_only_metered_responses(self):
        task = next(iter(runner.TASKS))
        event = dict(utc=1797091200, status=200, input=10, hit=0, miss=10, output=5, model='deepseek-flash')
        row = dict(task=task, sample=1, client='mu-2k', study='capture', checksum=runner.TASKS[task],
                   events=[event, dict(event, output=None), {'status': 429}], seconds=1,
                   stop='http_429', error=None, reward=0)
        entry = report.inventory('capture', [row])[0]
        self.assertEqual(entry['priced_responses'], 1)
        self.assertEqual(entry['known_cny'], .00003)
        self.assertEqual(entry['http_attempts'], 3)


if __name__ == '__main__':
    unittest.main()
