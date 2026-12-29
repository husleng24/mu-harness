"""Synthetic data only. No project, external service, credential or study journal."""
import base64
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_verify_goal as fixtures
from clients import test_native_result as terminal
from clients.attempt_capture import AttemptCapture
from clients.test_attempt_capture import model, vote
from diagnosis import diagnose
from goal import journal, native_evidence, test_native_feedback as packets
from goal.journal import v
from goal.test_mu_chat import response


def encode(obj):
    return v.canonical(obj).encode()


def setup_manifest():
    # Use a temporary mock registration, with no dependency on real assignments.
    fixture = fixtures.VerifierTests()
    try:
        fixture.setUp()
        fixture.populate()
        plan = fixture.manifest
    finally:
        fixture.doCleanups()
    policy = plan['policy']
    policy.update(service='DeepSeek', accelerator='kvm', cpu=2, memory_bytes=8192*2**20, network='no-network',
                  max_requests=70, max_tokens=393216, max_ms=10000, total_units=100000000, trial_units=10000000,
                  window=dict(start_ms=1, end_ms=20000))
    plan['tasks']['D1']['prompt_sha256'] = terminal.TASK
    plan['plan_sha256'] = v.plan_digest(plan)
    return plan


class NativeEvidence(unittest.TestCase):
    def setUp(self):
        self.m = setup_manifest()
        self.prepare(terminal.POSITION)

    def prepare(self, position):
        self.position = position
        _, task, version = position.split('/')
        self.policy, self.task = self.m['policy'], self.m['tasks'][task]
        self.task['prompt_sha256'] = terminal.TASK
        self.m['plan_sha256'] = v.plan_digest(self.m)
        self.grader = fixtures.control('grade_'+task, self.m, 'linux', version)
        for row in self.grader['rows']:
            row['accelerator'] = 'kvm'
        base = self.grader['identity']
        facts = {k: self.task[k] for k in v.TASK_DIGESTS}
        self.launch = dict(**fixtures.launched(self.m, version), **facts, **self.policy)
        name = v.MU_SLOT[version]
        self.boot = dict(task=task, name=name, prompt='public', task_sha256=terminal.TASK,
                         arch='x86_64', accelerator='kvm', max_requests=70, max_tokens=393216,
                         head=base['head'], tree=base['tree'], facts=facts,
                         builds={name: self.launch['binary_sha256'], 'mu-a' if name == 'mu-b' else 'mu-b': '7'*64},
                         binary_sha256=self.launch['binary_sha256'])
        self.clearance = dict(source='live', isolated=True, authorized=True, pending=False,
                              cleanup=True, proof_sha256='c'*64)
        self.votes = {0: dict(mode='open', manual=True, retest=False, confirmed_ms=5)}
        self.end = dict(changes={}, commands={}, returncode=0, counts=[2, 3, 0])
        self.collect = dict(status='collected', base=base['head'], tree='1'*40, tip='2'*40,
                            patch_sha256='3'*64, bundle_sha256='4'*64)
        self.grade = dict(task=task, checksum=self.task['checksum'], delivery='commit', ancestor=True,
                          arch='x86_64', cpu=2, memory_mib=8192, guest_exit=0, accelerator='kvm', elapsed_ms=100,
                          input_sha256=facts['input_sha256'], verifier_sha256=facts['verifier_sha256'],
                          initrd_sha256='d'*64, log_sha256='e'*64, job_sha256='f'*64,
                          rewards=fixtures.grade(self.task, True),
                          **{k: val for k, val in self.collect.items() if k != 'status'})
        guest = dict(arch='x86_64', accelerator='kvm', builds=self.boot['builds'], host_elapsed_ms=312,
                     guest_exit=0, final_populated=0, memory_peak_bytes=1234, pids_peak=4, cpu_usage_usec=14)
        self.receipt = dict(guest=guest, unmounted=True, log_sha256='5'*64, launch_sha256=v.object_digest(self.boot),
                            end=self.end, collection=self.collect, independent=self.grade)
        self.capture = self.exercise_batch()

    def exercise_batch(self, trial=1):
        self.rows = [dict(sequence=1, stream=4, at_ms=1, intent=dict(terminal.OPEN, position=self.position))]
        self.events = []
        cap = AttemptCapture(b'public', requests=70, max_tokens=393216)
        cap.request(b'1 open 70 393216 6\npublic')
        cap.response(b'1 yes\n')
        out = response()
        msg = out['choices'][0]['message']
        msg['tool_calls'] = []
        feedback = []
        for key, tool in enumerate(['apply_edits', 'bash', 'bash'], 1):
            identity = 'opaque-id-'+str(key)
            arguments = v.canonical(dict(example='private-'+str(key)))
            msg['tool_calls'].append(dict(id=identity, type='function', function=dict(name=tool, arguments=arguments)))
            feedback.append(packets.feedback(identity, output='private sample'))

        def post(n, ident, sent, reply):
            seq = len(self.rows)+1
            cap.request(model(seq, sent))
            cap.response(model(seq, reply))
            item = dict(terminal.model(n, ident, trial), position=self.position,
                        id=self.position.replace('/', '-')+f'-{trial}-{n}',
                        client_sha256=v.sha(sent), request_sha256=v.sha(sent),
                        wire_sha256=v.sha(reply), reply_sha256=v.sha(reply))
            self.rows.append(dict(sequence=seq, stream=4, at_ms=n*100+10, intent=item))
            self.events.append(dict(id=item['id'], model=self.policy['model'],
                                    reserved=v.reservation(self.policy, 20, 393216),
                                    charged=8, input=3, hit=1, miss=2, output=1, settled=True, max_input=20,
                                    max_output=393216, reserved_ms=n*100, settled_ms=n*100+5))
        post(1, 1, packets.body(task=b'public'), encode(out))
        for i, mode in enumerate(('approve', 'execute', 'git'), 1):
            key, seq = 1+i, 2+i
            fn = msg['tool_calls'][i-1]['function']
            item = dict(terminal.vote(seq, 1, i, True), position=self.position, name_sha256=v.sha(fn['name'].encode()),
                        arguments_sha256=v.sha(fn['arguments'].encode()))
            self.rows.append(dict(sequence=seq, stream=4, at_ms=110+i*20, intent=item))
            self.votes[key] = dict(mode=mode, manual=i == 3, retest=i == 2, confirmed_ms=115+i*20)
            self.end['changes'][str(key)] = dict(before_sha256=('6' if i == 1 else '7')*64, after_sha256='7'*64)
            if i > 1:
                self.end['commands'][str(key)] = dict(mode=mode, status=0, bytes=7)
            cap.request(vote(seq, key, 1, i, msg))
            cap.response(b'%d yes\n' % seq)
        post(2, 5, packets.body(msg, *feedback, task=b'public'), encode(response('private answer')))
        raw = (terminal.SUB+terminal.SESSION+terminal.HOST.replace(b'request=3', b'request=5')+
               b'DECISION 1 0 0 -\nOBS 2 1 1 0 14\nOBS 3 1 2 0 14\nOBS 4 1 3 0 14\nDECISION 5 1 4 -\n'+
               terminal.END.replace(b'seq=4', b'seq=6').replace(b'allowed=1', b'allowed=3'))
        self.end['stderr'] = base64.b64encode(raw).decode()
        return cap.finish(raw, 0, (2, 3, 0), self.rows, position=self.position, stream=4, trial=trial,
                          changes={int(k): dict(v) for k, v in self.end['changes'].items()})

    def review(self, **opts):
        args = dict(ended_ms=240, grader=self.grader, clearance=self.clearance)
        return native_evidence.review(self.m, self.position, self.launch, self.boot, encode(self.receipt),
                                      self.capture, self.rows, self.events, self.votes, **dict(args, **opts))

    def test_final_mu_receipt_binds_its_own_identity_and_cannot_stand_in_for_another_client(self):
        self.m['versions']['F'].update(self.m['versions']['B'])
        self.prepare('R41/T1/F')
        result = self.review()
        self.assertEqual(result['row']['artifact'], 'evidence/trial-r41-t1-f-1.json')
        self.assertEqual(result['trace']['native']['position'], self.position)
        self.assertTrue(result['score']['success'])
        for self.position in ('R41/T1/Pi', 'R41/T1/Codex', 'R41/T2/F'):
            with self.assertRaises(ValueError):
                self.review()

    def test_live_shape_binds_activity_to_replay_without_plaintext(self):
        before = deepcopy(self.capture)
        result = self.review()
        self.assertEqual(before, self.capture)
        self.assertEqual(result, self.review())
        data, trace = result['artifact'], result['trace']
        self.assertEqual(result['row']['sha256'], v.sha(encode(data)+b'\n'))
        self.assertEqual(data['trace_sha256'], v.object_digest(trace))
        self.assertEqual(data['ledger_sha256'], v.object_digest(self.events))
        checked = diagnose.analyze(trace, data)
        self.assertEqual(checked['delivery'], 'verified')
        self.assertTrue(checked['retested'])
        self.assertTrue(result['score']['success'])
        self.assertEqual(result['score']['approvals'], 1)
        self.assertEqual(result['score']['first_edit_ms'], 35)
        self.assertEqual(result['score']['elapsed_ms'], 140)
        self.assertEqual(result['score']['units'], 16)
        for token in ('private', 'opaque-id', 'public', self.end['stderr']):
            self.assertNotIn(token, v.canonical(result))

    def registration(self):
        fixture = fixtures.VerifierTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.populate()
        fixture.manifest = self.m
        fixture.rows = [row for row in fixture.rows if row['stage'] == 'R34' and row['kind'] == 'control']
        for row in fixture.rows:
            if row['platform'] == 'linux':
                data = fixture.read(row)
                for task in ('D1', 'D2', 'D3'):
                    for control in data['details']['grade_'+task]['rows']:
                        control['accelerator'] = 'kvm'
                fixture.replace(row, data)
        v.next_trial(fixture.root, terminal.POSITION, self.launch)
        return fixture

    def test_approved_replacement_keeps_both_costs_and_distinct_evidence(self):
        fixture = self.registration()
        first = self.review()['artifact']
        original = [dict(first['events'][0], reserved_ms=10, settled_ms=15)]
        first.update(stop='external_invalid', success=False, fault_proof_sha256=v.sha(b'offline fault'),
                     trace_sha256=v.sha(b'partial history'), dispatches=1, events=original,
                     ledger_sha256=v.meter_digest(original))
        row = fixture.record('trial', 'R34', 'A', 'linux', 'D1', first)
        self.m['amendments'].append(dict(position=terminal.POSITION, plan_sha256=self.m['plan_sha256'],
                                          original_sha256=row['sha256'], authorization_sha256=v.sha(b'approval')))
        self.capture = self.exercise_batch(trial=2)
        result = self.review(trial=2, replaces_sha256=row['sha256'])
        replacement, artifact, trace = result['row'], result['artifact'], result['trace']
        self.assertEqual(replacement['replaces_sha256'], row['sha256'])
        self.assertEqual(replacement['artifact'], 'evidence/trial-r34-d1-a-2.json')
        self.assertEqual(artifact['trace'], 'evidence/trace-r34-d1-a-2.json')
        self.assertEqual([item['trial'] for item in (replacement, artifact, trace)], [2, 2, 2])
        self.assertEqual([t['event_id'] for t in trace['turns']], ['R34-D1-A-2-1', 'R34-D1-A-2-2'])
        (fixture.root/replacement['artifact']).write_bytes(encode(artifact)+b'\n')
        (fixture.root/artifact['trace']).write_bytes(encode(trace)+b'\n')
        fixture.rows.append(replacement)
        fixture.flush()
        summary = v.verify(fixture.root)['summary']
        self.assertEqual(summary['total_units'], 24)
        self.assertEqual(summary['first_only']['invalid'], 1)
        self.assertEqual(summary['successes'], 1)
        self.assertEqual(summary['valid'], 1)

    def test_two_invalid_rows_require_separate_approvals_and_both_bills(self):
        fixture = self.registration()
        base = self.review()['artifact']
        rows = []
        for n in (1, 2):
            events = [dict(base['events'][0], id=f'R34-D1-A-{n}-1', reserved_ms=n*10, settled_ms=n*10+5)]
            data = dict(base, trial=n, stop='external_invalid', success=False, dispatches=1, events=events,
                        trace_sha256=v.sha(bytes([n])), ledger_sha256=v.meter_digest(events),
                        fault_proof_sha256=v.sha(bytes([n+2])))
            row = fixture.record('trial', 'R34', 'A', 'linux', 'D1', data, n)
            if n == 2:
                row['replaces_sha256'] = rows[0]['sha256']
            rows.append(row)
            amendment = dict(position=terminal.POSITION, plan_sha256=self.m['plan_sha256'],
                             original_sha256=rows[0]['sha256'], authorization_sha256=v.sha(bytes([n+4])))
            if n == 2:
                fixture.flush()
                with self.assertRaises(ValueError):
                    v.next_trial(fixture.root, terminal.POSITION, self.launch, trial=3)
                amendment.update(trial=3, previous_sha256=row['sha256'])
            self.m['amendments'].append(amendment)
        fixture.flush()
        v.next_trial(fixture.root, terminal.POSITION, self.launch, trial=3)
        self.capture = self.exercise_batch(trial=3)
        with self.assertRaises(ValueError):
            self.review(trial=3, replaces_sha256=rows[0]['sha256'])
        success = self.review(trial=3, replaces_sha256=rows[1]['sha256'])
        for path, key in ((success['row']['artifact'], 'artifact'), (success['artifact']['trace'], 'trace')):
            (fixture.root/path).write_bytes(encode(success[key])+b'\n')
        fixture.rows.append(success['row'])
        fixture.flush()
        stats = v.verify(fixture.root)['summary']
        self.assertEqual((stats['started'], stats['invalid'], stats['valid'], stats['total_units']), (3, 2, 1, 32))
        self.assertEqual(stats['first_only']['units'], 8)
        with self.assertRaises(ValueError):
            v.next_trial(fixture.root, terminal.POSITION, self.launch, trial=3)

    def test_first_row_can_close_the_exact_temporary_journal(self):
        self.exercise_closure(archive=False)

    def test_approved_local_record_rechecks_before_mutation(self):
        self.exercise_closure(archive=True)

    def exercise_closure(self, *, archive):
        fixture = self.registration()
        position = terminal.POSITION
        private = fixture.root/'private'
        private.mkdir(mode=0o700)
        book = journal.create(private, self.m)
        with patch('time.time_ns', return_value=1000000) as now:
            refused = dict(terminal.OPEN, allowed=False)
            for _ in range(3):
                book.record_native(None, 1, refused)
            stream = None
            events = iter(self.events)
            for row in self.rows:
                if row['intent']['kind'] == 'model':
                    event = next(events)
                    now.return_value = event['reserved_ms']*1000000
                    book.reserve(position, event['id'], event['max_input'], event['max_output'])
                    now.return_value = event['settled_ms']*1000000
                    book.reconcile(event['id'], **{k: event[k] for k in ('input','hit','miss','output','charged','model')})
                now.return_value = row['at_ms']*1000000
                stream = book.record_native(stream, row['sequence'], row['intent'])
        self.rows = [r for r in book.native_intents(position) if r['stream'] == stream]
        self.events = book.events(position)
        result = self.review()
        if archive:
            from goal import diagnostic_record as record
            folder = private/'local'
            folder.mkdir()
            proposal = dict(result, proof=dict(synthetic=True))
            record.d.save(folder, 'retests.json', {})
            record.d.save(folder, 'proposal.json', proposal)
            digest = v.sha((folder/'proposal.json').read_bytes())
            output = fixture.root/'results.jsonl'
            original = output.read_bytes()
            with patch.object(record.d, 'ROOT', fixture.root.resolve()), \
                 patch.object(record.d, 'registered', side_effect=lambda: v.reviewed_history(fixture.root)), \
                 patch.object(record.d, 'assemble', return_value=proposal):
                with self.assertRaises(ValueError):
                    record.record(private, folder, position, 1, '0'*64)
                self.assertEqual(output.read_bytes(), original)
                self.assertFalse((fixture.root/result['row']['artifact']).exists())
                score = record.record(private, folder, position, 1, digest)
                self.assertEqual(score, result['score'])
                self.assertEqual(book.closed_history(), v.reviewed_history(fixture.root)[1])
                saved = output.read_bytes()
                with self.assertRaises(ValueError):
                    record.record(private, folder, position, 1, digest)
                self.assertEqual(output.read_bytes(), saved)
            return
        for path, key in ((result['row']['artifact'], 'artifact'), (result['artifact']['trace'], 'trace')):
            (fixture.root/path).write_bytes(encode(result[key])+b'\n')
        fixture.rows.append(result['row'])
        fixture.flush()
        report = v.verify(fixture.root)
        self.assertEqual(report['status'], 'PARTIAL')
        self.assertNotIn(position, report['missing'])
        self.assertEqual(report['summary']['total_units'], 16)
        path = fixture.root/result['artifact']['trace']
        original = path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'missing or unsafe evidence'):
            v.reviewed_history(fixture.root)
        path.write_bytes(encode(dict(result['trace'], turns=[])))
        with self.assertRaises(ValueError):
            v.reviewed_history(fixture.root)
        path.write_bytes(original)
        _, history = v.reviewed_history(fixture.root)
        book.close_reviewed(history)
        self.assertEqual(book.closed_history(), history)

    def test_replacement_requires_one_matching_amendment_and_reviewed_original(self):
        original = v.sha(b'original invalid artifact')
        amendment = dict(position=terminal.POSITION, plan_sha256=self.m['plan_sha256'],
                         original_sha256=original, authorization_sha256=v.sha(b'approval'))
        self.capture = self.exercise_batch(trial=2)
        for amendments in ([], [amendment, amendment], [dict(amendment, position='R34/D2/A')],
                           [dict(amendment, plan_sha256='c'*64)], [dict(amendment, authorization_sha256='')],
                           [dict(amendment, original_sha256='d'*64)]):
            self.m['amendments'] = amendments
            with self.subTest(amendments=amendments), self.assertRaises(ValueError):
                self.review(trial=2, replaces_sha256=original)
        self.m['amendments'] = [amendment]
        for kwargs in ({}, dict(trial=2), dict(replaces_sha256=original), dict(trial=2, replaces_sha256='d'*64)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.review(**kwargs)
        self.events[0]['id'] = 'R34-D1-A-1-1'
        with self.assertRaises(ValueError):
            self.review(trial=2, replaces_sha256=original)
        self.capture = self.exercise_batch()
        with self.assertRaises(ValueError):
            self.review(trial=2, replaces_sha256=original)
        with self.assertRaises(ValueError):
            self.review(replaces_sha256=original)

    def test_native_replacement_cannot_be_relabelled_after_assembly(self):
        original = v.sha(b'original invalid artifact')
        self.m['amendments'] = [dict(position=terminal.POSITION, plan_sha256=self.m['plan_sha256'],
                                     original_sha256=original, authorization_sha256=v.sha(b'approval'))]
        self.capture = self.exercise_batch(trial=2)
        result = self.review(trial=2, replaces_sha256=original)
        for change in ('digest', 'position', 'ids', 'trial'):
            trace, artifact = deepcopy(result['trace']), deepcopy(result['artifact'])
            if change == 'digest':
                trace['replaces_sha256'] = 'b'*64
            elif change == 'position':
                trace['native']['position'] = 'R34/D2/A'
            elif change == 'ids':
                trace['turns'][0]['event_id'] = artifact['events'][0]['id'] = 'R34-D1-A-1-1'
                trace['ledger_sha256'] = artifact['ledger_sha256'] = v.meter_digest(artifact['events'])
            else:
                trace['trial'] = artifact['trial'] = 1
            artifact['trace_sha256'] = v.object_digest(trace)
            with self.subTest(change=change), self.assertRaises(ValueError):
                diagnose.analyze(trace, artifact)

    def test_scope_requires_review_of_every_command_and_exact_intents(self):
        local, confirmed = [], {}
        for row in self.rows:
            item = row['intent']
            if item['kind'] == 'authorization':
                decision = self.votes[item['request']]
                local.append(dict(item, human=decision['manual'], mode=decision['mode']))
                confirmed[item['request']] = decision['confirmed_ms']
        self.assertEqual(native_evidence.decisions(local, self.rows, confirmed, {3: True}), self.votes)
        for review in ({}, {3: 1}, {3: None}, {3: True, 4: False}):
            with self.assertRaises(ValueError):
                native_evidence.decisions(local, self.rows, confirmed, review)
        local[-1]['arguments_sha256'] = 'a'*64
        with self.assertRaises(ValueError):
            native_evidence.decisions(local, self.rows, confirmed, {3: True})

    def test_later_edit_in_same_batch_supersedes_retest(self):
        self.capture['turns'][0]['calls'][2]['after_sha256'] = '8'*64
        self.end['changes']['4']['after_sha256'] = '8'*64
        result = self.review()
        self.assertFalse(result['score']['retested'])
        self.assertEqual(result['artifact']['events'][0]['edits'], 2)
        self.assertEqual(result['score']['first_edit_ms'], 35)

    def test_unrelated_commit_is_independent_failure(self):
        self.grade['rewards'] = fixtures.grade(self.task, False)
        result = self.review()
        self.assertTrue(result['artifact']['verified'])
        self.assertFalse(result['score']['success'])

    def test_no_delivery_requires_the_measured_nop_job(self):
        self.collect.update(status='no_commit', tip=self.boot['head'], tree=self.boot['tree'],
                            patch_sha256='', bundle_sha256='')
        with self.assertRaises(ValueError):
            self.review()
        for key in ('tip', 'ancestor', 'bundle_sha256'):
            del self.grade[key]
        self.grade.update(tree=self.boot['tree'], delivery='none', rewards=fixtures.grade(self.task, False),
                          patch_sha256=v.sha(b''))
        with self.assertRaises(ValueError):
            self.review()
        nop = self.grader['rows'][0]
        self.grade.update(job_sha256=nop['job_sha256'], initrd_sha256=nop['initrd_sha256'])
        result = self.review()
        self.assertFalse(result['score']['success'])
        self.assertFalse(result['artifact']['verified'])
        self.assertEqual(result['trace']['delivery']['outcome'], 'missing')

        self.check_public(result)
        for key, value in [('job_sha256', 'a'*64), ('tree', 'a'*40), ('guest_exit', 1),
                           ('rewards', fixtures.grade(self.task, True))]:
            bad = deepcopy(result)
            bad['artifact']['nop_receipt'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check_public(bad)

    def check_public(self, result):
        trace, data = result['trace'], result['artifact']
        proof = dict(intents_sha256=self.capture['native']['intents_sha256'])
        native_evidence.replay(self.m, data, trace, self.grader, proof)

    def test_replay_joins_public_grade_actions_and_hosted_intents(self):
        result = self.review()
        self.check_public(result)
        original = deepcopy(result)
        for fields, changes in [
                (result['artifact']['events'][0], dict(approvals=2, edits=0, repeated=1, retested=False,
                                                      elapsed_ms=36)),
                (result['artifact']['events'][1], dict(elapsed_ms=1)),
                (result['artifact']['collection'], dict(tree='d'*40, tip='c'*40)),
                (result['artifact'], dict(delivery='none', elapsed_ms=0, nop_receipt={})),
                (result['trace']['delivery'], dict(proof_sha256='d'*64, outcome='missing')),
                (result['trace']['native'], dict(unknown_effects=True, intents_sha256='a'*64, posts=3)),
                (result['trace']['commands']['4'], dict(mode='execute')),
                (result['trace']['votes']['3'], dict(retest=False, mode='deny', confirmed_ms=205)),
                (result['trace']['votes']['4'], dict(manual=False)),
                (result['trace'], dict(commands={}, votes={}, facts=[]))]:
            for key, value in changes.items():
                with self.subTest(key=key), patch.dict(fields, {key:value}), self.assertRaises(ValueError):
                    self.check_public(result)
        self.assertEqual(result, original)

    def test_mismatched_receipts_and_incomplete_disclosure_fail(self):
        for obj, changes in [
                (self.boot, dict(name='mu-b')), (self.launch, dict(scope_sha256='f'*64)),
                (self.receipt, dict(unmounted=False)), (self.receipt['guest'], dict(final_populated=1)),
                (self.collect, dict(tree='a'*40)), (self.grade, dict(base='a'*40)),
                (self.grade, dict(guest_exit=1)), (self.grade, dict(debug='private')),
                (self.grade, dict(checksum='a'*64)), (self.grade, dict(synthetic=True)),
                (self.capture['native'], dict(unknown_effects=True)), (self.capture['turns'][0], dict(raw='private')),
                (self.events[0], dict(settled=False)), (self.events[0], dict(synthetic=True)),
                (self.rows[2], dict(at_ms=190)), (self.votes[4], dict(mode='execute')),
                (self.votes[2], dict(retest=True)), (self.votes[2], dict(confirmed_ms=151)),
                (self.votes[3], dict(confirmed_ms=201)), (self.end['commands']['4'], dict(mode='execute')),
                (self.end['changes']['2'], dict(after_sha256='b'*64))]:
            with self.subTest(keys=list(changes)):
                saved = obj.copy()
                try:
                    obj.update(changes)
                    with self.assertRaises(ValueError):
                        self.review()
                finally:
                    obj.clear()
                    obj.update(saved)

    def test_no_implicit_authority_or_classification(self):
        for change in [dict(source='synthetic'), dict(pending=True), dict(cleanup=False),
                       dict(authorized=False), dict(isolated=False), dict(proof_sha256='')]:
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                self.review(clearance=dict(self.clearance, **change))
        for end in (160, 10101):
            with self.assertRaises(ValueError):
                self.review(ended_ms=end)
        for key in (0, 2, 4):
            with self.assertRaises(ValueError):
                self.review_without_vote(key)

    def review_without_vote(self, key):
        vote = self.votes.pop(key)
        try:
            self.review()
        finally:
            self.votes[key] = vote


if __name__ == '__main__':
    unittest.main()
