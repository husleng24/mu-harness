"""Exercise evidence correlation without replaying any model text or tools."""
from copy import deepcopy
import unittest

from diagnose import analyze, compare, counterevidence, digest, object_digest


def example():
    call = dict(action=1, tool_id='t1', proposal_sha256='b'*64, observation=2,
                status='ok', output_bytes=43)
    turns = [dict(request=1, event_id='req-1', input_sha256='a'*64, response_sha256='c'*64,
                  bytes=10, calls=[call]),
             dict(request=3, event_id='req-2', input_sha256='e'*64, response_sha256='d'*64,
                  bytes=60, calls=[])]
    return dict(kind='synthetic', task='counterexample', scope_sha256='1'*64,
                turns=turns, facts=[], delivery=None,
                stop=dict(kind='complete', request=3, dispatches=2, attempts=2, finish=0,
                          memory_error='none', host_error=0, host_api=0))


class Diagnosis(unittest.TestCase):
    def test_repeat_witnesses_distinguish_same_batch_from_observed_feedback(self):
        def call(n, status, shown):
            return dict(proposal_sha256='a'*64, observation=n, status=status, shown_request=shown)

        trace = dict(turns=[dict(request=1, calls=[call(2, 'ok', 4), call(3, 'denied', 4)]),
                            dict(request=4, calls=[call(5, 'ok', 6)]),
                            dict(request=6, calls=[]), dict(request=7, calls=[call(8, 'ok', 9)])])
        data = counterevidence(trace)
        self.assertEqual(data['trace_sha256'], object_digest(trace))
        self.assertEqual(data['turn_gaps'], [
            dict(gap=0, count=1, first=dict(origin=1, previous=2, decision=1, observation=3)),
            dict(gap=1, count=1, first=dict(origin=1, previous=3, decision=4, observation=5)),
            dict(gap=2, count=1, first=dict(origin=4, previous=5, decision=7, observation=8))])
        groups = data['groups']
        self.assertEqual({k: g['count'] for k, g in groups.items()},
                         dict(same_batch=1, denied_first_shown_in_repeating_turn=1, ok=1))
        self.assertEqual(groups['denied_first_shown_in_repeating_turn']['first'],
                         dict(origin=1, previous=3, decision=4, observation=5))
        self.assertEqual(groups['ok']['first']['previous'], 5)

    def test_fact_lifecycle_requires_positive_evidence(self):
        for states, reason in [([False], 'not_captured'), ([True, False], 'evicted'),
                               ([True, True, False], 'not_shown'), ([True, True, True, False], 'visible_unused'),
                               ([True, True, True, True], 'used'), ([], 'unknown'), ([None, False], 'unknown')]:
            row = example()
            row['facts'] = [dict(observation=2, request=3, proof_sha256='9'*64,
                                 **dict(zip(('captured','retained','shown','used'), states)))]
            self.assertEqual(analyze(row)['facts'][0]['classification'], reason)
        row['facts'][0].pop('proof_sha256')
        self.assertEqual(analyze(row)['facts'][0]['classification'], 'unknown')

    def test_unknown_is_not_a_memory_miss(self):
        row = example()
        row['turns'][0]['calls'][0]['status'] = 'denied'
        row['facts'] = [dict(observation=2, request=3, captured=False, proof_sha256='7'*64)]
        self.assertEqual(analyze(row)['facts'][0]['classification'], 'unknown')
        row['stop']['kind'] = 'other'
        self.assertEqual(analyze(row)['stop'], 'unknown')

    def test_pending_denial_missing_and_receipt(self):
        row = example()
        for status in ('denied', 'unconfirmed', 'unavailable'):
            row['delivery'] = dict(required='commit', outcome=status, proof_sha256='4'*64)
            self.assertNotEqual(analyze(row)['delivery'], 'missing')
        row['delivery'] = dict(required='commit', outcome='missing', proof_sha256='5'*64)
        self.assertEqual(analyze(row)['delivery'], 'missing')
        del row['delivery']['proof_sha256']
        self.assertEqual(analyze(row)['delivery'], 'unknown')

    def test_diagnostic_counters_disambiguate_exhaustion(self):
        row = example()
        row['turns'].pop()
        row['stop'].update(kind='request_capacity', request=3, attempts=1, finish=3,
                           error_sha256=digest(b'Chat request exceeds byte capacity before transmission'))
        self.assertEqual(analyze(row)['stop'], 'request_capacity')
        self.assertEqual(analyze(row)['last_decision'], 1)
        for field, bad in [('dispatches', 1), ('finish', 0), ('memory_error', 'budget'),
                           ('host_error', 1), ('error_sha256', '4'*64)]:
            changed = deepcopy(row)
            changed['stop'][field] = bad
            with self.assertRaises(ValueError):
                analyze(changed)
        row['stop'].update(kind='memory_budget', memory_error='budget', dispatches=1)
        self.assertEqual(analyze(row)['stop'], 'memory_budget')

    def test_id_order_and_correlation(self):
        for field, bad in [('request', 2), ('request', True), ('event_id', 'req-1')]:
            row = example()
            row['turns'][1][field] = bad
            with self.assertRaises(ValueError):
                analyze(row)
        row = example()
        row['facts'] = [dict(observation=2, request=1, captured=False, proof_sha256='0'*64)]
        with self.assertRaises(ValueError):
            analyze(row)
        row['facts'][0].update(request=3, retained=True)
        with self.assertRaises(ValueError):
            analyze(row)

    def test_link_retests_to_exact_revision(self):
        row = example()
        row['turns'][0]['calls'][0].update(before_sha256='1'*64, after_sha256='2'*64)
        self.assertIsNone(analyze(row)['retested'])
        row['turns'][0]['calls'].append(dict(action=2, tool_id='t2', proposal_sha256='a'*64,
                                            observation=3, status='ok', output_bytes=12, retest_sha256='2'*64))
        row['turns'][1]['request'] = row['stop']['request'] = 4
        self.assertTrue(analyze(row)['retested'])
        row['turns'][0]['calls'][1]['retest_sha256'] = '7'*64
        self.assertIsNone(analyze(row)['retested'])

    def test_no_cross_task_or_unlinked_autonomous_trace(self):
        left, right = example(), example()
        self.assertIsNone(compare(left, right)['first_difference'])
        right['turns'][0]['calls'][0]['proposal_sha256'] = '8'*64
        self.assertEqual(compare(left, right)['first_difference']['field'], 'proposal')
        for key, value in [('scope_sha256','9'*64), ('task','different'), ('kind','autonomous')]:
            with self.assertRaises(ValueError):
                compare(left, dict(right, **{key:value}))

    def test_different_approvals_or_starting_revisions_with_matching_results(self):
        for changes in [({'approved': True}, {'approved': False}),
                        (dict(before_sha256='1'*64, after_sha256='3'*64),
                         dict(before_sha256='2'*64, after_sha256='3'*64))]:
            with self.subTest(changes=changes):
                a, b = example(), example()
                for trace, change in zip((a, b), changes):
                    trace['turns'][0]['calls'][0].update(change)
                self.assertEqual(compare(a, b)['first_difference'],
                                 dict(turn=1, field='outcome', left=1, right=1))

    def test_one_sided_proof_does_not_imply_a_difference_or_hide_a_later_one(self):
        for proof, key in [(dict(shown_request=3, visible_output_sha256='f'*64), 'visible_output_sha256'),
                           (dict(approved=False), 'approved'),
                           (dict(before_sha256='1'*64, after_sha256='2'*64), 'before_sha256')]:
            with self.subTest(key=key):
                a, b = example(), example()
                a['turns'][0]['calls'][0].update(proof)
                self.assertIsNone(compare(a, b)['first_difference'])
                a['turns'][1]['input_sha256'] = '8'*64
                report = compare(a, b)
                self.assertEqual(report['first_difference'], dict(turn=2, field='input', left=3, right=3))
                self.assertEqual(report['first_evidence_gap'],
                                 dict(turn=1, action=1, field=key, missing='right'))

    def test_different_delivery_proofs_do_not_imply_different_outcomes(self):
        a, b = example(), example()
        for row, sha in [(a,'5'*64), (b,'8'*64)]:
            row['delivery'] = dict(required='commit', outcome='verified', proof_sha256=sha)
        self.assertIsNone(compare(a,b)['first_difference'])
        b['delivery']['outcome'] = 'missing'
        self.assertEqual(compare(a,b)['first_difference']['field'], 'delivery')

    def test_feedback_cannot_refer_to_future_missing_request(self):
        row = example()
        row['turns'][0]['calls'][0].update(shown_request=4, visible_output_sha256='7'*64)
        with self.assertRaises(ValueError):
            analyze(row)

    def test_autonomous_matches_existing_accounting_ids(self):
        identity = dict(kind='autonomous', source='live', version='A', task='D1', trial=1,
                        version_sha256='d'*64, ledger_sha256='b'*64)
        row = dict(example(), **identity)
        row['turns'][0]['calls'][0].update(status='denied', dispatched=False)
        with self.assertRaises(ValueError):
            analyze(row)
        artifact = dict(identity, stop='complete', trace_sha256=object_digest(row),
                        plan_sha256=row['scope_sha256'], events=[dict(id='req-1'),dict(id='req-2')])
        self.assertEqual(analyze(row, artifact)['last_decision'], 3)
        for change in (dict(trial=2), dict(trace_sha256='0'*64), dict(stop='external_invalid')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                analyze(row, dict(artifact, **change))
        row['turns'][0]['calls'][0]['simulated'] = True
        with self.assertRaises(ValueError):
            analyze(row, dict(artifact, trace_sha256=object_digest(row)))
        del row['turns'][0]['calls'][0]['simulated']
        with self.assertRaises(ValueError):
            analyze(row, dict(artifact, stop='timeout'))
        artifact['events'].reverse()
        with self.assertRaises(ValueError):
            analyze(row, artifact)


if __name__ == '__main__':
    unittest.main()
