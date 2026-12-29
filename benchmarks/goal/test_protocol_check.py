"""Paid protocol controls retain their bill and never count as task attempts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import protocol_check as pc

v = pc.v
ROOT = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'


class Protocol(unittest.TestCase):
    def setUp(self):
        self.plan = v.parse((ROOT/'manifest.json').read_bytes())
        self.data = v.parse((ROOT/'evidence/protocol.json').read_bytes())
        self.row, = [r for r in map(v.parse, (ROOT/'results.jsonl').read_bytes().splitlines())
                     if r['artifact'] == 'evidence/protocol.json']
        self.prior = [(pc.POSITION, 2, v.sha((ROOT/'evidence/trial-r41-t1-codex-2.json').read_bytes()), True, '')]

    def test_unissued_hold_not_usage_or_trial(self):
        pc.verify(ROOT, self.plan, self.prior, self.row, self.data)
        ledger = dict(units=0, requests=set())
        pc.account(self.data['events'], self.plan['policy'], ledger)
        self.assertEqual(ledger['requests'], {'R41-Codex-protocol-2'})
        self.assertEqual(ledger['units'], 109200)
        self.assertNotIn(v.PROTOCOL, v.ORDER)
        with self.assertRaises(ValueError):
            v.account(self.data['events'], self.plan['policy'], ledger)

    def test_no_release_of_other_holds_or_changed_charges(self):
        for index, edit in [(0, dict(reserved_ms=0)), (0, dict(proof_sha256='a'*64)), (0, dict(output=0)),
                            (1, dict(charged=0)), (1, dict(id='other')), (1, dict(settled=False))]:
            events = deepcopy(self.data['events'])
            events[index].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                pc.account(events, self.plan['policy'], dict(units=0, requests=set()))

    def test_no_skipped_protocol_or_reused_fault(self):
        bill = (v.PROTOCOL, 1, self.row['sha256'], False, '')
        self.assertEqual(v.previous_fault(self.prior+[bill], pc.POSITION, 3), self.prior[-1][2])
        for wrong in (self.prior, [bill], [bill, bill], self.prior+[bill, bill]):
            with self.assertRaises(ValueError):
                v.previous_fault(wrong, pc.POSITION, 3)

    def test_linked_preflight_cannot_discard_plaintext_or_reuse_batch(self):
        from goal import batch_fault
        item, = [a for a in self.plan['amendments'] if (a['position'], a.get('trial')) == (pc.POSITION, 3)]
        auth = v.artifact(ROOT, item['authorization'], item['authorization_sha256'])
        pre = v.artifact(ROOT, auth['preflight'], auth['preflight_sha256'])
        self.assertEqual(batch_fault.format_preflight(ROOT, item, auth, pre), '52320847605')
        for change in (dict(plain_preserved=False), dict(opaque_forwarded=True), dict(native_sha256='f'*64)):
            changed = deepcopy(pre)
            changed['review']['conversion'].update(change)
            changed['review_sha256'] = v.object_digest(changed['review'])
            with self.assertRaises(ValueError):
                batch_fault.format_preflight(ROOT, item, auth, changed)
        with self.assertRaises(ValueError):
            batch_fault.format_preflight(ROOT, item, dict(auth, preflight='evidence/transport-t1-codex-2.json'), pre)

    def test_saved_read_consent_binds_interruption_and_recovery(self):
        from goal import batch_fault
        item, = [a for a in self.plan['amendments'] if (a['position'], a.get('trial')) == (pc.POSITION, 4)]
        auth = v.artifact(ROOT, item['authorization'], item['authorization_sha256'])
        pre = v.artifact(ROOT, auth['preflight'], auth['preflight_sha256'])
        self.assertEqual(batch_fault.read_preflight(ROOT, item, auth, pre), '52326047205')
        for change in (dict(received_sha256='a'*64), dict(injected_eofs=0)):
            changed = deepcopy(pre)
            changed['review']['saved_read'].update(change)
            changed['review_sha256'] = v.object_digest(changed['review'])
            with self.assertRaises(ValueError):
                batch_fault.read_preflight(ROOT, item, auth, changed)
        v.check_replacement(self.plan, pc.POSITION, 4, item['previous_sha256'])
        for trial, digest in ((4, item['original_sha256']), (5, item['previous_sha256'])):
            with self.assertRaises(ValueError):
                v.check_replacement(self.plan, pc.POSITION, trial, digest)
        self.plan['amendments'].remove(item)
        with self.assertRaises(ValueError):
            v.check_replacement(self.plan, pc.POSITION, 4, item['previous_sha256'])

    def test_no_reused_approval_or_modified_observation(self):
        for edit in [dict(body_sha256='b'*64), dict(shape=[{}]), dict(shape=[])]:
            changed = deepcopy(self.data)
            changed['observations'][0].update(edit)
            with self.assertRaises(ValueError):
                pc.verify(ROOT, self.plan, self.prior, self.row, changed)
        with self.assertRaises(ValueError):
            pc.verify(ROOT, self.plan, [], self.row, self.data)

    def test_parallel_rehearsal_requires_a_distinct_amendment(self):
        from goal import hosted_proof
        # Exercise the admission check in memory. Never publish test consent or open a ledger.
        plan = self.plan
        plan['amendments'] = [a for a in plan['amendments'] if a.get('trial') != 5]
        prior, = [a for a in plan['amendments'] if a.get('trial') == 4 and a['position'] == pc.POSITION]
        digest = v.sha(v.evidence_bytes(ROOT, 'evidence/trial-r41-t1-codex-4.json'))
        preflight = 'evidence/transport-t1-codex-5.json'
        proof = dict(position=pc.POSITION, trial=5, previous_sha256=digest, original_sha256=prior['original_sha256'],
                     plan_sha256=plan['plan_sha256'], approval_sha256=plan['approval']['sha256'],
                     total_units=plan['policy']['total_units'], consent='unit test only',
                     preflight=preflight, preflight_sha256=v.sha(v.evidence_bytes(ROOT, preflight)),
                     job_sha256=v.sha(v.evidence_bytes(ROOT, 'evidence/runner-codex-batch-5.json')))
        entry = dict(prior, trial=5, previous_sha256=digest, authorization='evidence/unit-test-only.json',
                     authorization_sha256=v.sha(v.canonical(proof).encode()))
        read = v.evidence_bytes

        def check(**edits):
            raw = v.canonical(dict(proof, **edits)).encode()
            def fixture(root, path):
                return raw if path == entry['authorization'] else read(root, path)
            with patch.object(v, 'evidence_bytes', fixture):
                return hosted_proof.amendment(ROOT, plan, dict(entry, authorization_sha256=v.sha(raw)))

        with self.assertRaises(ValueError):
            v.check_replacement(plan, pc.POSITION, 5, digest)
        plan['amendments'].append(entry)
        v.check_replacement(plan, pc.POSITION, 5, digest)
        self.assertEqual(check(), '52421100902')
        old = v.artifact(ROOT, prior['authorization'], prior['authorization_sha256'])
        for edits in (dict(consent=''), dict(previous_sha256=prior['previous_sha256']),
                      dict(preflight=old['preflight'], preflight_sha256=old['preflight_sha256'],
                           job_sha256=old['job_sha256']),
                      dict(job_sha256='0'*64), dict(trial=4), dict(total_units=proof['total_units']+1)):
            with self.subTest(fields=list(edits)), self.assertRaises(ValueError):
                check(**edits)
        plan['amendments'].append(dict(entry, trial=6, authorization_sha256='1'*64, previous_sha256='2'*64))
        with self.assertRaises(ValueError):
            v.amendment_links(plan)


if __name__ == '__main__':
    unittest.main()
