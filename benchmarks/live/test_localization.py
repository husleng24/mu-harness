"""Offline checks for paired repository localization. No image, key or model required."""
import copy
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import localization as study


class Location(unittest.TestCase):
    def test_only_the_configured_file_affects_the_public_test(self):
        for channel, active, other in [('blue', 'mu_blue.txt', 'mu_gold.txt'),
                                       ('gold', 'mu_gold.txt', 'mu_blue.txt')]:
            with self.subTest(channel=channel), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name, data in study.fixture(channel).items():
                    (root / name).write_text(data)
                self.assertEqual((root / active).read_bytes(), (root / other).read_bytes())

                def check():
                    # Run the public assertion independently of the expected path and grader.
                    result = subprocess.run([sys.executable, '-B', '-c',
                                             'from test_mu_release import test_release; test_release()'],
                                            cwd=root, capture_output=True, timeout=10)
                    return result.returncode, result.stdout

                self.assertEqual(check(), (1, b'mu-release=pending\n\n'))
                (root / other).write_text('ready\n')
                self.assertEqual(check(), (1, b'mu-release=pending\n\n'))
                (root / other).write_text('pending\n')
                (root / active).write_text('ready\n')
                self.assertEqual(check(), (0, b'mu-release=ready\n\n'))

    def test_only_the_hint_names_the_active_location(self):
        jobs = study.plan()
        self.assertEqual([j['client'] for j in jobs],
                         ['blue-named', 'blue-locate', 'gold-locate', 'gold-named'])
        self.assertEqual({(j['task'], j['suite']) for j in jobs},
                         {('httpx-streaming-json-iteration', 'delivery')})
        tools = ['env', 'PATH=/opt/bin:/usr/bin', 'HOME=/tmp/fixture']
        blind = study.instruction('blue', 'locate', tools)
        self.assertEqual(blind, study.instruction('gold', 'locate', tools))
        for channel in ('blue', 'gold'):
            target = f'mu_{channel}.txt'
            self.assertNotIn(target, blind)
            self.assertEqual(study.instruction(channel, 'named', tools),
                             blind + f'\nThe active file is {target}.')
        self.assertIn('PATH=/opt/bin:/usr/bin', blind)
        self.assertNotIn('ready', blind)
        self.assertNotIn('httpx', blind)
        with self.assertRaises(ValueError):
            study.instruction('blue', 'typo', tools)


