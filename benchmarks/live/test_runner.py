"""No network or model credential required."""
import csv
import io
import json
import os
import sys
import unittest
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import report
import runner


@patch('runner.time.time', new=lambda: 1797091200)  # Frozen off-peak fixture, independent of the CI clock.
class TestMeter(unittest.TestCase):
    def test_discovery_requires_the_selected_arm_and_both_declarations(self):
        for client, extra in [('mu-search-off', []), ('mu-search-on', ['find_paths', 'search_text']),
                              ('mu-output-32768', []), ('mu-head-0', [])]:
            expected = ['read_file', 'write_file', 'apply_edits', 'bash', 'read_job'] + extra
            for names in (expected, expected[:-1], expected + ['find_paths'], expected[::-1]):
                meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()), client)
                tools = [dict(type='function', function=dict(name=n)) for n in names]
                result = meter.request(dict(self.body, tools=tools))
                self.assertEqual(result is not None, names == expected, client)
                self.assertEqual(len(meter.events), int(names == expected))

    def test_approved_schedule_and_worker_selection(self):
        for stage, trials in [('output', 60), ('position', 90), ('search', 60)]:
            arms = runner.STUDIES[stage]
            slots = [(t, i, a) for t in runner.TASKS for i, a in runner.schedule(t, stage)]
            self.assertEqual(len(slots), trials)
            self.assertEqual(len(set(slots)), trials)
            self.assertEqual(sum(runner.request_limit(a) for _, _, a in slots), trials * 20)
            self.assertEqual(len({runner.instruction_suffix(a) for a in arms}), 1)
            for client in arms:
                worker, flags = runner.worker_command(client)
                self.assertEqual(worker, client if stage == 'position' else 'mu-worker')
                self.assertEqual(flags, ['--search'] if client == 'mu-search-on' else [])

    def test_groups_identify_repeated_proposals_without_exporting_arguments(self):
        reply = self.reply['choices'][0]
        reply['finish_reason'] = 'tool_calls'
        meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()), 'mu-output-16384')
        tools = [dict(type='function', function=dict(name=n))
                 for n in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')]
        for names in (['bash', 'read_file'], ['apply_edits'], ['bash', 'bash']):
            reply['message']['tool_calls'] = [
                dict(function=dict(name=n, arguments='private-args'), id=str(i)) for i, n in enumerate(names)]
            self.assertIsNotNone(meter.request(dict(self.body, tools=tools)))
        self.assertEqual([e['call_groups'] for e in meter.events], [[1, 2], [3], [1, 1]])
        self.assertEqual([e['repeated'] for e in meter.events], [0, 0, 2])
        self.assertNotIn('private-', json.dumps(meter.events))

    def test_output_study_changes_only_upstream_limit(self):
        payloads = []
        def send(body):
            payloads.append(json.loads(body))
            return 200, json.dumps(self.reply).encode()
        tools = [dict(type='function', function=dict(name=n))
                 for n in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')]
        for client, expected in (('mu-output-16384', 16384), ('mu-output-32768', 32768)):
            meter = runner.Meter(send, client)
            for _ in range(20):
                self.assertIsNotNone(meter.request(dict(self.body, tools=tools)))
                self.assertEqual(meter.events[-1]['max_tokens'], expected)
                self.assertEqual(payloads[-1].pop('max_tokens'), expected)
            self.assertIsNone(meter.request(dict(self.body, tools=tools)))
            self.assertEqual(meter.stop, 'budget')
        self.assertEqual(len(payloads), 40)
        self.assertEqual(payloads[:20], payloads[20:])

    def test_command_identity_is_cwd_and_exact_script_without_changing_reply(self):
        reply = self.reply['choices'][0]
        reply['finish_reason'] = 'tool_calls'
        meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()), 'mu-output-16384')
        tools = [dict(type='function', function=dict(name=n))
                 for n in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')]
        commands = ['{"cwd":".","command":"test private"}', '{ "command": "test private", "cwd": "." }',
                    '{"command":"private test","cwd":"."}', '{"command":"test private","cwd":"sub"}',
                    '{"command":"test  private","cwd":"."}']
        reply['message']['tool_calls'] = [dict(function=dict(name='bash', arguments=a),
                                                id=str(i)) for i, a in enumerate(commands)]
        self.assertEqual(json.loads(meter.request(dict(self.body, tools=tools))), self.reply)
        self.assertEqual(meter.events[0]['call_groups'], [1, 1, 2, 3, 4])
        for malformed in ('{"cwd":".","command":"","command":"test private"}', json.loads(commands[0])):
            reply['message']['tool_calls'] = [dict(function=dict(name='bash', arguments=malformed), id='bad')]
            self.assertEqual(json.loads(meter.request(dict(self.body, tools=tools))), self.reply)
            self.assertNotEqual(meter.events[-1]['call_groups'], [1])
        self.assertNotIn('private', json.dumps(meter.events))

    def test_truncated_call_reaches_chat_without_repair_or_disclosure(self):
        choice = self.reply['choices'][0]
        choice['finish_reason'] = 'length'
        for call in (dict(function=dict(arguments='{')), dict(function=dict(name=['private'])), {}):
            choice['message']['tool_calls'] = [call]
            meter = runner.Meter(lambda _: (200, json.dumps(self.reply).encode()))
            self.assertEqual(json.loads(meter.request(self.body)), self.reply)
            self.assertIsNone(meter.stop)
            self.assertEqual(meter.events[0]['tools'], ['other'])
            self.assertNotIn('private', json.dumps(meter.events))

    def test_only_named_dispatch_candidate_can_call_after_twenty(self):
        tools = [dict(type='function', function=dict(name=n))
                 for n in ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job')]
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
        task = next(t for t in runner.TASKS if any(runner.pending(t, 'position')))
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', BENCH_MODEL_API_KEY='fixture')
        for stop in ('timeout', 'transport', 'response_capacity', 'http_429', 'client_exit'):
            row = dict(client='mu-head-2048', reward=0, stop=stop, error=None, events=[{}], seconds=1)
            with patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', ['runner', 'position', task]), \
                    patch('runner.Path.is_file', return_value=False), \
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

    def test_provider_stop_has_no_terminal_worker_packet(self):
        task = next(iter(runner.TASKS))
        sample, client = next(iter(runner.schedule(task, 'output')))
        trial = dict(task_checksum=runner.TASKS[task], agent_info=dict(name=client),
                     verifier_result=dict(rewards=dict(reward=1)),
                     agent_result=dict(metadata=dict(stop='bridge', agent_ms=10)))

        def interrupted(server, child, meter):
            meter.events.append(dict(status=503, elapsed_ms=1))
            meter.stop = 'http_503'

        with patch('runner.subprocess.Popen') as child, patch('runner.serve', interrupted), \
                patch('runner.Path.glob', return_value=[Path('trial')]), \
                patch('runner.Path.read_text', return_value=json.dumps(trial)), patch('sys.stdout', new=io.StringIO()):
            child.return_value.__enter__.return_value.wait.return_value = 0
            row = runner.run_trial(task, sample, client, None)
            with patch('runner.serve'):
                missing = runner.run_trial(task, sample, client, None)
        self.assertEqual(missing['error'], 'InvalidWorkerOutcomes')
        self.assertIsNone(row['error'])
        self.assertFalse(runner.finished(row))
        row['study'] = 'output'
        first = report.inventory('output', [row])[0]
        self.assertEqual((first['state'], first['http_attempts'], first['observed_reward']), ('interrupted', 1, 1))
        for stop, status in (('http_503', 502), ('http_200', 200), ('http_503', '503')):
            with self.assertRaises(ValueError):
                report.inventory('output', [dict(row, stop=stop, events=[dict(status=status)])])

    def test_unmetered_or_over_limit_response_pauses_measured_shard(self):
        event = dict(status=200, model='deepseek-flash', max_tokens=16384, input=101, hit=1, miss=100, output=16384)
        row = dict(client='mu-output-16384', study='output', stop='complete', error=None, events=[event])
        self.assertTrue(runner.finished(row))
        for change in (dict(model='other'), dict(max_tokens=32768), dict(output=16385),
                       dict(hit=0), dict(miss=None), dict(input=True), dict(status=503), dict(total=1)):
            self.assertFalse(runner.finished(dict(row, events=[dict(event, **change)])))

    def test_bad_metering_stops_immediately_and_is_inventoried_once(self):
        task = next(iter(runner.TASKS))
        for study in ('output', 'position', 'search'):
            sample, client = next(iter(runner.schedule(task, study)))
            packet = dict(self.body, tools=[dict(type='function', function=dict(name=n))
                                            for n in runner.worker_tools(client)])
            for change in (dict(usage={}), dict(model='other'), dict(usage=dict(self.reply['usage'], total_tokens=0)),
                           dict(usage=dict(self.reply['usage'], total_tokens='private')),
                           dict(usage=dict(self.reply['usage'], prompt_cache_hit_tokens=20))):
                responses = iter([self.reply, dict(self.reply, **change)])
                meter = runner.Meter(lambda _: (200, json.dumps(next(responses)).encode()), client)
                self.assertIsNotNone(meter.request(packet))
                self.assertIsNone(meter.request(packet))
                self.assertIsNone(meter.request(packet))
                self.assertEqual((len(meter.events), meter.stop), (2, 'invalid_metering'))
                row = dict(task=task, sample=sample, client=client, study=study, checksum=runner.TASKS[task],
                           error=None, events=meter.events, reward=0, stop=meter.stop)
                self.assertNotIn('private', json.dumps(meter.events))
                self.assertFalse(runner.finished(row))
                slot = report.inventory(study, [row])[0]
                self.assertEqual((slot['state'], slot['http_attempts'], slot['priced_responses']),
                                 ('interrupted', 2, 1))
                with self.assertRaises(ValueError):
                    report.inventory(study, [dict(row, events=meter.events[:1])])

    def test_unusable_http_200_attempts_are_accounted_but_never_ranked(self):
        task = next(iter(runner.TASKS))
        sample, client = next(iter(runner.schedule(task, 'output')))
        packet = dict(self.body, tools=[dict(type='function', function=dict(name=n))
                                        for n in runner.worker_tools(client)])
        valid = json.dumps(self.reply).encode()
        for body, reason, priced in (
                (valid.replace(b'"total_tokens": 310', b'"total_tokens":310,"total_tokens":310'), 'invalid_response', 0),
                (valid.replace(b'"choices":', b'"choices":[],"choices":'), 'invalid_response', 1),
                (b'{' * (runner.LIMIT + 1), 'response_capacity', 0)):
            meter = runner.Meter(lambda _: (200, body), client)
            self.assertIsNone(meter.request(packet))
            self.assertIsNone(meter.request(packet))
            self.assertEqual(meter.stop, reason)
            row = dict(task=task, sample=sample, client=client, study='output', checksum=runner.TASKS[task],
                       error=None, events=meter.events, reward=1, stop=reason)
            slot = report.inventory('output', [row])[0]
            self.assertEqual((slot['state'], slot['http_attempts'], slot['priced_responses']),
                             ('interrupted', 1, priced))
            self.assertEqual(slot['known_cny'] is None, not priced)
            with self.assertRaises(ValueError):
                report.trial(row)
            with self.assertRaises(ValueError):
                report.inventory('output', [dict(row, events=[dict(meter.events[0], status=500)])])
            if reason == 'response_capacity':
                for field in ('total', 'model', 'tools'):
                    with self.assertRaises(ValueError):
                        report.inventory('output', [dict(row, events=[dict(meter.events[0], **{field: 1})])])


class TestReport(unittest.TestCase):
    def test_live_log_read_is_not_a_second_exit(self):
        event = dict(tools=['apply_edits', 'bash', 'read_job'], call_groups=[1, 2, 3], repeated=0)
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-long', tool_contract='bash', events=[event], observations=3, truncated=1,
                   process_streams=[[1, 'gap', 'clear']], nonzero=1, denied=0,
                   tool_errors=1, outcomes=['replaced', 'exit_nonzero', 'ok'])
        report.activity_metrics(row)
        for changes in (dict(tool_contract='unknown'), dict(nonzero=2),
                        dict(process_streams=[[2, 'prefix', 'clear']]),
                        dict(events=[dict(event, tools=['apply_edits', 'run_process', 'read_job'])])):
            with self.assertRaises(ValueError):
                report.activity_metrics(dict(row, **changes))
        del row['tool_contract']
        with self.assertRaises(ValueError):
            report.activity_metrics(row)

    def test_truncated_streams_belong_to_actual_processes(self):
        event = dict(tools=['read_file', 'run_process', 'run_process'], call_groups=[1, 2, 3], repeated=0)
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-long', events=[event], observations=3, truncated=2, nonzero=1, denied=0,
                   tool_errors=1, outcomes=['ok', 'ok', 'exit_nonzero'])
        report.activity_metrics(row)  # Old rows cannot recover the stream split.
        good = [[1, 'prefix', 'clear'], [2, 'adjacent', 'gap']]
        report.activity_metrics(dict(row, process_streams=good))
        for bad in (None, {}, good[:1], good[::-1], [good[0]]*2, [good[0]+['text'], good[1]],
                    [good[0], [2, 'prefix', 'gap']],
                    *([[i, a, b], good[1]] for i, a, b in (
                        (0, 'prefix', 'clear'), (True, 'prefix', 'clear'), (-1, 'prefix', 'clear'),
                        (3, 'prefix', 'clear'), (1, 'clear', 'clear'), (1, 'private', 'clear'),
                        (1, 'clear', {}), (1, 'adjacent', 'clear'), (1, 'clear', 'gap')))):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'process streams'):
                report.activity_metrics(dict(row, process_streams=bad))
        rejected = dict(row, outcomes=['ok', 'invalid', 'exit_nonzero'], invalid=1, tool_errors=2,
                        truncated=1, process_streams=[good[0]])
        with self.assertRaisesRegex(ValueError, 'process streams'):
            report.activity_metrics(rejected)
        self.assertFalse(runner.valid_process_streams(dict(row, truncated=True), [good[0]]))
        self.assertFalse(runner.valid_process_streams(dict(row, outcomes=['ok', 'ok', 'error']), good))

    def test_pre_fork_diagnostics_do_not_imply_a_launch_attempt(self):
        event = dict(tools=['run_process'], call_groups=[1], repeated=0)
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-output-16384', events=[event], observations=1, denied=0,
                   tool_errors=1, outcomes=['cwd_unavailable'], not_started=1)
        for field in ('launch', 'nonzero', 'truncated', 'timeouts', 'signals', 'incomplete'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.activity_metrics(dict(row, **{field: 1}))
        # An unsuccessful fork reports errno. An exec failure can report it
        # after fork. An opaque error alone cannot distinguish those cases.
        unknown = dict(row, launch=1, outcomes=['error'])
        for not_started in (0, 1):
            sample = dict(unknown, not_started=not_started)
            self.assertEqual(report.activity_metrics(sample)['returned_after'], 0)
            for field in ('nonzero', 'truncated'):
                with self.subTest(field=field, not_started=not_started), self.assertRaises(ValueError):
                    report.activity_metrics(dict(sample, **{field: 1}))
        with self.assertRaises(ValueError):
            report.activity_metrics(dict(unknown, timeouts=1))
        report.activity_metrics(dict(unknown, not_started=0, timeouts=1))
        timed_out = dict(row, not_started=0, timeouts=1, nonzero=1, truncated=1, outcomes=['error'])
        self.assertEqual(report.activity_metrics(timed_out)['returned_after'], 0)
        with self.assertRaises(ValueError):
            report.activity_metrics(dict(timed_out, signals=1))

    def test_published_tables_precede_directory_diagnostics(self):
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-output-16384', observations=1, denied=0, tool_errors=1,
                   events=[dict(tools=['read_file'], call_groups=[1], repeated=0)])
        old = report.activity_metrics(dict(row, outcomes=['read_open']))
        new = report.activity_metrics(dict(row, outcomes=['read_directory']))
        self.assertEqual((new['read_failures'], new['read_directory'], new['read_open']), (1, 1, 0))
        self.assertNotIn('read_directory', report.csv_fields([old], 'output'))
        self.assertIn('read_directory', report.csv_fields([old, new], 'output'))

    def test_pre_fork_errors_are_not_command_returns(self):
        event = dict(tools=['write_file', 'run_process'], call_groups=[1, 2], repeated=0)
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-output-16384', events=[event], observations=2, denied=0,
                   tool_errors=1, not_started=1)
        for reason in ('cwd_unavailable', 'process_setup', 'error'):
            trial = dict(row, outcomes=['replaced', reason])
            self.assertEqual(report.activity_metrics(trial)['returned_after'], 0)
            if reason != 'error':
                with self.assertRaises(ValueError):
                    report.activity_metrics(dict(trial, not_started=0))
        with self.assertRaises(ValueError):
            report.activity_metrics(dict(row, outcomes=['cwd_unavailable', 'ok']))
        with self.assertRaises(ValueError):
            report.activity_metrics(dict(row, outcomes=['replaced', 'exit_nonzero']))

    def test_actions_are_correlated_in_publication_order_including_partial_batches(self):
        # The first rerun is in the same batch as a replacement. A new,
        # unverified replacement and a final *proposed* command follow it.
        events = [dict(tools=['read_file', 'run_process'], call_groups=[1, 2], repeated=0),
                  dict(tools=['read_file', 'edit_file', 'run_process'], call_groups=[3, 4, 2], repeated=1),
                  dict(tools=['write_file', 'run_process'], call_groups=[5, 2], repeated=1)]
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-output-16384', events=events, observations=6, denied=0, tool_errors=3, nonzero=1,
                   outcomes=['read_offset', 'exit_nonzero', 'ok', 'replaced', 'ok', 'replaced_error'])
        stats = report.activity_metrics(row)
        self.assertEqual((stats['read_offset'], stats['read_failures'], stats['read_again']), (1, 1, 1))
        self.assertEqual((stats['replacements'], stats['first_replacement'], stats['last_replacement']), (2, 2, 3))
        self.assertEqual((stats['returned_after'], stats['rerun_after']), (0, 0))
        row.update(observations=7, outcomes=[*row['outcomes'], 'ok'])
        stats = report.activity_metrics(row)
        self.assertEqual((stats['returned_after'], stats['rerun_after'], stats['rerun_ok']), (1, 1, 1))
        for bad in (dict(observations=6), dict(tool_errors=2), dict(invalid=1),
                    dict(outcomes=['replaced_error', *row['outcomes'][1:]]),
                    dict(outcomes=['secret', *row['outcomes'][1:]]),
                    dict(events=[*events[:-1], dict(events[-1], call_groups=[5, 1])]),
                    dict(events=[dict(events[0], call_groups=[True, 2]), *events[1:]]),
                    dict(events=[*events[:-1], dict(events[-1], repeated=0)])):
            with self.assertRaises(ValueError):
                report.activity_metrics(dict(row, **bad))

    def test_followups_must_be_executed_and_declared_by_the_arm(self):
        events = [dict(tools=['read_file'], call_groups=[1], repeated=0),
                  dict(tools=['run_process', 'read_file', 'find_paths'], call_groups=[2, 3, 4], repeated=0)]
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        row.update(client='mu-search-on', events=events, observations=4, invalid=1, denied=1, tool_errors=2,
                   outcomes=['read_offset', 'invalid', 'denied', 'ok'])
        stats = report.activity_metrics(row)
        self.assertEqual((stats['process_next'], stats['read_again'], stats['discovery']), (0, 0, 1))
        for client in ('mu-search-off', 'mu-head-1024', 'mu-output-32768'):
            with self.assertRaises(ValueError):
                report.activity_metrics(dict(row, client=client))
            rejected = dict(row, client=client, invalid=2, tool_errors=3, outcomes=[*row['outcomes'][:-1], 'invalid'])
            self.assertEqual(report.activity_metrics(rejected)['discovery'], 0)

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
        for code in ('history', 'action_limit', 'request_capacity', 'wire_capacity', 'output_capacity'):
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

    def test_verified_flash_peak_windows(self):
        def price(day, hour, minute):
            dt = datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)
            return report.amount(dict(utc=int(dt.timestamp()), input=1000, hit=500, miss=500, output=2000))

        for hour, minute, rate in ((0, 59, 1), (1, 0, 2), (3, 59, 2), (4, 0, 1),
                                   (5, 59, 1), (6, 0, 2), (9, 59, 2), (10, 0, 1)):
            with self.subTest(hour=hour, minute=minute):
                self.assertAlmostEqual(price(14, hour, minute), 0.00851 * rate)
        self.assertAlmostEqual(price(13, 6, 0), 0.00851)
        self.assertAlmostEqual(price(15, 6, 0), 0.01702)
        self.assertAlmostEqual(price(21, 9, 59), 0.01702)
        self.assertAlmostEqual(price(21, 10, 0), 0.00851)
        with self.assertRaisesRegex(ValueError, 'holidays'):
            price(16, 6, 0)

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
