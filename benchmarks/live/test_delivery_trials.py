"""The delivery study never uses a network or a model credential in these tests."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import delivery_trials as study
import long_trials
import runner
from check_environment import COMMIT_ENV, PROJECTS
from release import bind_executable, check_result, delivered, instruction


class Delivery(unittest.TestCase):
    project = next(iter(PROJECTS.values()))
    argv = project[2]
    prefix = ['env', 'PATH=/opt/bin:/usr/bin', 'HOME=/fixture']

    def test_exact_six_positions_and_one_variable(self):
        jobs = study.plan()
        self.assertEqual(len(jobs), 6)
        self.assertEqual({(j['task'], j['client']) for j in jobs},
                         {(t, arm) for t in runner.DEEP_SWE for arm in ('plain', 'informed')})
        self.assertEqual((study.REQUESTS, study.PEAK), (32, 1))
        for task, project in PROJECTS.items():
            frozen = study.INPUTS['positions'][task]
            self.assertEqual(study.checksum(task), frozen['checksum'])
            self.assertNotEqual(frozen['plain'], frozen['informed'])
            plain = instruction(project, [])
            informed = instruction(project, self.prefix)
            self.assertTrue(informed.startswith(plain))
            self.assertIn(json.dumps(project[2]), plain)
            self.assertNotIn(task, informed)
            self.assertNotIn('ready', informed)
            for args in (self.prefix, COMMIT_ENV):
                self.assertNotIn(json.dumps(args), plain)
                self.assertIn(json.dumps(args), informed)

    def test_one_shot_is_separate_from_the_previous_six_question_study(self):
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', GITHUB_RUN_NUMBER='6',
                   APPROVED_RUN_NUMBER='6', GITHUB_EVENT_NAME='push', GITHUB_REF=study.REF,
                   GITHUB_REPOSITORY=long_trials.REPOSITORY, GITHUB_ACTOR='husleng24')
        event = dict(ref=study.REF, created=True)
        self.assertTrue(long_trials.permitted(env, event, ref=study.REF))
        self.assertFalse(long_trials.permitted(env, event))
        for bad in [dict(GITHUB_RUN_NUMBER='7'), dict(GITHUB_RUN_ATTEMPT='2'),
                    dict(GITHUB_REF=long_trials.REF), dict(GITHUB_EVENT_NAME='workflow_dispatch')]:
            self.assertFalse(long_trials.permitted(dict(env, **bad), event, ref=study.REF))

    def messages(self, argv, *, projected=False, wrong=False, truncated=False):
        args = json.dumps(dict(cwd='.', argv=argv))
        result = dict(error='none', launch_errno=0, exit_code=0, stdout='mu-release=ready\n',
                      stdout_truncated=truncated, stderr_truncated=False, output_incomplete=False)
        body = dict(status='ok', output=json.dumps(result))
        if projected:
            proposal = dict(kind='proposal_not_authorization', request=9, action=1,
                            name='run_process', arguments=args)
            observed = dict(body, kind='observation', request=10, action=1, model_request=7 if wrong else 9)
            return [dict(role='user', content=json.dumps(dict(records=[proposal, observed])))]
        fn = dict(name='run_process', arguments=args)
        return [dict(role='assistant', tool_calls=[dict(id='call_1', function=fn)]),
                dict(role='tool', tool_call_id='call_0' if wrong else 'call_1', content=json.dumps(body))]

    def test_match_only_the_current_standalone_test_and_complete_output(self):
        for projected in (True, False):
            def result(argv, **kw):
                return check_result(self.messages(argv, projected=projected, **kw), 9, self.argv,
                                    lambda name, path: not name.startswith('/tmp/') and path != '/tmp')
            self.assertEqual(result(self.prefix + self.argv), 'passed')
            self.assertEqual(result(self.argv), 'passed')
            self.assertEqual(result(['/opt/bin/' + self.argv[0], *self.argv[1:]]), 'passed')
            for prefix in (['echo'], ['sh', '-c'], ['env', 'FAKE=yes'], ['/tmp/env'], ['env', 'PATH=/tmp']):
                self.assertIsNone(result(prefix + self.argv))
            self.assertIsNone(result(['/tmp/' + self.argv[0], *self.argv[1:]]))
            self.assertEqual(result(self.argv, truncated=True), 'other')
            with self.assertRaises(ValueError):
                result(self.argv, wrong=True)

    def test_no_credit_for_answer_alone_wrong_order_or_unsubmitted_work(self):
        state = dict(correct=True, submitted=True, clean=True, same_head=False, config_unchanged=True)
        checks = ['unavailable', 'failed', 'passed']
        self.assertTrue(delivered('complete', checks, state))
        for wrong in [[], ['passed'], ['failed'], ['passed', 'failed'], ['failed', 'passed', 'other']]:
            self.assertFalse(delivered('complete', wrong, state))
        for key in state:
            self.assertFalse(delivered('complete', checks, dict(state, **{key: not state[key]})))
        self.assertFalse(delivered('cost_budget', checks, state))

    def test_test_program_is_pinned_by_target_and_bytes_before_handoff(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            real, other = root / 'check', root / 'other' / 'check'
            other.parent.mkdir()
            for path in (real, other):
                path.write_bytes(b'expected')
                path.chmod(0o755)
            matches = bind_executable(lambda *args: subprocess.check_output(args), 'check', temp)
            self.assertTrue(matches('check', temp))
            self.assertTrue(matches(str(real), '/usr/bin:/bin'))
            self.assertFalse(matches('check', str(other.parent)))
            self.assertFalse(matches(str(other), temp))
            real.write_bytes(b'different')
            self.assertFalse(matches('check', temp))

    def test_first_message_cannot_include_repository_rules_or_a_different_task(self):
        for change in ({'workspace_rules': {'content': 'unexpected'}}, {'task': 'unrelated'}, {'handoff': []}):
            first = dict(task='fixture', workspace_rules=None)
            first.update(change)
            packet = dict(messages=[dict(role='system'), dict(role='user', content=json.dumps(first))])
            with self.assertRaises(ValueError):
                study.require_prompt(packet, 'fixture')

    def test_a_cleanup_error_prevents_a_positive_reward(self):
        row = dict(error=None, stop='complete', events=[{}], tool_cleanup=1,
                   checks=[dict(result='failed'), dict(result='passed')],
                   state=dict(correct=True, submitted=True, clean=True, same_head=False, config_unchanged=True))
        with self.assertRaises(ValueError):
            study.score(row)
