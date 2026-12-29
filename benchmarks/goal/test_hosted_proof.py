"""Synthetic publication shape only. The retained rehearsal may never count as live."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_goal as v
from goal import hosted_proof


class HostedProof(unittest.TestCase):
    def setUp(self):
        sample = v.parse((Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41/evidence/native-rehearsal.json')
                         .read_bytes())
        self.ready, self.link = sample['ready'], sample['linked']
        self.deployment = dict(branch='bench/r34-controls-01', base='1'*40, before='2'*40,
                               head=self.ready['head'], slot='D1', client='mu-a', tree='3'*40,
                               pin='a'*64, workflow_sha256='d'*64)
        self.data = dict(task='D1', version='A', launch_sha256='f'*64, receipt_sha256='c'*64, ledger_sha256='e'*64,
                         events=[dict(reserved_ms=800, settled_ms=900)])
        self.policy = dict(model='test', rates={'x': 3}, reserve_rates={'x': 4}, window=dict(start_ms=1, end_ms=1000))
        self.proof = dict(deployment=self.deployment, ready=self.ready, linked=self.link, boot_sha256='f'*64,
                          terms=dict(model='test', rates={'x': 3}, reserve_rates={'x': 4}, checked_ms=700),
                          receipt_sha256='c'*64, ledger_sha256='e'*64, intents_sha256='d'*64,
                          votes_sha256='1'*64, grants_sha256='8'*64)

    def check(self):
        self.data['proof_sha256'] = v.object_digest(self.proof)
        return hosted_proof.check(self.proof, self.data, self.policy)

    def test_only_registered_mu_pairings_have_trial_paths(self):
        for version in ('B', 'C'):
            self.assertEqual(hosted_proof.path('V1', version, 1),
                             f'evidence/hosted-v1-{version.lower()}-1.json')
        for slot, version in [('V1', 'A'), ('V4', 'B'), ('D3', 'Pi'), ('T1', 'C')]:
            with self.assertRaises(ValueError):
                hosted_proof.path(slot, version, 1)

    def test_disposal_does_not_imply_a_native_terminal(self):
        root = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'
        proof = v.parse((root/'evidence/hosted-d1-a-1.json').read_bytes())
        data = v.parse((root/'evidence/trial-r34-d1-a-1.json').read_bytes())
        policy = v.parse((root/'manifest.json').read_bytes())['policy']
        self.assertEqual(hosted_proof.interrupted(proof, data, policy), proof['job']['run'])
        for section, field, value in [
                ('job', 'wait', 'success'), ('job', 'clean', 'skipped'), ('trace', 'headers', 1),
                ('trace', 'terminal', 'completed'), ('trace', 'git_approvals', 1), ('trace', 'settled', 0),
                ('trace', 'last_observation', 'ok'), ('ready', 'mode', 'rehearsal')]:
            original = proof[section][field]
            proof[section][field] = value
            data.update(fault_proof_sha256=v.object_digest(proof), trace_sha256=v.object_digest(proof['trace']))
            with self.subTest(field=field), self.assertRaises(ValueError):
                hosted_proof.interrupted(proof, data, policy)
            proof[section][field] = original

    def test_external_gate_stop_needs_independent_page_and_intent_checks(self):
        root = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'
        proof = v.parse((root/'evidence/hosted-d1-c-1.json').read_bytes())
        data = v.parse((root/'evidence/trial-r40-d1-c-1.json').read_bytes())
        policy = v.parse((root/'manifest.json').read_bytes())['policy']
        self.assertEqual(hosted_proof.interrupted(proof, data, policy), proof['job']['run'])
        trace = proof['trace']
        pages = trace['public_pages']
        head = proof['job']['head']
        self.assertNotEqual(hosted_proof.check_window_probe(root, trace, data, head), proof['job']['run'])
        for forged in (dict(trace, control_sha256='a'*64), dict(trace, preflight_sha256='b'*64)):
            with self.assertRaises(ValueError):
                hosted_proof.check_window_probe(root, forged, data, head)
        with self.assertRaises(ValueError):
            hosted_proof.check_window_probe(root, trace, dict(data, binary_sha256='a'*64), head)
        for section, key, value in [
                (pages, 'final_bytes', [10, 10, 10]), (pages, 'reviewed_windows', []),
                (pages, 'intact_estimate', 0), (pages, 'observed_bytes', [[1], [1]]),
                (trace, 'missing_packet', False), (trace, 'frames', ['Diagnostic stopped ValueError']),
                (trace, 'final_intents', [[21, 'bash', True]]), (trace, 'sent', 47),
                (trace, 'git_approvals', 1), (trace, 'gate_sha256', '1'*64),
                (data, 'trial', 2), (proof['job'], 'clean', 'skipped')]:
            saved, section[key] = section[key], value
            data.update(fault_proof_sha256=v.object_digest(proof), trace_sha256=v.object_digest(trace))
            with self.subTest(key=key), self.assertRaises(ValueError):
                hosted_proof.interrupted(proof, data, policy)
            section[key] = saved

    def test_missed_body_after_denial_is_not_execution(self):
        root = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'
        proof = v.parse((root/'evidence/hosted-d1-a-1.json').read_bytes())
        data = v.parse((root/'evidence/trial-r34-d1-a-1.json').read_bytes())
        policy = v.parse((root/'manifest.json').read_bytes())['policy']
        proof['trace']['stopped_ms'] = proof['trace']['last_intent_ms']+60000
        data['elapsed_ms'] = proof['trace']['stopped_ms']-data['events'][0]['reserved_ms']
        def verify(**values):
            proof['trace'].update(values)
            data.update(fault_proof_sha256=v.object_digest(proof), trace_sha256=v.object_digest(proof['trace']))
            return hosted_proof.interrupted(proof, data, policy)
        with self.assertRaises(ValueError):
            verify(last_intent='bash')
        self.assertEqual(verify(last_allowed=False, partial_bytes=18711, body_timeout_s=60,
                                last_intent_ms=proof['trace']['stopped_ms']-60000),
                         proof['job']['run'])
        for bad in (dict(last_allowed=True), dict(partial_bytes=0), dict(body_timeout_s=15)):
            verify(last_allowed=False, partial_bytes=18711, body_timeout_s=60)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(**bad)
        with self.assertRaises(ValueError):
            verify(last_allowed=False, partial_bytes=18711, body_timeout_s=60,
                   last_intent_ms=proof['trace']['stopped_ms']-1)

    def test_calibration_needs_one_distinct_closed_endpoint_for_this_pair(self):
        pair = dict(rows=['nop', 'oracle'])
        proof = dict(deployment=dict(self.deployment, slot='T2', client='calibration', product='B'),
                     ready=dict(self.ready, mode='calibration'), linked=dict(self.link, mode='calibration'),
                     pair_sha256=v.object_digest(pair))
        self.assertEqual(hosted_proof.calibration(proof, 'T2', pair, selected='B'), self.ready['run'])
        with self.assertRaises(ValueError):
            hosted_proof.calibration(proof, 'T2', pair, selected='C')
        for wrong in (dict(proof, pair_sha256='1'*64), dict(proof, raw='extra'),
                      dict(proof, linked=dict(proof['linked'], cleanup=False)),
                      dict(proof, ready=dict(proof['ready'], mode='trial')),
                      dict(proof, deployment=dict(proof['deployment'], slot='V2'))):
            with self.assertRaises(ValueError):
                hosted_proof.calibration(wrong, 'T2', pair, selected='B')

    def test_same_guest_slot_cannot_substitute_another_product(self):
        for item in (self.ready, self.link):
            item['mode'] = 'trial'
        self.data.update(task='V1', version='C')
        self.deployment.update(client='mu-b', slot='V1', product='C')
        self.assertEqual(self.check(), self.ready['run'])
        self.deployment.update(product='B')
        with self.assertRaises(ValueError):
            self.check()
        del self.deployment['product']
        with self.assertRaises(ValueError):
            self.check()

    def test_final_proof_and_grader_are_linked_to_the_selected_build(self):
        self.deployment.update(slot='T1', client='mu-b', product='B')
        self.data.update(task='T1', version='F')
        for item in (self.ready, self.link):
            item['mode'] = 'trial'
        self.data['proof_sha256'] = v.object_digest(self.proof)
        self.assertEqual(hosted_proof.check(self.proof, self.data, self.policy, selected='B'), self.ready['run'])
        for wrong in ('C', None, 'F'):
            with self.assertRaises(ValueError):
                hosted_proof.check(self.proof, self.data, self.policy, selected=wrong)

    def test_batch_tree_is_client_and_grader_specific(self):
        from clients import hosted_job
        for item in (self.ready, self.link):
            item['mode'] = 'trial'
        for task, trial, tree in [('T1', 2, hosted_job.T1_BATCH), ('T1', 5, hosted_job.T1_BATCH),
                                  ('T2', 1, hosted_job.BATCH), ('T3', 1, hosted_job.BATCH)]:
            self.data.update(task=task, version='Codex', trial=trial)
            self.deployment.update(slot=task, client='codex', product='B', batch_tree_sha256=tree.hex())
            self.data['proof_sha256'] = v.object_digest(self.proof)
            hosted_proof.check(self.proof, self.data, self.policy, selected='B')
            with self.assertRaises(ValueError):
                hosted_proof.check(self.proof, dict(self.data, trial=6 if task == 'T1' else 5),
                                   self.policy, selected='B')
            for wrong in (None, hosted_job.FINAL['B'].hex()):
                self.deployment['batch_tree_sha256'] = wrong
                self.data['proof_sha256'] = v.object_digest(self.proof)
                with self.assertRaises(ValueError):
                    hosted_proof.check(self.proof, self.data, self.policy, selected='B')

    def test_actual_rehearsal_not_eligible(self):
        with self.assertRaises(ValueError):
            self.check()

    def test_conflicts_survive_rehashing(self):
        for item in (self.ready, self.link):
            item['mode'] = 'trial'
        self.assertEqual(self.check(), self.ready['run'])
        for target, key, wrong in [
                (self.link, 'head', '1'*40), (self.ready, 'job', 1), (self.link, 'client_sha256', '0'*64),
                (self.deployment, 'slot', 'D2'), (self.deployment, 'client', 'mu-b'),
                (self.link, 'cleanup', False), (self.link, 'tls', 'TLSv1.2'), (self.link, 'exchanges', 1),
                (self.proof, 'ledger_sha256', '3'*64), (self.proof, 'boot_sha256', 'b'*64),
                (self.proof['terms'], 'checked_ms', 850), (self.proof['terms'], 'model', 'other')]:
            saved = target[key]
            target[key] = wrong
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            target[key] = saved


if __name__ == '__main__':
    unittest.main()
