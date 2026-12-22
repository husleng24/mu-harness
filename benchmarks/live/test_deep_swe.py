"""Exercise the long-task spending gates without network access or API keys."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

import deep_swe
import report
import runner


class Delivery(unittest.TestCase):
    def test_snapshot_neither_commits_nor_discloses_paths(self):
        script = Path(__file__).resolve().parents[1] / 'harbor' / 'delivery.sh'
        with tempfile.TemporaryDirectory() as work:
            def git(*args):
                return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
                                                *args], cwd=work).strip().decode()

            def state():
                index = Path(work, '.git/index')
                return git('rev-parse', 'HEAD'), index.read_bytes() if index.exists() else None

            def check(expected, tracked=None):
                before = state()
                self.assertEqual(subprocess.check_output(['bash', script, base], cwd=work), expected + b'\n')
                self.assertEqual(subprocess.check_output(['bash', script, base, 'tracked'], cwd=work),
                                 (tracked or expected) + b'\n')
                self.assertEqual(state(), before)

            git('init', '-q')
            git('commit', '--allow-empty', '-qm', 'base')
            base = git('rev-parse', '--short', 'HEAD')
            # An empty commit differs in identity but supplies no patch.
            git('commit', '--allow-empty', '-qm', 'empty')
            check(b'clean')
            item = Path(work, 'private path')
            item.write_text('first')
            check(b'pending', b'clean')
            git('add', '--', item.name)
            check(b'pending')
            git('commit', '-qm', 'change')
            check(b'committed')
            item.write_text('second')
            check(b'both')
            item.write_text('first')
            Path(work, 'untracked file').write_text('private')
            check(b'both', b'committed')
            failed = subprocess.run(['bash', script, 'bad-revision'], cwd=work, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(failed.stdout, b'')


class LongTrial(unittest.TestCase):
    def setUp(self):
        self.task = next(iter(runner.DEEP_SWE))
        self.tools = [dict(type='function', function=dict(name=n)) for n in
                      ('read_file', 'write_file', 'apply_edits', 'bash', 'read_job', 'find_paths', 'search_text')]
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

    def test_worker_receipts_are_independent_of_rebuilt_message_count(self):
        # Two tools per batch. The summary and retained groups appear in a
        # user message, so only the native suffix contributes tool messages.
        for history, native in [('decision', [0, 2, 4]+[0]*15),
                                ('checkpoint', [0, 2, 4, 6, 8, 10, 12, 14, 16, 0, 2, 4, 6, 8, 10, 12, 0, 2])]:
            events = [dict(tools=['read_file', 'run_process'], model='deepseek-flash', repeated=0,
                           finish='tool_calls', observations=n, elapsed_ms=1, request_bytes=70) for n in native]
            row = dict(events=events, client='mu-long', history=history, observations=36)
            self.assertEqual(report.accepted_calls(row, False), 36)
            for i in (0, 3, 9, 16):
                with self.subTest(history=history, i=i), self.assertRaises(ValueError):
                    bad = events.copy()
                    bad[i] = dict(events[i], observations=native[i]+1)
                    report.accepted_calls(dict(row, events=bad), False)
            with self.assertRaises(ValueError):
                report.accepted_calls(dict(row, client='mu'), False)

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

    def test_shared_spending_bound_counts_the_last_response_once(self):
        self.send.return_value = self.response(0, 100000, 0)
        meter = runner.Meter(self.send, 'mu-long', prior_units=5980000001)
        self.assertIsNotNone(meter.request(self.packet))
        self.assertEqual(runner.peak_units(meter.events), 20000000)
        for _ in range(2):
            self.assertIsNone(meter.request(self.packet))
        self.assertEqual((meter.stop, self.send.call_count), ('cost_budget', 1))
        result = dict(events=meter.events, stop=meter.stop, error=None)
        self.assertTrue(deep_swe.completed(result, prior_units=meter.prior_units))
        self.assertFalse(deep_swe.completed(result))
        self.assertFalse(deep_swe.completed(dict(result, events=2*meter.events), prior_units=meter.prior_units))
        for prior in (6000000000, 6000000001):
            self.assertIsNone(runner.Meter(self.send, 'mu-long', prior_units=prior).request(self.packet))
        self.assertEqual(self.send.call_count, 1)
        for prior in (-1, 0.5, None, True):
            with self.assertRaises(ValueError):
                runner.Meter(self.send, 'mu-long', prior_units=prior)

    def test_observations_are_bound_to_the_dispatch_that_follows(self):
        events = [{}, {}, {}, {}]
        meta = dict(tracked_before=['clean', 'pending', 'committed', 'both'],
                    tracked_final='committed', delivery='both')
        row = dict(events=events, error=None)
        runner.record_long_trace(row, meta)
        self.assertEqual([event['tracked_before'] for event in events], meta['tracked_before'])
        self.assertEqual((row['tracked_final'], row['delivery']), ('committed', 'both'))
        for invalid in (['clean'], ['clean']*5, ['clean', 'pending', 'private', 'committed'], {}, None):
            trial = dict(events=[{} for _ in events], error=None)
            runner.record_long_trace(trial, dict(meta, tracked_before=invalid, delivery='private'))
            self.assertEqual(trial['error'], 'InvalidCheckoutTrace')
            self.assertNotIn('private', json.dumps(trial))
        # The final unsent request probes the worktree but incurs no usage.
        trial = dict(events=[{} for _ in events], error=None, stop='cost_budget')
        runner.record_long_trace(trial, dict(meta, tracked_before=meta['tracked_before']+['both']))
        self.assertIsNone(trial['error'])
        self.assertEqual(len(trial['events']), 4)

    def test_no_unapproved_configuration(self):
        self.assertEqual(runner.worker_command('mu-long', 'decision'), runner.worker_command('mu-long'))
        self.assertEqual(runner.worker_command('mu-long', 'checkpoint'), ('mu-worker', ['--checkpoint']))
        for client, profile in (('mu-long', 'native'), ('mu', 'checkpoint'), ('mu-long', '')):
            with self.assertRaises(ValueError):
                runner.worker_command(client, profile)
        for change in (dict(stream=True), dict(max_tokens=32768), dict(model='other'),
                       dict(reasoning_effort='max'), dict(tools=self.tools[::-1])):
            meter = runner.Meter(self.send, 'mu-long')
            self.assertIsNone(meter.request(dict(self.packet, **change)))
            self.assertEqual(meter.stop, 'bad_request')
        self.send.assert_not_called()

    def test_only_measured_index_overflow_can_specialize_a_resource_failure(self):
        meta = dict(tracked_before=['clean'], tracked_final='clean', delivery='clean',
                    session_error=1, host_error=7, finish=-1)
        for rejected in (None, 65537):
            row = dict(events=[{}], client='mu-long', error=None, stop='host', session_error=1)
            runner.record_long_trace(row, meta if rejected is None else dict(meta, rejected_index_bytes=rejected))
            self.assertIsNone(row['error'])
            self.assertEqual(report.stop_cause(row), 'decision_index' if rejected else 'session_resource')
            self.assertEqual(row.get('rejected_index_bytes'), rejected)
        for change in (dict(rejected_index_bytes='private'), dict(rejected_index_bytes=65536),
                       dict(session_error=0), dict(host_error=2), dict(finish=0)):
            row = dict(events=[{}], error=None, stop='host')
            runner.record_long_trace(row, dict(meta, rejected_index_bytes=65537) | change)
            self.assertEqual(row['error'], 'InvalidIndexMeasurement')
            self.assertNotIn('rejected_index_bytes', row)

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

    def test_one_shot_ref_and_actor(self):
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', GITHUB_ACTOR='husleng24',
                   GITHUB_EVENT_NAME='push', GITHUB_REPOSITORY=deep_swe.REPOSITORY, GITHUB_REF=deep_swe.REF)
        event = dict(created=True, ref=deep_swe.REF)
        self.assertTrue(deep_swe.permitted(env, event))
        for key in env:
            self.assertFalse(deep_swe.permitted(dict(env, **{key: 'other'}), event))
        self.assertFalse(deep_swe.permitted(env, dict(event, created=False)))
        self.assertFalse(deep_swe.permitted(env, dict(event, ref='refs/heads/bench/long-tasks-01')))

    def test_failed_baseline_blocks_paid_trial(self):
        checksum, new, existing = runner.DEEP_SWE[self.task]
        rows = [dict(valid=True, checksum=checksum, agent=name, task='datacurve/' + self.task,
                     rewards=dict(reward=i, f2p_total=new, f2p_passed=i * new,
                                  p2p_total=existing, p2p_passed=existing))
                for i, name in enumerate(('nop', 'oracle'))]
        deep_swe.verify_controls(self.task, rows)
        rows[0]['rewards']['p2p_passed'] -= 1
        with self.assertRaises(ValueError):
            deep_swe.verify_controls(self.task, rows)

    def test_valid_zero_and_service_failure(self):
        self.meter.request(self.packet)
        row = dict(reward=0, stop='complete', events=self.meter.events, client='mu-long',
                   error=None, chat_error='none', dispatches=1, dispatch_limit=256, steps=1)
        self.assertTrue(deep_swe.completed(row))
        self.assertEqual(runner.peak_cny(row['events']), 0.000158)
        self.assertFalse(deep_swe.completed(dict(row, stop='http_503')))
        self.assertFalse(deep_swe.completed(dict(row, error='UnexpectedVerifier')))
        self.assertFalse(deep_swe.completed(dict(row, dispatches=2)))
        self.assertFalse(deep_swe.completed(dict(row, steps=769)))
        self.assertFalse(deep_swe.completed(dict(row, stop='model', chat_error='arguments')))
