"""Exercise the long-task spending gates without network access or API keys."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

import long_report
import long_trials
import report
import runner


class Argv(unittest.TestCase):
    def test_short_argv_requires_the_original_file_contents_before_execution(self):
        from argv_probe import check_sources
        original = {'a.sh': 'printf "%s" "π"\n', 'b.sh': 'printf ok'}

        def read(path, **changes):
            text = original[path]
            output = dict(path=path, offset=0, more=False, bytes=len(text.encode()), content=text)
            return dict(kind='observation', status='ok', output=json.dumps(dict(output, **changes)))

        for projected in (True, False):
            def packet(rows):
                if projected:
                    return [dict(role='user', content=json.dumps(dict(records=rows)))]
                return [dict(role='tool', content=json.dumps(row)) for row in rows]

            first, second = map(read, original)
            check_sources(packet([first, second]), original)
            for bad in [read('a.sh', more=True), read('a.sh', offset=1), read('a.sh', bytes=1),
                        read('a.sh', offset=False),
                        read('a.sh', content=original['a.sh'].replace('\n', '\\n')),
                        dict(first, status='error'), second]:
                with self.assertRaises(ValueError):
                    check_sources(packet([bad, second]), original)
            with self.assertRaises(ValueError):
                check_sources(packet([second]), original)

    def test_unconfirmed_or_changed_script_never_gets_a_launch(self):
        from argv_probe import Command
        from check_worker import file_scripts
        source = 'printf "test"\n'
        commands = [Command(['bash', '-c', source], 'test')]
        for applied, content, mismatch in [(False, source, False), (True, source.rstrip(), False),
                                           (True, source, True), (True, source, False)]:
            seen = []

            def send(batch):
                call, = batch['tool_calls']
                data = call['function']
                seen.append(data['name'])
                args = json.loads(data['arguments'])
                if len(seen) == 1:
                    self.assertEqual(args, dict(path='case-0.sh', content=source, overwrite=False))
                    value = dict(applied=applied)
                elif len(seen) == 2:
                    self.assertEqual(args, dict(path='case-0.sh', offset=0, length=4096))
                    value = dict(path=args['path'], offset=0, more=False, bytes=len(content), content=content)
                else:
                    self.assertEqual(args, dict(cwd='.', argv=['bash', 'case-0.sh']))
                    value = dict(exit_code=0, stdout='test', stderr='', output_incomplete=False,
                                 stdout_truncated=False, stderr_truncated=False)
                result = dict(status='ok', output=json.dumps(value))
                call_id = 'old' if mismatch and len(seen) == 2 else call['id']
                return [batch, dict(role='tool', tool_call_id=call_id, content=json.dumps(result))]

            if applied and content == source and not mismatch:
                file_scripts(commands, send)
                self.assertEqual(seen, ['write_file', 'read_file', 'run_process'])
            else:
                with self.assertRaises(ValueError):
                    file_scripts(commands, send)
                self.assertEqual(seen, ['write_file', 'read_file'] if applied else ['write_file'])

    def test_worker_echo_must_bind_every_proposal_and_result_to_this_turn(self):
        from check_worker import batch, require_batch
        command = ('run_process', dict(argv=['bash', '-c', 'printf red\nprintf blue'], cwd='.'))
        sent = batch(1, command, command)
        calls = sent['tool_calls']
        native = [sent, *[dict(role='tool', tool_call_id=c['id']) for c in calls]]
        require_batch(native, sent, 4)
        changed = batch(1, command, command)
        changed['tool_calls'][0]['function']['arguments'] = json.dumps(
            dict(argv=['bash', '-c', 'printf red\nprintf blue\n'], cwd='.'))
        for bad in [[sent, native[2], native[1]], [changed, *native[1:]]]:
            with self.assertRaises(ValueError):
                require_batch(bad, sent, 4)
        records = [dict(kind='decision', request=4)]
        records += [dict(kind='proposal_not_authorization', request=4, action=i, **call['function'])
                    for i, call in enumerate(calls, 1)]
        records += [dict(kind='observation', model_request=4, request=4+i, action=i) for i in (1, 2)]

        def projected(rows):
            return [dict(role='user', content=json.dumps(dict(records=rows)))]

        require_batch(projected(records), sent, 4)
        for index, delta in [(0, dict(request=1)), (1, dict(arguments='{}')), (2, dict(action=1)),
                             (3, dict(model_request=1)), (3, dict(request=7)), (4, dict(action=1)),
                             (0, dict(request=4.0)), (1, dict(request=4.0)), (1, dict(action=True)),
                             (3, dict(model_request=4.0)), (3, dict(request=5.0)), (3, dict(action=True))]:
            rows = list(records)
            rows[index] = dict(rows[index], **delta)
            with self.assertRaises(ValueError):
                require_batch(projected(rows), sent, 4)

    def test_packet_deadline_includes_the_unterminated_tail_and_newline_cost(self):
        import socket
        import time
        from check_worker import read_packet
        writer, reader = socket.socketpair()
        with writer, reader, reader.makefile('rb') as stream:
            writer.sendall(b'123\n')
            self.assertEqual(read_packet(stream, time.monotonic()+1, 4), 123)
            writer.sendall(b'1234\n')
            with self.assertRaises(ValueError):
                read_packet(stream, time.monotonic()+1, 4)
        writer, reader = socket.socketpair()
        with writer, reader, reader.makefile('rb') as stream:
            writer.sendall(b'{')
            with self.assertRaises(TimeoutError):
                read_packet(stream, time.monotonic()+0.02, 4)

    def test_multiline_control_and_example_differ_in_one_schema_field(self):
        from argv_probe import SCRIPT_SETS, examples
        from tool_hints import HINTS
        frozen = {'bash': 'fb8d17ff949750346fc28aa6d0abe2c4fea0c984e26ae72ccecb483873f567e6',
                  'holdout': '442a06f7567ad58653dfece6711e0b22b837cc834abece577483b8814df9c9c8'}
        self.assertEqual(set(SCRIPT_SETS), set(frozen))
        for group, digest in frozen.items():
            items = [[label, task, cmd] for _, label, task, (cmd,), _ in examples(None, group)]
            raw = json.dumps(items, separators=(',', ':')).encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
        fixtures = [item for group in SCRIPT_SETS for item in examples(None, group)]
        self.assertEqual(len({name for _, name, *_ in fixtures}), 16)
        self.assertEqual(len({task for _, _, task, *_ in fixtures}), 16)
        self.assertTrue(all(len(cases) == 8 for cases in SCRIPT_SETS.values()))
        for _, _, task, (command,), add_example in fixtures:
            self.assertEqual(command.argv[:2], ['bash', '-c'])
            script = command.argv[2]
            self.assertIn('\n', script)
            self.assertIn('<script>' + script + '</script>', task)
            run = subprocess.run(command.argv, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
                                 capture_output=True, timeout=5, check=True)
            self.assertEqual((run.stdout, run.stderr), (command.stdout.encode(), b''))
            argv = dict(description=HINTS['mu-check']['run_process']['argv'])
            parameters = dict(properties=dict(argv=argv))
            packet = dict(tools=[dict(function=dict(name='run_process', parameters=parameters))])
            control = json.dumps(packet)
            add_example(packet)
            example, = argv.pop('examples')
            self.assertNotEqual(command.argv, example)
            self.assertEqual(example[:2], ['bash', '-c'])
            self.assertEqual(json.dumps(packet), control)

    def test_script_is_one_exact_argument_and_stdout_is_independent(self):
        from argv_probe import Command, check_outputs, matches
        body = 'x=\'a"b\'\nprintf "%s\\n" "$x"'
        command = Command(['sh', '-c', body], 'a"b\n')

        def proposed(*argv):
            return [dict(type='function', function=dict(name='run_process',
                         arguments=json.dumps(dict(cwd='.', argv=argv))))]

        calls = proposed('sh', '-c', body)
        self.assertTrue(matches(calls, [command]))
        for changed in [proposed('sh', '-c', body.replace('\n', '\\n')),
                        proposed('sh', '-c', *body.splitlines()), proposed('bash', '-c', body)]:
            self.assertFalse(matches(changed, [command]))
        result = dict(exit_code=0, stdout='a"b\n', stderr='', stdout_truncated=False,
                      stderr_truncated=False, output_incomplete=False)

        def messages(**changes):
            item = dict(status='ok', output=json.dumps(dict(result, **changes)))
            return [dict(role='tool', content=json.dumps(item))]

        check_outputs(messages(), [command])
        for changed in [messages(stdout='a"b\\n'), messages(stderr='extra'), messages(stdout_truncated=True)]:
            with self.assertRaises(ValueError):
                check_outputs(changed, [command])
        # The process wire distinguishes literal "\xHH" from the UTF-8 bytes it could denote.
        text = 'π\\xcf\t\r\n\x01\x7f'
        command = Command(['printf', '%s', text], text)
        encoded = '\\xcf\\x80\\\\xcf\t\r\n\\x01\\x7f'
        check_outputs(messages(stdout=encoded), [command])
        for wrong in (command.stdout, encoded.upper(), encoded.replace('\\\\xcf', '\\xcf')):
            with self.assertRaises(ValueError):
                check_outputs(messages(stdout=wrong), [command])

    def test_rejected_script_diagnosis_is_bounded_and_never_changes_eligibility(self):
        from argv_probe import Command, matches, script_difference
        script = 'v="secret"\nprintf "%s" "$v"'
        command = Command(['bash', '-c', script], 'secret')
        for changed, reason in [(script.replace('"', '\\"'), 'backslashes'), (script.replace('"', "'"), 'quotes'),
                                (script + '\n', 'line_breaks'), (script + 'other', 'script'),
                                (script.replace('\n', r'\n'), 'script')]:
            args = dict(cwd='.', argv=['bash', '-c', changed])
            calls = [dict(type='function', function=dict(name='run_process', arguments=json.dumps(args)))]
            self.assertEqual(script_difference(calls, script), reason)
            self.assertFalse(matches(calls, [command]))
        self.assertEqual(script_difference([], script), 'call')
        args['cwd'] = 'secret'
        calls[0]['function']['arguments'] = json.dumps(args)
        self.assertEqual(script_difference(calls, script), 'envelope')

    def test_only_an_exact_ordered_prefix_is_forwarded(self):
        from argv_probe import matches, check_outputs, printf
        commands = [printf(('a',)), printf(('b',))]
        calls = [dict(type='function', function=dict(name='run_process',
                      arguments=json.dumps(dict(cwd='.', argv=['printf', '<%s>', value])))) for value in 'ab']
        self.assertTrue(matches(calls, commands))
        self.assertTrue(matches(calls[:1], commands))
        for batch in ([], calls[::-1], calls[:1] * 2, calls + calls):
            self.assertFalse(matches(batch, commands))

        def observation(value):
            output = dict(exit_code=0, stdout=f'<{value}>', stderr='', stdout_truncated=False,
                          stderr_truncated=False, output_incomplete=False)
            return dict(kind='observation', status='ok', output=json.dumps(output))

        records = [observation('a'), observation('b')]
        native = [dict(role='tool', content=json.dumps(r)) for r in records]
        projected = [dict(role='user', content=json.dumps(dict(records=records)))]
        for messages in (native, projected):
            check_outputs(messages, commands)
            with self.assertRaises(ValueError):
                check_outputs(messages, commands[::-1])

    def archive(self, run, cases):
        archive = Path(__file__).parents[1] / 'harbor/evidence' / f'{run}.jsonl.gz'
        with gzip.open(archive, 'rt') as log:
            rows = list(map(json.loads, log))
        self.assertEqual(len(rows), 2 * len(cases))
        for case in cases:
            plain, hint = sorted((r for r in rows if r['case'] == case), key=lambda r: r['hint'])
            self.assertFalse(plain['hint'])
            self.assertTrue(hint['hint'])
            self.assertEqual(plain['base'], hint['base'])
            self.assertNotEqual(plain['prompt'], hint['prompt'])
            for r in (plain, hint):
                self.assertEqual(r['model'], 'Qwen3-4B-Q4_K_M')
        return rows

    def test_offline_pairs_bind_success_to_an_executed_command(self):
        from argv_probe import CASES
        rows = self.archive(50343256740, CASES)
        for r in rows:
            self.assertEqual(r['executed'], int(r['exact']))
            if r['case'] == 'backslashes':
                self.assertEqual((r['stop'], r['issue'], r['executed']), ('invalid_response', 'json_syntax', 0))
            else:
                self.assertEqual(r['calls'], ['run_process'])
        self.assertEqual([sum(r['executed'] for r in rows if r['hint'] == h) for h in (False, True)], [3, 5])

    def test_script_pairs_separate_decoding_matching_and_execution(self):
        from argv_probe import HOLDOUT, SCRIPTS
        rows = self.archive(50432756354, SCRIPTS)
        repeat = self.archive(50435207512, SCRIPTS | HOLDOUT)
        for row in rows + repeat:
            self.assertEqual(row['calls'], ['run_process'])
            self.assertEqual((row['executed'], row['exact']), (int(row['argv_match']), row['argv_match']))
        successes = {False: {'lines', 'json', 'heredoc'}, True: {'lines', 'json', 'heredoc', 'nested', 'path'}}
        for hint, cases in successes.items():
            self.assertEqual({r['case'] for r in rows if r['hint'] == hint and r['exact']}, cases)
        for row in repeat:
            self.assertEqual(row.get('difference'), None if row['exact'] else 'script')
        # Even greedy generation changed one answer on a different runner.
        changes = []
        for old, new in zip(rows, repeat[:len(rows)], strict=True):
            for field in ('case', 'hint', 'base', 'prompt', 'input'):
                self.assertEqual(old[field], new[field])
            if old['exact'] != new['exact']:
                changes.append((new['case'], new['hint'], new['exact']))
        self.assertEqual(changes, [('nested', True, False)])
        control = {r['case'] for r in repeat if r['case'] in HOLDOUT and r['exact'] and not r['hint']}
        variant = {r['case'] for r in repeat if r['case'] in HOLDOUT and r['exact'] and r['hint']}
        self.assertEqual(control, {'arithmetic', 'document', 'substitution'})
        self.assertEqual(variant - control, {'apostrophe', 'pipe'})
        self.assertEqual(control - variant, {'document'})

    def test_batch_limit_is_enforced_even_with_a_reminder(self):
        widths = {f'batch-{n}': n for n in (8, 9, 10)}
        for row in self.archive(50349243014, widths):
            turn, = row['turns']
            count = widths[row['case']]
            self.assertEqual(turn['prompt'], row['prompt'])
            self.assertEqual(turn['calls'], ['run_process'] * count)
            self.assertEqual((row['exact'], row['executed'], row['chat_error']),
                             (True, 8, 'none') if count == 8 else (False, 0, 'action_limit'))

    def test_only_the_exact_fixture_can_run(self):
        from argv_probe import matches, printf
        values = ('a"b\\c\nd', 'two,items')
        args = dict(cwd='.', argv=['printf', '<%s>', *values])

        def call(name, params):
            return dict(type='function', function=dict(name=name, arguments=json.dumps(params)))

        expected = call('run_process', args)
        self.assertTrue(matches([expected], [printf(values)]))
        for calls in ([], [expected, expected], [call('other', args)], [call('run_process', dict(args, cwd='..'))],
                      [call('run_process', dict(args, extra=1))],
                      [call('run_process', dict(args, argv=['printf', '<%s>', r'a"b\c\nd', values[1]]))]):
            self.assertFalse(matches(calls, [printf(values)]))


class Delivery(unittest.TestCase):
    def test_formal_run_matches_the_frozen_preflight_and_receipts(self):
        evidence = Path(__file__).parent / 'evidence'
        with gzip.open(evidence / '50333142293.jsonl.gz', 'rt') as log:
            before = list(map(json.loads, log))
        with gzip.open(evidence / '50338355473.jsonl.gz', 'rt') as log:
            after = list(map(json.loads, log))
        long_report.audit(before, preflight=True)
        rows = long_report.audit(after)
        self.assertEqual(before[0]['source'], '4af2ae05382bf9ea2fa1c6a7821cfd22397ded23')
        self.assertEqual(after[0]['source'], 'e90bcba95aa25bcc423d8e652daa7bf7535823a4')
        self.assertEqual(len(rows), 12)
        for probe, trial, row in zip(before, after, rows):
            self.assertEqual(probe['worker'], trial['worker'])
            self.assertEqual(probe['probe']['events'][0]['initial_sha256'],
                             trial['paid']['events'][0]['initial_sha256'])
            self.assertEqual(row['priced'], row['attempts'])
        self.assertEqual(sum(r['attempts'] for r in rows), 573)
        self.assertEqual(round(sum(r['known_cny'] for r in rows), 8), 4.81060676)
        self.assertEqual(round(sum(r['known_peak_cny'] for r in rows), 8), 9.62121352)
        self.assertEqual(sum(r['valid'] for r in rows), 5)
        self.assertCountEqual([r['client'] for r in rows if r['reward']], runner.LONG)
        self.assertTrue(all(r['task'] == 'portfolio-optimization' for r in rows if r['reward']))

    def test_audit_binds_every_pair_to_one_build_and_initial_request(self):
        with gzip.open(Path(__file__).parent / 'evidence/50333142293.jsonl.gz', 'rt') as log:
            records = list(map(json.loads, log))
        for bad in (records[1:], records[:1] + records[:-1], [dict(records[0], worker='0' * 64), *records[1:]]):
            with self.assertRaises(ValueError):
                long_report.audit(bad, preflight=True)
        # A single position can be internally consistent yet differ from
        # the other arm. Change both copies to reach the cross-pair check.
        records[1]['probe']['events'][0]['initial_sha256'] = '1' * 64
        records[1]['synthetic'][1]['initial_sha256'] = '1' * 64
        with self.assertRaisesRegex(ValueError, 'different initial requests'):
            long_report.audit(records, preflight=True)

    def test_snapshot_neither_commits_nor_discloses_paths(self):
        script = Path(__file__).resolve().parents[1] / 'harbor' / 'delivery.sh'
        with tempfile.TemporaryDirectory() as work:
            def git(*args):
                return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
                                                *args], cwd=work).strip().decode()

            def state():
                index = Path(work, '.git/index')
                return git('rev-parse', 'HEAD'), index.read_bytes() if index.exists() else None

            def check(expected):
                before = state()
                self.assertEqual(subprocess.check_output(['bash', script, base], cwd=work), expected + b'\n')
                self.assertEqual(state(), before)

            git('init', '-q')
            git('commit', '--allow-empty', '-qm', 'base')
            base = git('rev-parse', '--short', 'HEAD')
            # An empty commit differs in identity but supplies no patch.
            git('commit', '--allow-empty', '-qm', 'empty')
            check(b'clean')
            item = Path(work, 'private path')
            item.write_text('first')
            check(b'pending')
            git('add', '--', item.name)
            check(b'pending')
            git('commit', '-qm', 'change')
            check(b'committed')
            item.write_text('second')
            check(b'both')
            failed = subprocess.run(['bash', script, 'bad-revision'], cwd=work, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(failed.stdout, b'')


class LongTrial(unittest.TestCase):
    def setUp(self):
        self.task = next(iter(runner.DEEP_SWE))
        self.tools = [dict(type='function', function=dict(name=n)) for n in
                      ('read_file', 'write_file', 'edit_file', 'run_process', 'find_paths', 'search_text')]
        self.packet = dict(model='deepseek-ai/DeepSeek-V4.1-Flash', max_tokens=16384, stream=False,
                           messages=[dict(role='user', content='fixture')], reasoning_effort='high',
                           tools=self.tools, tool_choice='auto')
        self.send = Mock(return_value=self.response(50, 30, 12))
        self.meter = runner.Meter(self.send, 'mu-long')

    @staticmethod
    def response(hit, miss, output):
        usage = dict(prompt_tokens=hit + miss, completion_tokens=output,
                     prompt_cache_hit_tokens=hit, prompt_cache_miss_tokens=miss)
        reply = dict(model='deepseek-flash', usage=usage, choices=[dict(finish_reason='stop', message={})])
        return 200, json.dumps(reply).encode()

    def test_native_route_and_request_limit(self):
        for i in range(256):
            if i == 3:
                self.tools.append(dict(type='function', function=dict(name='read_evidence')))
            self.assertIsNotNone(self.meter.request(self.packet))
        actual = json.loads(self.send.call_args.args[0])
        self.assertEqual(actual, dict(self.packet, model='deepseek-flash'))
        self.assertIsNone(self.meter.request(self.packet))
        self.assertEqual((self.meter.stop, self.send.call_count), ('budget', 256))

    def test_synthetic_delivery_can_only_lower_the_long_trial_limits(self):
        for cap, stop in [(32, 'budget'), (256, 'cost_budget')]:
            self.send.reset_mock()
            self.send.return_value = self.response(0, 15000, 0)
            meter = runner.Meter(self.send, 'mu-checkpoint', request_cap=cap, peak_cap=1)
            expected = min(cap, 34)
            for _ in range(expected):
                self.assertIsNotNone(meter.request(self.packet))
            self.assertIsNone(meter.request(self.packet))
            self.assertIsNone(meter.request(self.packet))
            self.assertEqual((meter.stop, self.send.call_count), (stop, expected))
        for kw in (dict(request_cap=257), dict(peak_cap=11), dict(request_cap=0), dict(peak_cap=float('nan'))):
            with self.assertRaises(ValueError):
                runner.Meter(self.send, 'mu-checkpoint', **kw)

    def test_projected_history_is_not_lost_or_double_counted(self):
        for client, boundaries in [('mu-long', range(3, 18)), ('mu-checkpoint', (9, 16))]:
            events = []
            native = 0
            for turn in range(18):
                if turn in boundaries:
                    native = 0
                events.append(dict(model='deepseek-flash', finish='tool_calls', projected=turn in boundaries,
                                   observations=native, tools=['read_file'] * 2, repeated=0, elapsed_ms=0, request_bytes=1))
                native += 2
            row = dict(client=client, events=events, observations=36)
            self.assertEqual(report.accepted_calls(row, False), 36)
            events[2]['observations'] -= 1
            with self.assertRaises(ValueError):
                report.accepted_calls(row, False)
            events[2]['observations'] += 1
            events[boundaries[-1]]['projected'] = False
            with self.assertRaises(ValueError):
                report.accepted_calls(row, False)

    def test_peak_threshold_and_missing_usage(self):
        self.send.return_value = self.response(0, 100000, 0)
        for _ in range(50):
            self.assertIsNotNone(self.meter.request(self.packet))
        self.assertEqual(runner.peak_cny(self.meter.events), 10)
        self.assertIsNone(self.meter.request(self.packet))
        self.assertEqual((self.meter.stop, self.send.call_count), ('cost_budget', 50))
        meter = runner.Meter(self.send, 'mu-long')
        self.send.return_value = 200, b'{"model":"deepseek-flash"}'
        self.assertIsNone(meter.request(self.packet))
        self.assertIsNone(meter.request(self.packet))
        self.assertEqual((meter.stop, self.send.call_count), ('invalid_metering', 51))

    def test_rereads_use_only_published_successes_and_visible_groups(self):
        events = [dict(projected=t == 4) for t in range(1, 7)]
        actions = [(1, 'read_file', 1, 'ok'), (1, 'read_file', 1, 'ok'),
                   (1, 'read_file', 2, 'read_offset'), (2, 'read_file', 2, 'ok'),
                   (3, 'write_file', 3, 'denied'), (4, 'read_file', 1, 'ok'),
                   (4, 'run_process', 4, 'exit_nonzero'), (4, 'read_file', 2, 'ok'),
                   (5, 'edit_file', 5, 'replaced'), (6, 'read_file', 1, 'ok')]
        self.assertEqual(report.reread_metrics(events, actions),
                         dict(read_ok=6, rereads=3, rereads_in_window=2, rereads_without_write_or_process=1))

    def test_historical_reads_cannot_reapply_old_effects(self):
        row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
        events = [dict(tools=[tool], call_groups=[n], repeated=0, projected=n == 4)
                  for n, tool in enumerate(('write_file', 'read_file', 'read_file', 'read_evidence'), 1)]
        row.update(client='mu-long', events=events, observations=4, denied=0, tool_errors=0,
                   outcomes=['replaced', 'ok', 'ok', 'ok'])
        self.assertEqual(report.activity_metrics(row)['replacements'], 1)
        with self.assertRaisesRegex(ValueError, 'outcome'):
            report.activity_metrics(dict(row, outcomes=['replaced', 'ok', 'ok', 'replaced']))
        events[3]['projected'] = False
        with self.assertRaisesRegex(ValueError, 'undeclared'):
            report.activity_metrics(row)

    def test_six_pairs_share_the_transport_and_differ_only_in_memory(self):
        self.assertEqual(len(runner.TERMINAL_21), 3)
        self.assertEqual(len(runner.DEEP_SWE), 3)
        self.assertFalse(runner.TERMINAL_21.keys() & runner.DEEP_SWE.keys())
        self.assertEqual(runner.LONG, {'mu-long': '--long', 'mu-checkpoint': '--checkpoint'})
        jobs = long_trials.plan()
        self.assertEqual(len(jobs), 12)
        self.assertEqual({(job['task'], job['client']) for job in jobs},
                         {(t, c) for t in (*runner.TERMINAL_21, *runner.DEEP_SWE) for c in runner.LONG})
        self.assertEqual(sum(runner.request_limit(job['client']) for job in jobs), 3072)
        for client, profile in runner.LONG.items():
            self.assertEqual(runner.worker_command(client), ('mu-worker', [profile]))
            self.assertEqual(runner.worker_tools(client), runner.worker_tools('mu-long'))
            self.assertEqual((runner.request_limit(client), runner.output_limit(client)), (256, 16384))
            for terminal in (True, False):
                self.assertEqual(runner.instruction_suffix(client, terminal),
                                 runner.instruction_suffix('mu-long', terminal))
            self.assertNotIn('Git delivery', runner.instruction_suffix(client, True))
            meter = runner.Meter(self.send, client)
            self.assertIsNotNone(meter.request(self.packet))
            self.assertEqual(json.loads(self.send.call_args.args[0]), dict(self.packet, model='deepseek-flash'))
            self.assertFalse(meter.events[0]['projected'])
            self.send.return_value = self.response(0, 5_000_000, 0)
            self.assertIsNotNone(meter.request(self.packet))
            self.assertIsNone(meter.request(self.packet))
            self.assertEqual(meter.stop, 'cost_budget')
            self.send.return_value = self.response(50, 30, 12)

    def test_no_request_before_exact_task_binding(self):
        digest = hashlib.sha256(b'approved').hexdigest()
        log = io.StringIO()
        meter = runner.Meter(self.send, 'mu-long', initial=digest, ledger=log)
        self.assertIsNone(meter.request(self.packet))
        self.assertEqual((meter.events, meter.stop, log.getvalue()), ([], 'initial_mismatch', ''))
        self.send.assert_not_called()

    def test_attempts_survive_missing_worker_result_and_missing_receipt(self):
        self.meter.request(self.packet)
        event, = self.meter.events
        event['utc'] = 1797091200
        task = next(iter(runner.TERMINAL_21))
        ledger = [dict(attempt=1), dict(receipt=1, **event), dict(attempt=2)]
        record = dict(probe=dict(events=[event]), paid=None, ledger=ledger)
        result = long_report.inventory(task, 'mu-long', record)
        self.assertEqual((result['valid'], result['reward'], result['observations']), (False, None, None))
        self.assertEqual((result['attempts'], result['priced'], result['known_peak_cny']), (2, 1, 0.000158))
        for corrupted in (ledger[1:], ledger + [dict(receipt=1)], ledger[:2] * 2):
            with self.assertRaises(ValueError):
                long_report.receipts(corrupted, None)
        with self.assertRaises(ValueError):
            long_report.receipts(ledger, dict(events=[event]))
        with self.assertRaises(ValueError):
            long_report.receipts(ledger[:2], dict(events=[dict(event, input=10)]))

    def test_failed_session_before_host_start_has_no_requests_or_actions(self):
        with gzip.open(Path(__file__).parent / 'evidence/50333142293.jsonl.gz', 'rt') as log:
            probe = json.loads(next(log))['probe']
        detail = dict(stage='session_storage', limit_bytes=0, required_bytes=0)
        row = dict(probe, sample=1, valid=False, events=[], stop='host', session_error=1, finish=-1,
                   dispatches=0, observations=0, outcomes=[], resource=detail)
        row.update(dict.fromkeys(runner.DIAGNOSTICS, 0))
        record = dict(probe=probe, paid=row, ledger=[])
        result = long_report.inventory(row['task'], row['client'], record)
        self.assertEqual((result['resource_stage'], result['attempts'], result['steps'], result['executed'],
                          result['valid']), ('session_storage', 0, 0, 0, False))
        for change in (dict(cleanup_failed=1), dict(error='UnexpectedVerifier')):
            interrupted = long_report.inventory(row['task'], row['client'], dict(record, paid=dict(row, **change)))
            self.assertEqual((interrupted['resource_stage'], interrupted['attempts'], interrupted['valid']),
                             ('session_storage', 0, False))
        missing = dict(row)
        del missing['outcomes']
        with self.assertRaises(ValueError):
            long_report.inventory(row['task'], row['client'], dict(record, paid=missing))
        for change in (dict(last_request_id=1), dict(steps=1), dict(proposed=1), dict(dispatches=1),
                       dict(host_error=7), dict(finish=0), dict(outcomes=['ok']), dict(agent_ms=-1),
                       dict(resource=dict(detail, stage='describe'))):
            with self.assertRaises(ValueError):
                long_report.inventory(row['task'], row['client'], dict(record, paid=dict(row, **change)))

    def test_failed_session_can_publish_a_complete_prefix_without_becoming_valid(self):
        with gzip.open(Path(__file__).parent / 'evidence/50333142293.jsonl.gz', 'rt') as log:
            probe = json.loads(next(log))['probe']
        event = probe['events'][0]
        row = dict(probe, sample=1, events=[event], stop='host', session_error=1, host_error=7, finish=-1,
                   dispatches=1, valid=False, peak_cny=runner.peak_cny([event]))
        record = dict(probe=probe, paid=row, ledger=[dict(attempt=1), dict(receipt=1, **event)])
        result = long_report.inventory(row['task'], row['client'], record)
        self.assertEqual((result['valid'], result['stop'], result['steps'], result['executed']),
                         (False, 'session_resource', 3, 1))
        self.assertNotIn('resource_stage', result)
        detail = dict(stage='summary', limit_bytes=65536, required_bytes=65537)
        row['resource'] = detail
        result = long_report.inventory(row['task'], row['client'], record)
        self.assertEqual((result['resource_stage'], result['resource_limit_bytes'],
                          result['resource_required_bytes'], result['valid']), ('summary', 65536, 65537, False))
        startup = dict(stage='session_storage', limit_bytes=0, required_bytes=0)
        for change in (dict(cleanup_failed=1), dict(tool_cleanup=1), dict(observation_missing=1),
                       dict(error='UnexpectedVerifier')):
            forged = dict(row, resource=startup, **change)
            with self.assertRaises(ValueError):
                long_report.inventory(row['task'], row['client'], dict(record, paid=forged))
        for bad in (None, dict(detail, payload='hidden'), dict(detail, stage='hidden'),
                    startup,
                    dict(detail, required_bytes=65536), dict(detail, limit_bytes=True),
                    dict(detail, required_bytes=2**64), dict(detail, stage='json_workspace')):
            with self.assertRaises(ValueError):
                long_report.inventory(row['task'], row['client'], dict(record, paid=dict(row, resource=bad)))
        with self.assertRaises(ValueError):
            report.validate_worker(dict(probe, resource=detail))
        self.assertFalse(runner.finished(row))
        with self.assertRaises(ValueError):
            report.validate_candidate(row)
        for change in (dict(steps=2), dict(host_error=0), dict(finish=3), dict(outcomes=[]), dict(valid=True),
                       dict(stop='bridge', error='UnexpectedVerifier')):
            with self.assertRaises(ValueError):
                long_report.inventory(row['task'], row['client'], dict(record, paid=dict(row, **change)))

    def test_price_stop_keeps_score_and_cost_without_inventing_observations(self):
        task, digest = next(iter(runner.TERMINAL_21.items()))
        self.send.return_value = self.response(0, 5_000_000, 0)
        self.meter.request(self.packet)
        event, = self.meter.events
        event['utc'] = 1797091200
        ledger = [dict(attempt=1), dict(receipt=1, **event)]
        row = dict(task=task, client='mu-long', sample=1, checksum=digest, valid=True,
                   events=[event], reward=0, error=None, stop='cost_budget', peak_cny=10)
        record = dict(probe=dict(events=[event], checksum=digest), ledger=ledger, paid=row)
        result = long_report.inventory(task, 'mu-long', record)
        self.assertEqual((result['stop'], result['valid'], result['reward']), ('cost_budget', True, 0))
        self.assertEqual((result['known_cny'], result['observations'], result['replacements']), (5, None, None))
        extra = ledger + [dict(attempt=2), dict(receipt=2, **event)]
        with self.assertRaisesRegex(ValueError, 'continued'):
            long_report.inventory(task, 'mu-long', dict(record, paid=None, ledger=extra))
        with self.assertRaisesRegex(ValueError, 'prompt'):
            long_report.inventory(task, 'mu-long', dict(record, probe=dict(events=[dict(initial_sha256='other')])))

    def test_receipts_survive_transport_failure_without_retaining_content(self):
        log = io.StringIO()
        payload = json.dumps(self.meter.chat_request(self.packet), ensure_ascii=False).encode()

        def send(data):
            self.assertEqual(json.loads(log.getvalue().splitlines()[-1]), {'attempt': 1})
            return self.send(data)
        meter = runner.Meter(send, 'mu-long', initial=hashlib.sha256(payload).hexdigest(), ledger=log)
        self.assertIsNotNone(meter.request(self.packet))
        self.assertEqual(json.loads(log.getvalue().splitlines()[1]), {'receipt': 1, **meter.events[0]})
        meter.send = Mock(side_effect=TimeoutError)
        self.assertIsNone(meter.request(self.packet))
        records = [json.loads(line) for line in log.getvalue().splitlines()]
        self.assertEqual(records[2:], [{'attempt': 2}, {'receipt': 2, **meter.events[1]}])
        self.assertNotIn('fixture', log.getvalue())
        self.assertEqual(meter.stop, 'timeout')

    def test_terminal_controls_are_bound_to_the_exact_public_task(self):
        task, checksum = next(iter(runner.TERMINAL_21.items()))
        rows = [dict(valid=True, checksum=checksum, agent=name, task='terminal-bench/' + task,
                     rewards=dict(reward=i)) for i, name in enumerate(('nop', 'oracle'))]
        long_trials.verify_controls(task, rows)
        for wrong in (dict(valid=False), dict(checksum='other'), dict(task='datacurve/' + task),
                      dict(rewards=dict(reward=1)), dict(agent='oracle')):
            with self.assertRaises(ValueError):
                long_trials.verify_controls(task, [dict(rows[0], **wrong), rows[1]])
        with self.assertRaises(ValueError):
            long_trials.verify_controls(task, rows[::-1])

    def test_no_unapproved_configuration(self):
        for change in (dict(stream=True), dict(max_tokens=32768), dict(model='other'),
                       dict(reasoning_effort='max'), dict(tools=self.tools[::-1])):
            meter = runner.Meter(self.send, 'mu-long')
            self.assertIsNone(meter.request(dict(self.packet, **change)))
            self.assertEqual(meter.stop, 'bad_request')
        self.send.assert_not_called()

    def test_diagnose_first_bad_argument_without_changing_the_reply(self):
        self.tools.append(dict(type='function', function=dict(name='read_evidence')))
        status, body = self.response(50, 30, 12)
        reply = json.loads(body)
        calls = [dict(type='function', id=str(i), function=dict(name=name, arguments=arg))
                 for i, (name, arg) in enumerate([('read_file', '{}'), ('read_evidence', '["private-marker"]'),
                                                  ('run_process', '{')])]
        reply['choices'][0] = dict(finish_reason='tool_calls', message=dict(role='assistant', tool_calls=calls))
        self.send.return_value = status, json.dumps(reply).encode()
        self.assertEqual(json.loads(self.meter.request(self.packet)), reply)
        event, = self.meter.events
        self.assertEqual((event['argument_issue'], event['argument_index']), ('not_object', 1))
        self.assertNotIn('private-marker', json.dumps(event))
        self.send.assert_called_once()

        # A receipt can identify a proposal, even without a final worker
        # report. It cannot tell us that any of those actions ran.
        event['utc'] = 1797091200
        receipt = dict(receipt=1, **event)
        record = dict(probe=dict(events=[event]), ledger=[dict(attempt=1), receipt], paid=None)
        result = long_report.inventory(self.task, 'mu-long', record)
        self.assertEqual((result['last_argument_issue'], result['last_argument_index'], result['last_argument_tool']),
                         ('not_object', 1, 'read_evidence'))
        self.assertIsNone(result['executed'])
        for invalid in [dict(argument_index=i) for i in (-1, True, 3, None)] + [
                dict(argument_issue='private-marker'), dict(tools=['read_file', 'private-marker'])]:
            record['ledger'][1] = dict(receipt, **invalid)
            with self.assertRaisesRegex(ValueError, 'argument'):
                long_report.inventory(self.task, 'mu-long', record)

    def test_one_shot_ref_and_actor(self):
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', GITHUB_ACTOR='husleng24',
                   GITHUB_RUN_NUMBER='42', APPROVED_RUN_NUMBER='42',
                   GITHUB_EVENT_NAME='push', GITHUB_REPOSITORY=long_trials.REPOSITORY, GITHUB_REF=long_trials.REF)
        event = dict(created=True, ref=long_trials.REF)
        self.assertTrue(long_trials.permitted(env, event))
        self.assertFalse(long_trials.permitted({}, event))
        self.assertFalse(long_trials.permitted(dict(env, GITHUB_RUN_NUMBER='43'), event))
        for key in env:
            self.assertFalse(long_trials.permitted(dict(env, **{key: 'other'}), event))
        self.assertFalse(long_trials.permitted(env, dict(event, created=False)))
        self.assertFalse(long_trials.permitted(env, dict(event, ref='refs/heads/bench/long-tasks-01')))

    def test_failed_baseline_blocks_paid_trial(self):
        checksum, new, existing = runner.DEEP_SWE[self.task]
        rows = [dict(valid=True, checksum=checksum, agent=name, task='datacurve/' + self.task,
                     rewards=dict(reward=i, f2p_total=new, f2p_passed=i * new,
                                  p2p_total=existing, p2p_passed=existing))
                for i, name in enumerate(('nop', 'oracle'))]
        long_trials.verify_controls(self.task, rows)
        rows[0]['rewards']['p2p_passed'] -= 1
        with self.assertRaises(ValueError):
            long_trials.verify_controls(self.task, rows)

    def test_valid_zero_and_service_failure(self):
        self.meter.request(self.packet)
        row = dict(reward=0, stop='complete', events=self.meter.events, client='mu-long',
                   error=None, chat_error='none', dispatches=1, dispatch_limit=256, steps=1)
        self.assertTrue(long_trials.completed(row))
        self.assertEqual(runner.peak_cny(row['events']), 0.000158)
        self.assertFalse(long_trials.completed(dict(row, stop='http_503')))
        self.assertFalse(long_trials.completed(dict(row, error='UnexpectedVerifier')))
        self.assertFalse(long_trials.completed(dict(row, dispatches=2)))
        self.assertFalse(long_trials.completed(dict(row, steps=769)))
        self.assertFalse(long_trials.completed(dict(row, stop='model', chat_error='arguments')))