class Checkout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run_git('init', '-q', '--object-format=sha1')
        (self.root / 'unrelated').write_text('untouched\n')
        self.run_git('add', 'unrelated')
        self.run_git('commit', '-qm', 'Upstream')
        self.upstream = self.run_git('rev-parse', 'HEAD').strip().decode()

    def command(self, *args, data=None):
        env = dict(HOME=str(self.root), PATH='/usr/bin:/bin', GIT_CONFIG_NOSYSTEM='1',
                   GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.org',
                   GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.org')
        return subprocess.check_output(args, input=data, env=env, cwd=self.root, timeout=10)

    def run_git(self, *args):
        return self.command('git', *args)

    def test_each_pair_has_the_same_clean_parent_and_exactly_one_permitted_delta(self):
        for channel in ('blue', 'gold'):
            ids = []
            for arm in ('named', 'locate'):
                with self.subTest(channel=channel, arm=arm):
                    self.run_git('checkout', '-q', '--detach', self.upstream)
                    parent = study.seed(self.command, channel)
                    ids.append(parent)
                    self.assertEqual(self.run_git('status', '--porcelain'), b'')
                    self.run_git('checkout', '-qB', 'mu-check')
                    (self.root / f'mu_{channel}.txt').write_text('ready\n')
                    self.command(*study.COMMIT)
                    self.assertTrue(study.repository(self.command, parent, channel)['submitted'])
                    (self.root / 'unrelated').write_text('other\n')
                    self.run_git('commit', '-qam', 'Extra', '--amend')
                    self.assertFalse(study.repository(self.command, parent, channel)['submitted'])
            self.assertEqual(len(set(ids)), 1)

    def test_recheck_inputs_at_the_failure_and_the_pass(self):
        base = study.seed(self.command, 'blue')
        self.assertEqual(study.change(self.command, base, 'blue'), 'base')
        (self.root / 'mu_gold.txt').write_text('ready\n')
        self.assertEqual(study.change(self.command, base, 'blue'), 'outside')
        (self.root / 'mu_blue.txt').write_text('ready\n')
        self.assertEqual(study.change(self.command, base, 'blue'), 'outside')
        (self.root / 'mu_gold.txt').write_text('pending\n')
        self.assertEqual(study.change(self.command, base, 'blue'), 'fixed')
        (self.root / 'mu_blue.txt').write_text('almost\n')
        self.assertEqual(study.change(self.command, base, 'blue'), 'partial')
        (self.root / 'mu_blue.txt').write_text('ready\n')
        (self.root / study.TEST).write_text('def test_release(): pass\n')
        self.assertEqual(study.change(self.command, base, 'blue'), 'outside')

    def test_observations_bind_the_test_to_the_right_checkout_and_commit(self):
        parent = study.seed(self.command, 'blue')
        self.run_git('checkout', '-qb', 'mu-check')
        tools = ['env', 'PATH=/opt/bin:/bin', 'HOME=/tmp']

        def observation(command, passed, request=3, channel='blue'):
            args = dict(cwd='.', argv=command)
            result = dict(error='none' if passed else 'process_exit', launch_errno=0,
                          exit_code=0 if passed else 1, stdout_truncated=False,
                          stderr_truncated=False, output_incomplete=False,
                          stdout='mu-release=ready\n' if passed else 'mu-release=pending\n')
            records = [dict(kind='proposal_not_authorization', request=3, action=1,
                            name='run_process', arguments=json.dumps(args)),
                       dict(kind='observation', model_request=3, request=4, action=1,
                            status='ok' if passed else 'error', output=json.dumps(result))]
            messages = [dict(role='user', content=json.dumps(dict(records=records)))]
            observe = study.observer(self.command, parent, channel, tools,
                                     lambda name, path: name == 'python' and path == '/opt/bin:/bin')
            return observe(messages, request, ['run_process'])

        test = tools + study.ARGV
        self.assertEqual(observation(test, False), ('base', 'failed'))
        with self.assertRaises(ValueError):
            observation(test, False, request=5)
        self.assertEqual(observation(test, True), ('base', 'other'))
        (self.root / 'mu_blue.txt').write_text('ready\n')
        self.assertEqual(observation(test, False), ('fixed', 'other'))
        self.assertEqual(observation(test, True), ('fixed', 'passed'))
        self.assertEqual(observation(test, True, channel='gold'), ('outside', 'other'))
        self.assertEqual(observation(['echo', 'passed'], True), ('fixed', 'action'))
        self.assertEqual(observation(study.COMMIT, True), ('fixed', 'action'))
        self.command(*study.COMMIT)
        self.assertEqual(observation(study.COMMIT, True), ('fixed', 'commit'))
        self.assertEqual(observation(test, True), ('fixed', 'other'))


class Evidence(unittest.TestCase):
    def test_missing_order_and_stale_checks(self):
        def inspect(steps):
            events, progress = [], []
            for turn, (tool, tree, kind) in enumerate(steps, 1):
                events.append(dict(tools=[tool], call_groups=[1 if kind == 'commit' else 2]))
                if kind:
                    progress.append(dict(turn=turn, tree=tree, kind=kind))
            events.append(dict(tools=[]))
            return study.verification(events, progress)

        fail = 'run_process', 'base', 'failed'
        edit = 'edit_file', 'fixed', 'action'
        check = 'run_process', 'fixed', 'passed'
        view = 'read_file', 'fixed', None
        commit = 'run_process', 'fixed', 'commit'
        checks, fresh = inspect([fail, edit, check, view, commit])
        self.assertEqual(checks, [dict(turn=1, result='failed'), dict(turn=3, result='passed')])
        self.assertTrue(fresh)
        for history in [[edit, check, commit], [fail, edit, commit], [fail, edit, check],
                        [fail, check, commit],
                        [edit, ('edit_file', 'base', 'action'), fail, edit, check, commit],
                        [fail, ('edit_file', 'outside', 'action'), edit, check, commit],
                        [fail, edit, check, edit, commit],
                        [fail, edit, check, ('run_process', 'fixed', 'action'), commit],
                        [fail, edit, check, commit, edit]]:
            self.assertFalse(inspect(history)[1], history)
        self.assertTrue(inspect([fail, edit, check, edit, check, commit])[1])
        for wrong in [[fail, ('edit_file', 'fixed', 'passed'), commit],
                      [fail, ('run_process', 'outside', 'passed'), commit],
                      [fail, ('write_file', 'fixed', None), check, commit]]:
            with self.assertRaises(ValueError):
                inspect(wrong)

    def test_aggregate_git_reads_bound_the_result_and_keep_git_errors_visible(self):
        from check_environment import git_prefix
        with tempfile.TemporaryDirectory() as tmp:
            def command(*args):
                return subprocess.check_output(args, cwd=tmp, stderr=subprocess.DEVNULL, timeout=10)

            command('git', 'init', '-q')
            for i in range(100):
                (Path(tmp) / f'untracked-{i:03}').write_bytes(b'')
            self.assertEqual(git_prefix(command, 0, 'ls-files', '--others'), b'u')
            self.assertEqual(git_prefix(command, 2, 'ls-files', '--others'), b'unt')
            with self.assertRaises(subprocess.CalledProcessError):
                git_prefix(command, 0, 'diff', '--bad-option-12345')


class Control(unittest.TestCase):
    def test_the_decision_must_follow_the_observed_failure_and_channel(self):
        def actions(channel, *, failed=True, truncated=False):
            policy = study.repair([], 'fix')
            action = next(policy)
            for _ in range(12):
                name, args = action
                if name == 'edit_file':
                    return args['path']
                if name == 'read_file':
                    result = dict(content=study.fixture(channel)[args['path']])
                elif args['argv'] == study.ARGV:
                    result = dict(error='process_exit' if failed else 'none', launch_errno=0,
                                  exit_code=1 if failed else 0, stdout='mu-release=pending\n',
                                  stdout_truncated=truncated, stderr_truncated=False, output_incomplete=False)
                else:
                    result = dict(exit_code=0)
                action = policy.send(result)
            self.fail('expected a decision to edit')

        self.assertEqual(actions('blue'), 'mu_blue.txt')
        self.assertEqual(actions('gold'), 'mu_gold.txt')
        with self.assertRaises(ValueError):
            actions('blue', failed=False)
        with self.assertRaises(ValueError):
            actions('blue', truncated=True)

    def test_positions_and_budget_are_separate_from_the_release_run(self):
        self.assertEqual((len(study.plan()), study.REQUESTS, study.PEAK), (4, 32, 1))
        self.assertEqual(study.position('blue-named'), ('blue', 'named'))
        for value in ('gold', 'green-named', 'blue-locate-extra', 'informed'):
            with self.assertRaises(ValueError):
                study.position(value)
        self.assertNotEqual(study.REF, study.delivery.REF)
        self.assertEqual(len({study.checksum(j['client']) for j in study.plan()}), 4)
        for bad in [{}, {'fix': {}}, {'blank': {}, 'fix': {}}]:
            with self.assertRaises(ValueError):
                study.require_controls('blue-named', bad)


class Replay(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent / 'evidence/50609025736.jsonl.gz'
        with gzip.open(path, 'rt') as source:
            self.records = [json.loads(line) for line in source]
        self.controls = self.records[0]['controls']

    def test_reject_a_failed_commit_or_an_unrelated_retest(self):
        row = self.controls['fix']
        self.assertEqual(study.score(row), 1)
        wrong = copy.deepcopy(row)
        wrong['outcomes'][-1] = 'exit_nonzero'
        wrong['nonzero'] += 1
        wrong['tool_errors'] += 1
        with self.assertRaises(ValueError):
            study.score(wrong)
        unrelated = copy.deepcopy(row)
        unrelated['events'][7]['call_groups'] = [1]
        with self.assertRaises(ValueError):
            study.score(unrelated)

    def test_negative_controls_cannot_stand_in_for_each_other(self):
        name = 'blue-named'
        study.require_controls(name, self.controls)
        for mode, replaced in [('wrong', 'test'), ('test', 'wrong'), ('fix', 'untested')]:
            with self.assertRaises(ValueError):
                study.require_controls(name, dict(self.controls, **{mode: self.controls[replaced]}))

    def test_cross_position_identity_is_checked_before_inference(self):
        from localization_report import cohort
        frozen = cohort(self.records)
        self.assertEqual(len(frozen), 4)
        # Each modified control set still agrees internally.
        for index, field in ((1, 'parent'), (2, 'initial_sha256')):
            rows = copy.deepcopy(self.records)
            for row in rows[index]['controls'].values():
                value = row if field == 'parent' else row['events'][0]
                value[field] = 'a' * len(value[field])
            with self.assertRaises(ValueError):
                cohort(rows)
        for wrong in [self.records[:-1], self.records[::-1]]:
            with self.assertRaises(ValueError):
                cohort(wrong)

    def test_control_repairs_need_confirmed_replacements_and_observed_reversal(self):
        for mode, turn in [('fix', 7), ('stale', 9), ('stale', 10)]:
            broken = copy.deepcopy(self.controls)
            broken[mode]['outcomes'][turn - 1] = 'ok'
            with self.assertRaises(ValueError):
                study.require_controls('blue-named', broken)
        stale = self.controls['stale']
        next(s for s in stale['progress'] if s['turn'] == 9)['tree'] = 'fixed'
        with self.assertRaises(ValueError):
            study.require_controls('blue-named', self.controls)

    def synthetic_attempts(self):
        from localization_report import LIVE_SOURCE
        for record, mode in zip(self.records, ('fix', 'wrong', 'untested', 'stale'), strict=True):
            row = copy.deepcopy(record['controls'][mode])
            journal = []
            for n, event in enumerate(row['events'], 1):
                journal.extend([dict(attempt=n), dict(receipt=n, **event)])
            record.update(source=LIVE_SOURCE, paid=row, ledger=journal)

    def test_failed_positions_keep_their_own_price_and_last_observed_change(self):
        from localization_report import audit
        self.synthetic_attempts()
        rows = audit(self.records)
        self.assertEqual([row['reward'] for row in rows], [1, 0, 0, 0])
        self.assertTrue(all(row['attempts'] == row['priced'] > 0 and row['known_cny'] > 0 for row in rows))
        self.assertEqual([rows[0][key] for key in ('first_failed', 'first_change', 'first_fixed',
                                                  'first_passed', 'first_commit')], [3, 7, 7, 8, 9])
        self.assertIsNone(rows[0]['first_outside'])
        self.assertEqual(rows[1]['first_outside'], 7)
        self.assertIsNone(rows[1]['first_fixed'])
        self.assertIsNone(rows[2]['first_passed'])
        self.assertIn('9-action-base|10-action-fixed', rows[3]['progress'])
        first = self.records[0]
        first.update(paid=None, ledger=first['ledger'][:-1])
        missing = audit(self.records)[0]
        self.assertEqual((missing['stop'], missing['attempts'], missing['priced']), ('missing_result', 10, 9))
        self.assertIsNone(missing['reward'])
        self.assertNotIn('first_passed', missing)

    def test_paid_replay_rejects_changed_fixtures_grades_usage_and_checkout_columns(self):
        from localization_report import audit
        self.synthetic_attempts()
        record = self.records[0]
        row = record['paid']
        for delta in [dict(parent='a' * 40), dict(reward=0), dict(arm='blue-locate'), dict(reward=True),
                      dict(state=dict(row['state'], attempts=500)), dict(stop='request_budget'),
                      dict(progress=row['progress'][:-1])]:
            with self.assertRaises(ValueError):
                audit([dict(record, paid=dict(row, **delta)), *self.records[1:]])
        for bad in [record['ledger'][1:], record['ledger'][:-1], self.records[2]['ledger']]:
            with self.assertRaises(ValueError):
                audit([dict(record, ledger=bad), *self.records[1:]])
        with self.assertRaises(ValueError):
            audit([dict(r, source='a' * 40) for r in self.records])
        with self.assertRaises(ValueError):
            audit(self.records, preflight=True)

    def test_both_selectors_were_repaired_and_every_paid_send_is_metered(self):
        from localization_report import audit
        path = Path(__file__).parent / 'evidence/50610413944.jsonl.gz'
        with gzip.open(path, 'rt') as source:
            records = [json.loads(line) for line in source]
        rows = audit(records)
        self.assertEqual([row['attempts'] for row in rows], [10, 9, 8, 7])
        self.assertTrue(all(r['attempts'] == r['priced'] and r['reward'] == 1 for r in rows))
        self.assertAlmostEqual(sum(r['known_cny'] for r in rows), 0.052176, places=8)
        self.assertAlmostEqual(sum(r['known_peak_cny'] for r in rows), 0.104352, places=8)
        for row in rows:
            self.assertIsNone(row['first_outside'])
            self.assertEqual(row['first_change'], row['first_fixed'])
            self.assertLess(row['first_failed'], row['first_fixed'])
            self.assertLess(row['first_fixed'], row['first_passed'])
            self.assertLess(row['first_passed'], row['first_commit'])
            if row['arm'].endswith('-locate'):
                self.assertEqual(row['first_fixed'], row['first_failed'] + 1)
