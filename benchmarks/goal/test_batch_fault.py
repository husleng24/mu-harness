"""An interruption is neither a scored failure nor a reason to discard the cost."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import batch_fault as fault


class Interrupted(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'
        def read(name):
            return fault.v.parse((self.root/'evidence'/(name+'.json')).read_bytes())
        self.data = read('trial-r41-t1-codex-1')
        self.proof = read('hosted-t1-codex-1')
        self.plan = fault.v.parse((self.root/'manifest.json').read_bytes())

    def test_confirm_original_and_distinct_reproduction(self):
        self.assertEqual(len(set(fault.check(self.root, self.proof, self.data, self.plan))), 3)

    def test_no_unsupported_conclusions_or_missing_bills(self):
        for edits in (dict(trial=2), dict(version='Pi'), dict(delivery='none'), dict(events=[]),
                      dict(stop='budget'), dict(elapsed_ms=0), dict(task='T2'), dict(success=True)):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                fault.check(self.root, self.proof, dict(self.data, **edits), self.plan)

    def test_conversion_stopped_after_feedback_before_reservation(self):
        data, proof = [fault.v.parse((self.root/'evidence'/(name+'-t1-codex-2.json')).read_bytes())
                       for name in ('trial-r41', 'hosted')]
        self.assertEqual(fault.converter(self.root, proof, data, self.plan), '52316953438')
        for edit in (dict(trial=1), dict(delivery='none'), dict(events=[]), dict(verified=False),
                     dict(replaces_sha256='a'*64), dict(elapsed_ms=0)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                fault.converter(self.root, proof, dict(data, **edit), self.plan)
        proof['releases'][-1]['intent']['scope'] = 'git'
        data['fault_proof_sha256'] = fault.v.object_digest(proof)
        with self.assertRaises(ValueError):
            fault.converter(self.root, proof, data, self.plan)

    def test_saved_read_is_distinct_from_a_conversion_failure(self):
        data, proof = [fault.v.parse((self.root/'evidence'/(name+'-t1-codex-3.json')).read_bytes())
                       for name in ('trial-r41', 'hosted')]
        self.assertEqual(fault.saved_read(self.root, proof, data, self.plan), '52323266943')
        for edit in (dict(trial=2), dict(events=data['events'][:-1]), dict(cleanup=False),
                     dict(replaces_sha256='0'*64), dict(elapsed_ms=0)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                fault.saved_read(self.root, proof, dict(data, **edit), self.plan)
        proof['phase'] = 'outer_request_conversion'
        with self.assertRaises(ValueError):
            fault.saved_read(self.root, proof, dict(data, fault_proof_sha256=fault.v.object_digest(proof)), self.plan)

    def test_tail_loss_keeps_the_unconfirmed_execution_vote(self):
        data, proof = [fault.v.parse((self.root/'evidence'/(name+'-t1-codex-4.json')).read_bytes())
                       for name in ('trial-r41', 'hosted')]
        self.assertEqual(fault.saved_read(self.root, proof, data, self.plan), '52328670780')
        for edits in (dict(trial=3), dict(events=data['events'][:-1]), dict(cleanup=False),
                      dict(delivery='none'), dict(independent=True), dict(elapsed_ms=0)):
            with self.subTest(edits=edits.keys()), self.assertRaises(ValueError):
                fault.saved_read(self.root, proof, dict(data, **edits), self.plan)
        changed = deepcopy(proof)
        changed['releases'].pop()
        with self.assertRaises(ValueError):
            fault.saved_read(self.root, changed, dict(data, fault_proof_sha256=fault.v.object_digest(changed)),
                             self.plan)

    def test_parallel_read_rehearsal_is_not_trial_consent(self):
        pre, job = [fault.v.parse((self.root/'evidence'/(name+'.json')).read_bytes())
                    for name in ('transport-t1-codex-5', 'runner-codex-batch-5')]
        self.assertEqual(fault.parallel_preflight(self.root, pre, job), '52421100902')
        for section, edit in [('parallel_read', dict(parts=[3, 4, 5])),
                              ('parallel_read', dict(size=262143)),
                              ('parallel_read', dict(reply_sha256='f'*64)),
                              ('saved_read', dict(received_sha256='0'*64)),
                              ('saved_read', dict(injected_eofs=2)),
                              ('conversion', dict(plain_preserved=False))]:
            changed = deepcopy(pre)
            changed['review'][section].update(edit)
            changed['review_sha256'] = fault.v.object_digest(changed['review'])
            with self.subTest(section=section, edit=edit), self.assertRaises(ValueError):
                fault.parallel_preflight(self.root, changed, job)
        for edit in (dict(model_requests=1), dict(grade=dict(pre['grade'], p2p_passed=1403)),
                     dict(deployment=dict(pre['deployment'], before='1'*40)),
                     dict(linked=dict(pre['linked'], cleanup=False))):
            with self.subTest(field=list(edit)), self.assertRaises(ValueError):
                fault.parallel_preflight(self.root, dict(pre, **edit), job)
        changed = deepcopy(pre)
        del changed['review']['feedback']['call_2']
        changed['review_sha256'] = fault.v.object_digest(changed['review'])
        with self.assertRaises(ValueError):
            fault.parallel_preflight(self.root, changed, job)
        changed = deepcopy(job)
        for step in changed['steps']:
            if step[0] == 'Clear temporary test files':
                step[1] = 'skipped'
        with self.assertRaises(ValueError):
            fault.parallel_preflight(self.root, pre, changed)
        for edit in (dict(run_id=52326047205), dict(conclusion='cancelled'), dict(run_attempt=2)):
            with self.assertRaises(ValueError):
                fault.parallel_preflight(self.root, pre, dict(job, **edit))
        plan = deepcopy(self.plan)
        plan['amendments'] = [a for a in plan['amendments'] if a.get('trial') != 5]
        prior = fault.v.sha((self.root/'evidence/trial-r41-t1-codex-4.json').read_bytes())
        with self.assertRaises(ValueError):
            fault.v.check_replacement(plan, 'R41/T1/Codex', 5, prior)

    def test_rehashed_unrelated_proof_or_action(self):
        for changed in ('release', 'reproduction', 'control'):
            proof = deepcopy(self.proof)
            if changed == 'release':
                proof['releases'][-1]['intent']['allowed'] = True
            else:
                name = 'transport-t1-codex-2' if changed == 'control' else 'codex-batch-before'
                proof['inputs'][name] = 'd'*64
            with self.assertRaises(ValueError):
                fault.check(self.root, proof, dict(self.data, fault_proof_sha256=fault.v.object_digest(proof)), self.plan)


if __name__ == '__main__':
    unittest.main()
