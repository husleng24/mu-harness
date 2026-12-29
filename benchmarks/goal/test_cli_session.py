"""Private temporary journal, simulated upstream and actual CLI frame boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import cli_frames as frames
from goal import cli_evidence, cli_session as s, meter, test_attempt
from goal.test_attempt import encode, v


class Session(unittest.TestCase):
    def start(self, client, git=False, **options):
        f = self.fixture = test_attempt.Attempt()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_cli(client, **options)
        f.gate.stop()
        observed = {k: f.plan['policy'][k] for k in ('model', 'rates', 'reserve_rates')}
        launch = dict(f.launch, **f.plan['tasks']['T1'])
        self.saved, self.sent = [], []
        grants = frozenset(('open', 'read', 'write', 'execute'))
        boot = dict(prompt='public', name=client.lower(), boot_ms=1000)
        self.session = s.Session(f.root, f.root, '12345678901', f.position, f.plan, boot,
                                 launch, dict(observed, checked_ms=1000), 'synthetic-only-value',
                                 grants=grants | {'git'} if git else grants, checkpoint=self.saved.append)
        self.turns = [b'O'+bytes.fromhex(v.sha(b'public')),
                      b'M'+frames._piece(b'{}\n'+f.first, 0, frames.PART),
                      b'V'+frames._piece(f.callback('b'), 0, frames.PART),
                      b'V'+frames._piece(f.callback('a'), 0, frames.PART),
                      b'M'+frames._piece(encode(f.observed)+b'\n'+f.follow, 0, frames.PART)]
        return self.session

    def transfer(self, raw):
        self.sent.append(raw)
        n = len(self.sent)
        return frames.key(n)+b' '+self.turns[n-1] if n <= len(self.turns) else b'closed'

    def test_each_turn_and_confirmation_is_bound_to_the_native_tool_id(self):
        for version in ('Pi', 'Codex'):
            with self.subTest(client=version):
                record = self.start(version, git=version == 'Codex')
                expected = version == 'Codex'
                self.assertEqual(record(self.transfer), (2, 2, 0) if expected else (2, 1, 1))
                self.assertEqual(self.sent[3], b'cli-3 git' if expected else b'cli-3 deny')
                self.assertEqual(self.sent[4], b'cli-4 execute')
                self.assertEqual(record.confirmed, {0: 1000, 2: 1000, 3: 1000})
                self.assertEqual(self.saved[1]['visible'], {'2': v.object_digest('b'), '3': v.object_digest('a')})
                self.assertEqual(set(record.commands), {3})
                self.assertEqual(record.commands[3]['observation'], 'a')
                self.assertEqual(len(record.book.native_intents(record.position)), 5)
                self.assertEqual(len(record.book.events(record.position)), 2)
                self.assertEqual(self.fixture.send.call_count, 2)
                with self.assertRaises(ValueError):
                    record(self.transfer)

    def test_replay_cli_execution_and_disclosure(self):
        for version in ('Pi', 'Codex'):
            session = self.start(version)
            counts = session(self.transfer)
            calls = []
            for key, mode in [('b', 'deny'), ('a', 'execute')]:
                callback = v.sha(self.fixture.callback(key))
                denied = mode == 'deny'
                detail = ([None]*5 if denied else ['d'*64, 'd'*64, 0, 1, v.sha(b'a')])
                if version == 'Pi':
                    fields = ['bash', mode, [] if denied else ['exec'], denied, v.object_digest(key)]
                else:
                    fields = ['Bash', mode, None if denied else 1, None if denied else 'e'*64]
                calls.append([1, callback, *fields, *detail])
            end = dict(actions=calls, counts=list(counts), returncode=0, blocked=False, unobserved=0)
            capture = session.finish(counts, encode(dict(end=end)))
            private = v.parse(encode(dict(grants=session.grants, commands=session.commands,
                                          votes=session.votes, confirmed=session.confirmed)))
            visible = cli_evidence.checkpoints(private, capture, lambda i: self.saved[i-1])
            rows = session.book.native_intents(session.position)
            events = session.book.events(session.position)
            votes = cli_evidence.decisions(private, rows, {3: False}, visible)
            def check():
                return cli_evidence.activity(session.position, 1, rows, votes, end, events, session.ended)
            activity, commands, reason = check()
            self.assertEqual(reason, 'complete')
            self.assertEqual(list(commands), ['3'])
            self.assertEqual([event['edits'] for event in activity], [0, 0])
            self.grade(version, session, capture, rows, events, votes, end)
            for record, key, value in [(votes['3'], 'mode', 'deny'), (votes['3'], 'confirmed_ms', 1011),
                                       (end, 'returncode', 1), (calls[0], 1, 'f'*64),
                                       (rows[2]['intent'], 'proposal', 1)]:
                old, record[key] = record[key], value
                with self.assertRaises(ValueError):
                    check()
                record[key] = old
            private['commands']['3']['observation'] = 'changed'
            with self.assertRaises(ValueError):
                cli_evidence.checkpoints(private, capture, lambda i: self.saved[i-1])

    def test_reviewed_commit_and_effect_order(self):
        edit, commit = 'gofmt -w main.go', 'git commit -am "Update parser"'
        for version in ('Pi', 'Codex'):
            pi = version == 'Pi'
            # Callbacks arrive b, a. Codex posts the actual effects in reverse.
            commands = (commit, edit) if pi else (edit, commit)
            session = self.start(version, git=True, commands=commands)
            counts = session(self.transfer)
            self.assertEqual(counts, (2, 2, 0))
            calls = []
            for key in 'ba':
                callback = v.sha(self.fixture.callback(key))
                editing = commands['ab'.index(key)] == edit
                mode = 'execute' if editing else 'git'
                if pi:
                    fields = ['bash', mode, ['exec'], False, v.object_digest(key)]
                else:
                    fields = ['Bash', mode, 1 if editing else 2, v.sha(key.encode())]
                detail = ['d'*64 if editing else 'e'*64, 'e'*64, 0, 1, v.sha(key.encode())]
                calls.append([1, callback, *fields, *detail])
            end = dict(actions=calls, counts=list(counts), returncode=0, blocked=False, unobserved=0)
            capture = session.finish(counts, encode(dict(end=end)))
            private = v.parse(encode(dict(grants=session.grants, commands=session.commands,
                                          votes=session.votes, confirmed=session.confirmed)))
            visible = cli_evidence.checkpoints(private, capture, lambda i: self.saved[i-1])
            rows = session.book.native_intents(session.position)
            events = session.book.events(session.position)
            votes = cli_evidence.decisions(private, rows, {2 if pi else 3: False}, visible)
            self.grade(version, session, capture, rows, events, votes, end, delivered=True)
            if not pi:
                calls[0][4], calls[1][4] = 1, 2
                with self.assertRaises(ValueError):
                    cli_evidence.activity(session.position, 1, rows, votes, end, events, session.ended)

    def grade(self, version, session, capture, rows, events, votes, end, *, delivered=False):
        from goal import test_native_evidence as test
        f = test.NativeEvidence()
        f.setUp()
        f.m['versions']['F'].update(f.m['versions']['B'])
        f.prepare('R41/T1/F')
        identity = f.m['versions'][version]
        f.policy.update({k: session.plan['policy'][k] for k in ('trial_units', 'total_units', 'model', 'effort',
                                                                 'rates', 'reserve_rates')})
        f.m['plan_sha256'] = v.plan_digest(f.m)
        f.launch.update(test.fixtures.launched(f.m, version))
        path = 'clients/pi/dist/bundle/cli.js' if version == 'Pi' else 'clients/codex/bin/codex'
        f.boot.update(name=version.lower(), entries={path: identity['binary_sha256']},
                      config_sha256=identity['config_sha256'], binary_sha256=identity['binary_sha256'])
        f.receipt.update(launch_sha256=v.object_digest(f.boot), end=end)
        if not delivered:
            f.collect.update(status='no_commit', tip=f.boot['head'], tree=f.boot['tree'],
                             patch_sha256='', bundle_sha256='')
            for key in ('tip', 'ancestor', 'bundle_sha256'):
                del f.grade[key]
            nop = f.grader['rows'][0]
            f.grade.update(tree=f.boot['tree'], delivery='none', rewards=nop['rewards'], patch_sha256=v.sha(b''),
                           job_sha256=nop['job_sha256'], initrd_sha256=nop['initrd_sha256'])
        raw = v.canonical(f.receipt).encode()
        result = cli_evidence.review(f.m, session.position, f.launch, f.boot, raw, capture, rows, events, votes,
                                     ended_ms=session.ended, trial=1, replaces_sha256=None, grader=f.grader,
                                     clearance=f.clearance)
        self.assertEqual(result['score']['success'], delivered)
        self.assertEqual(result['score']['delivery'], 'commit' if delivered else 'none')
        def replay():
            cli_evidence.replay(f.m, result['artifact'], result['trace'], f.grader,
                                dict(intents_sha256=v.object_digest(rows)))
        replay()
        if version == 'Codex' and not delivered:
            from copy import deepcopy
            updated, charged = deepcopy(rows), deepcopy(events)
            for i, (event, intent) in enumerate(zip(charged, (row['intent'] for row in updated
                                                            if row['intent']['kind'] == 'model'), strict=True), 1):
                event['id'] = intent['id'] = f'R41-T1-Codex-2-{i}'
            first = v.sha(b'fixture interruption')

            def replace():
                return cli_evidence.review(f.m, session.position, f.launch, f.boot, raw, capture,
                                           updated, charged, votes, ended_ms=session.ended, trial=2,
                                           replaces_sha256=first, grader=f.grader, clearance=f.clearance)

            with self.assertRaises(ValueError):
                replace()
            f.m['amendments'].append(dict(position=session.position, plan_sha256=f.m['plan_sha256'],
                                          original_sha256=first, authorization_sha256=v.sha(b'fixture consent')))
            replacement = replace()
            self.assertEqual(replacement['row']['replaces_sha256'], first)
            self.assertEqual(replacement['row']['artifact'], 'evidence/trial-r41-t1-codex-2.json')
            def replay_second():
                cli_evidence.replay(f.m, replacement['artifact'], replacement['trace'], f.grader,
                                    dict(intents_sha256=v.object_digest(updated)))
            replay_second()
            replacement['trace']['replaces_sha256'] = v.sha(b'other predecessor')
            replacement['artifact']['trace_sha256'] = v.object_digest(replacement['trace'])
            with self.assertRaises(ValueError):
                replay_second()
        result['artifact']['events'][0]['edits'] = int(not delivered)
        with self.assertRaises(ValueError):
            replay()

    def test_unconfirmed_vote_never_advances_or_retries(self):
        record = self.start('Pi')
        def fail(raw):
            if raw == b'cli-4 execute':
                raise OSError('synthetic disconnect')
            return self.transfer(raw)

        with self.assertRaises(OSError):
            record(fail)
        self.assertNotIn(3, record.confirmed)
        self.assertEqual(record.pending, 3)
        self.assertIsNone(record.ended)
        self.assertEqual(self.fixture.send.call_count, 1)
        with self.assertRaises(ValueError):
            record(self.transfer)

    def test_different_feedback_never_reaches_the_meter(self):
        record = self.start('Codex')
        self.turns[-1] = self.turns[-1].replace(self.fixture.observed['a'].encode(), b'0'*64)
        with self.assertRaises((meter.Stopped, ValueError)):
            record(self.transfer)
        self.assertEqual(self.fixture.send.call_count, 1)


if __name__ == '__main__':
    unittest.main()
