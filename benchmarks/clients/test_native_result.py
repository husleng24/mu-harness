"""Synthetic attempt.c stderr and private-journal shapes only. Never launch a client."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import native_result


def sha(data):
    return hashlib.sha256(data).hexdigest()


POSITION = 'R34/D1/A'
TASK = sha(b'public')
SUB = (b'SUBMISSION dispatched=1 api=0 ready=1 incomplete=0 cancelled=0 archive_error=0 '
       b'pending_unknown=0 check_error=0 settlement_error=0\n')
SESSION = b'SESSION error=0 dispatches=2 summaries=0 has_main=1\n'
HOST = (b'HOST kind=0 error=0 stage=4 kernel=0 finish=0 request=3 executed=0 '
        b'missing=0 archived=0 pending=0 generation=0\n')
BATCH = b'DECISION 1 0 0 -\nOBS 2 1 1 0 25\n'
DONE = b'DECISION 3 1 4 -\n'
END = (b'ATTEMPT stage=result seq=4 posts=2 replies=2 allowed=1 denied=0 '
       b'channel_failed=0 closed=1 completed=1\n')
RAW = SUB+SESSION+HOST+BATCH+DONE+END


def vote(seq, model, action, allow):
    return dict(position=POSITION, kind='authorization', seq=seq, request=model+action, model=model,
                action=action, name_sha256=sha(b'read_file' if action else b'open'),
                arguments_sha256=sha(b'{}') if action else TASK, allowed=allow)


def model(index, request, trial=1):
    return dict(position=POSITION, kind='model', request=request, id=f'R34-D1-A-{trial}-{index}', protocol='chat',
                client_sha256='a'*64, request_sha256='a'*64, reply_sha256='b'*64, wire_sha256='b'*64)


def rows(*intents):
    return [dict(sequence=i, stream=4, at_ms=i, intent=item)
            for i, item in enumerate(intents, 1)]


OPEN = vote(1, 0, 0, True)
FIRST = model(1, 1)
READ = vote(3, 1, 1, True)
SECOND = model(2, 3)
ROWS = rows(OPEN, FIRST, READ, SECOND)


def check(raw=RAW, code=0, counts=(2, 1, 0), history=ROWS, **changes):
    args = dict(position=POSITION, stream=4, requests=70, task_sha256=TASK)
    return native_result.check(raw, code, counts, history, **dict(args, **changes))


class NativeResult(unittest.TestCase):
    def test_mu_transport_control_has_a_distinct_id_namespace(self):
        position = 'R41/F/linux/transport'
        rows = deepcopy(ROWS)
        for row in rows:
            item = row['intent']
            item['position'] = position
        with self.assertRaises(ValueError):
            check(history=rows, position=position, extended=True)
        for row in rows:
            item = row['intent']
            if item['kind'] == 'model':
                item['id'] = item['id'].replace('R34-D1-A', position.replace('/', '-'))
        for policy in (False, True):
            self.assertEqual(check(history=rows, position=position, extended=policy)['state'], 'completed')
        with self.assertRaises(ValueError):
            check(history=rows, position='R41/T1/F', extended=False)

    def test_synthetic_serve_submission_and_reopened_journal_match(self):
        from goal import journal, test_attempt
        fixture = test_attempt.Attempt()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        counts = fixture.serve(vote=False)
        recovered = journal.Journal(fixture.root, fixture.plan).native_intents(POSITION)
        raw = RAW.replace(b'1 0 25', b'1 2 17').replace(b'allowed=1 denied=0', b'allowed=0 denied=1')
        result = check(raw, 0, counts, recovered, stream=1)
        self.assertEqual((result['state'], result['denied']), ('completed', 1))
        self.assertEqual(fixture.send.call_count, 2)
        self.assertNotIn('public', str(result))

    def test_completed_protocol_and_separate_observations(self):
        result = check()
        self.assertEqual(result['state'], 'completed')
        self.assertEqual(result['observations'], dict(ok=1, error=0, denied=0))
        self.assertEqual((result['allowed'], result['denied']), (1, 0))
        self.assertNotIn('success', result)
        self.assertNotIn('delivered', result)
        self.assertNotIn('DECISION', str(result))

    def test_replacement_requires_its_own_explicit_number_and_every_model_id(self):
        replacement = rows(OPEN, dict(FIRST, id='R34-D1-A-2-1'), READ, dict(SECOND, id='R34-D1-A-2-2'))
        result = check(history=replacement, trial=2)
        self.assertEqual(result['state'], 'completed')
        self.assertNotEqual(result['intents_sha256'], check()['intents_sha256'])
        with self.assertRaises(ValueError):
            check(history=replacement)
        for trial in (0, True, 2.0, '2', 3, None):
            with self.subTest(trial=trial), self.assertRaises(ValueError):
                check(history=replacement, trial=trial)
        for ident in ('R34-D1-A-1-2', 'R34-D1-A-2-1', 'R34-D2-A-2-2', 'R34-D1-A-2-02'):
            changed = deepcopy(replacement)
            changed[-1]['intent']['id'] = ident
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                check(history=changed, trial=2)

    def test_receipt_binds_journal_bytes_not_just_the_number_of_votes(self):
        changed = deepcopy(ROWS)
        changed[2]['intent']['arguments_sha256'] = sha(b'other approved arguments')
        self.assertNotEqual(check()['intents_sha256'], check(history=changed)['intents_sha256'])

    def test_initial_denial_is_not_a_dispatch_or_action(self):
        raw = (b'ATTEMPT stage=consent_denied seq=1 posts=0 replies=0 allowed=0 denied=0 '
               b'channel_failed=0 closed=1 completed=0\n')
        self.assertEqual(check(raw, 1, (0, 0, 0), rows(dict(OPEN, allowed=False)))['state'], 'consent_denied')
        with self.assertRaises(ValueError):
            check(raw, 1, (0, 0, 0), rows(OPEN))

    def test_model_refusal_is_distinct_from_denied_action(self):
        refused = RAW.replace(b'ready=1', b'ready=0').replace(b'finish=0', b'finish=1')
        refused = refused.replace(DONE, b'DECISION 3 2 0 -\n').replace(b'completed=1', b'completed=0')
        self.assertEqual(check(refused, 1)['state'], 'refused')
        with self.assertRaises(ValueError):
            check(refused, 0)
        denied = RAW.replace(b'1 0 25', b'1 2 17').replace(b'allowed=1 denied=0', b'allowed=0 denied=1')
        history = rows(OPEN, FIRST, dict(READ, allowed=False), SECOND)
        answer = check(denied, 0, (2, 0, 1), history)
        self.assertEqual((answer['state'], answer['observations']['denied']), ('completed', 1))
        with self.assertRaises(ValueError):
            check(denied.replace(b'1 2 17', b'1 0 17'), 0, (2, 0, 1), history)

    def test_guard_can_reject_before_or_after_vote(self):
        raw = RAW.replace(b'1 0 25', b'1 2 37')
        self.assertEqual(check(raw)['observations']['denied'], 1)
        before = raw.replace(b'seq=4', b'seq=3').replace(b'allowed=1', b'allowed=0')
        history = rows(OPEN, FIRST, SECOND)
        result = check(before, 0, (2, 0, 0), history)
        self.assertEqual((result['denied'], result['observations']['denied']), (0, 1))
        invalid = before.replace(b'1 2 37', b'1 1 25')
        self.assertEqual(check(invalid, 0, (2, 0, 0), history)['observations']['error'], 1)
        with self.assertRaises(ValueError):
            check(before.replace(b'1 2 37', b'1 0 37'), 0, (2, 0, 0), history)

    def test_budget_requires_full_batch_and_matching_barrier(self):
        host = HOST.replace(b'kind=0 error=0 stage=4', b'kind=1 error=7 stage=5').replace(b'finish=0', b'finish=-1')
        session = SESSION.replace(b'error=0 dispatches=2', b'error=3 dispatches=1')
        end = END.replace(b'seq=4 posts=2 replies=2', b'seq=3 posts=1 replies=1').replace(b'completed=1', b'completed=0')
        raw = SUB.replace(b'ready=1', b'ready=0')+session+host+BATCH+end
        args = (3, (1, 1, 0), ROWS[:-1])
        self.assertEqual(check(raw, *args, requests=1)['state'], 'budget')
        uncertain = raw.replace(b'pending_unknown=0', b'pending_unknown=1')
        self.assertEqual(check(uncertain, *args, requests=1)['state'], 'unknown')
        for bad in [raw.replace(b'request=3', b'request=2'), raw.replace(b'error=7', b'error=0'),
                    raw.replace(BATCH, b'DECISION 1 0 0 -\n')]:
            with self.assertRaises(ValueError):
                check(bad, *args, requests=1)
        with self.assertRaises(ValueError):
            check(raw, *args)

    def test_first_three_observation_groups_set_the_exact_generation(self):
        def finished(position, sizes, generation, **selection):
            records = [OPEN.copy()]
            history = []
            for index, size in enumerate(sizes, 1):
                origin = 2*index-1
                records.extend([model(index, origin), vote(2*index+1, origin, 1, True)])
                history.append(f'DECISION {origin} 0 0 -\nOBS {origin+1} {origin} 1 0 {size}\n')
            last, count = 2*len(sizes)+1, len(sizes)+1
            records.append(model(count, last))
            for record in records:
                record['position'] = position
                if 'id' in record:
                    record['id'] = record['id'].replace('R34-D1-A', position.replace('/', '-'))
            lines = (f'SESSION error=0 dispatches={count} summaries=0 has_main=1\n'
                     f'HOST kind=0 error=0 stage=4 kernel=0 finish=0 request={last} executed=0 '
                     f'missing=0 archived=0 pending=0 generation={generation}\n'+''.join(history)+
                     f'DECISION {last} 1 4 -\nATTEMPT stage=result seq={last+1} posts={count} replies={count} '
                     f'allowed={len(sizes)} denied=0 channel_failed=0 closed=1 completed=1\n')
            return check(SUB+lines.encode(), counts=(count, len(sizes), 0), history=rows(*records),
                         position=position, **selection)

        for sizes, expected in [([10000, 40, 40], 0), ([10000, 40, 40, 40], 1),
                                ([8192, 1, 1], 1), ([8193, 1, 1], 0),
                                ([32768, 16384, 16384], 0), ([32768, 16384, 16385], 1),
                                ([40, 10000, 40, 40], 2)]:
            for position, generation, selection in [
                    ('R40/D1/C', expected, {}), ('R40/V1/B', len(sizes)-2, {}),
                    ('R41/T1/F', expected, dict(extended=True)),
                    ('R41/T1/F', len(sizes)-2, dict(extended=False))]:
                self.assertEqual(finished(position, sizes, generation, **selection)['state'], 'completed')
                with self.assertRaises(ValueError):
                    finished(position, sizes, generation+1, **selection)
                if generation:
                    with self.assertRaises(ValueError):
                        finished(position, sizes, generation-1, **selection)
        for position, opts in [('R40/D1/C', dict(extended=False)), ('R41/T1/F', {}),
                               ('R39/D1/B', dict(extended=True)), ('R41/T1/F', dict(extended=1))]:
            with self.assertRaises(ValueError):
                finished(position, [40, 40, 40], 1, **opts)

    def test_all_seventy_full_batches_fit_and_last_barrier_costs_no_dispatch(self):
        history = [OPEN]
        lines = []
        for turn in range(70):
            request = 9*turn+1
            history.append(model(turn+1, request))
            lines.append(f'DECISION {request} 0 2000 -\n')
            for action in range(1, 9):
                history.append(vote(len(history)+1, request, action, True))
                lines.append(f'OBS {request+action} {request} {action} 0 2500\n')
        session = b'SESSION error=3 dispatches=70 summaries=0 has_main=1\n'
        host = (b'HOST kind=1 error=7 stage=5 kernel=0 finish=-1 request=631 executed=0 '
                b'missing=0 archived=0 pending=0 generation=67\n')
        end = (b'ATTEMPT stage=result seq=631 posts=70 replies=70 allowed=560 denied=0 '
               b'channel_failed=0 closed=1 completed=0\n')
        raw = SUB.replace(b'ready=1', b'ready=0')+session+host+''.join(lines).encode()+end
        result = check(raw, 3, (70, 560, 0), rows(*history))
        self.assertEqual((result['state'], result['observations']['ok']), ('budget', 560))
        with self.assertRaises(ValueError):
            check(raw.replace(b'OBS 630 622 8', b'OBS 630 622 7'), 3, (70, 560, 0), rows(*history))
        # Each whole group contributes 8*2500 bytes. C retains all three
        # initial groups and only the fourth request skips a projection.
        position = 'R40/V3/C'
        candidate = [dict(item, position=position) for item in history]
        for item in candidate:
            if 'id' in item:
                item['id'] = item['id'].replace('R34-D1-A', 'R40-V3-C')
        correct = raw.replace(b'generation=67', b'generation=66')
        self.assertEqual(check(correct, 3, (70, 560, 0), rows(*candidate), position=position)['state'], 'budget')
        with self.assertRaises(ValueError):
            check(raw, 3, (70, 560, 0), rows(*candidate), position=position)

    def test_validation_gap_does_not_renumber_second_vote(self):
        batch = b'DECISION 1 0 0 -\nOBS 2 1 1 1 25\nOBS 3 1 2 0 70\n'
        raw = RAW.replace(BATCH, batch).replace(b'request=3', b'request=4').replace(b'DECISION 3', b'DECISION 4')
        valid = rows(OPEN, FIRST, vote(3, 1, 2, True), model(2, 4))
        self.assertEqual(check(raw, history=valid)['observations'], dict(ok=1, error=1, denied=0))
        with self.assertRaises(ValueError):
            check(raw, history=rows(OPEN, FIRST, READ, model(2, 4)))

    def test_pre_transport_failure_is_a_decision_without_an_extra_post(self):
        sub = SUB.replace(b'ready=1', b'ready=0')
        host = HOST.replace(b'finish=0', b'finish=3')
        end = END.replace(b'seq=4 posts=2 replies=2', b'seq=3 posts=1 replies=1').replace(b'completed=1', b'completed=0')
        raw = sub+SESSION+host+BATCH+b'DECISION 3 3 54 request_capacity\n'+end
        result = check(raw, 1, (1, 1, 0), ROWS[:-1])
        self.assertEqual((result['state'], result['failure'], result['posts']), ('failed', 'request_capacity', 1))
        with self.assertRaises(ValueError):
            check(raw.replace(b'request_capacity', b'protocol'), 1, (1, 1, 0), ROWS[:-1])
        with self.assertRaises(ValueError):
            check(raw.replace(end, END.replace(b'completed=1', b'completed=0')), 1)

    def test_missing_execution_observation_or_cleanup_never_confirms_effects(self):
        host = (b'HOST kind=1 error=3 stage=3 kernel=0 finish=-1 request=2 executed=1 '
                b'missing=1 archived=0 pending=0 generation=0\n')
        end = END.replace(b'seq=4 posts=2 replies=2', b'seq=3 posts=1 replies=1').replace(b'completed=1', b'completed=0')
        raw = (SUB.replace(b'ready=1', b'ready=0')+SESSION.replace(b'dispatches=2', b'dispatches=1')
               +host+b'DECISION 1 0 0 -\n'+end)
        result = check(raw, 1, (1, 1, 0), ROWS[:-1])
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['observations']['ok'], 0)
        self.assertTrue(result['unknown_effects'])
        unclosed = RAW.replace(b'closed=1 completed=1', b'closed=0 completed=0')
        self.assertEqual(check(unclosed, 1)['state'], 'unknown')

    def test_reject_fake_completion_truncation_and_replayed_records(self):
        for bad in (RAW[:-1], RAW+END, RAW.replace(BATCH, BATCH+BATCH), RAW.replace(BATCH, b''),
                    RAW.replace(b'OBS 2', b'OBS 3'), RAW.replace(b'OBS 2', b'OBS 02'),
                    RAW.replace(b'pending_unknown=0', b'pending_unknown=1'), RAW.replace(b'closed=1', b'closed=0'),
                    RAW.replace(b'missing=0', b'missing=1'), RAW.replace(b'completed=1', b'completed=0'),
                    RAW.replace(b'kind=0', b'kind=1'), RAW.replace(b'posts=2', b'posts=1'),
                    RAW.replace(b'stage=4', b'stage=0'),
                    RAW.replace(b'1 0 25', b'1 0 32769'), RAW.replace(DONE, b'DECISION 3 1 65537 -\n'),
                    b'other\n'+RAW, b'X'*65536, bytearray(RAW)):
            with self.assertRaises(ValueError):
                check(bad)

    def test_wrong_stream_grant_or_receipt_rejected(self):
        for changes in (dict(position='R34/D2/A'), dict(stream=3), dict(stream=True), dict(requests=71),
                        dict(task_sha256='c'*64), dict(code=False), dict(counts=(2, True, 0))):
            with self.assertRaises(ValueError):
                check(**changes)
        for i, changes in ((0, dict(sequence=0)), (1, dict(stream=5)), (3, dict(at_ms=1)),
                           (2, dict(duplicate=True)), (3, dict(sequence=3))):
            bad = deepcopy(ROWS)
            bad[i].update(changes)
            with self.assertRaises(ValueError):
                check(history=bad)
        for i, changes in ((0, dict(allowed=1)), (1, dict(request=2)), (2, dict(seq=2)),
                           (2, dict(model=2)), (2, dict(action=2)), (3, dict(id=FIRST['id'])),
                           (3, dict(wire_sha256='9'*64)), (3, dict(protocol='responses'))):
            bad = deepcopy(ROWS)
            bad[i]['intent'].update(changes)
            with self.assertRaises(ValueError):
                check(history=bad)


if __name__ == '__main__':
    unittest.main()
