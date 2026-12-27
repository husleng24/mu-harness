"""Negative checks over published synthetic receipts, without accessing a guest or service."""
from copy import deepcopy
from pathlib import Path
import unittest

import check_joint as audit


class Hosted(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[2] / 'docs/acceptance/r34-r41/evidence'
        self.data = audit.v.parse((self.root / 'joint-kvm.json').read_bytes())

    def test_retain_only_the_separate_file_control(self):
        result = audit.review(self.root, self.data)
        self.assertEqual(result['simulated_units'], 396)
        self.assertEqual(result['settled'], 12)
        self.assertIs(result['external_inference'], False)

    def test_edit_audit_requires_every_case_and_the_same_builds(self):
        data = deepcopy(self.data)
        data.update(kind='native_edit_control', synthetic=True, simulated_requests=12, controls=[],
                    base_entries=20, base_sha256='b'*64, initrd_sha256='e'*64, log_sha256='f'*64)
        for i, tag in enumerate(('mu-a-no', 'mu-a-yes', 'mu-b-no', 'mu-b-yes')):
            yes = tag.endswith('yes')
            data['controls'].append(dict(case=tag, requests=3, allowed=1+int(yes), denied=int(not yes),
                                         write_status='ok' if yes else 'denied',
                                         read_status='ok' if yes else 'error', read_code='none' if yes else 'read_open',
                                         created=int(yes), request_sha256=[c*64 for c in 'abc'],
                                         reply_sha256=[str(i)*64, 'd'*64, 'e'*64]))
        self.assertEqual(audit.review_edits(self.data, data), 4)
        for altered in [dict(data, controls=data['controls'][1:]), dict(data, builds={}),
                        dict(data, unmounted=False), dict(data, synthetic=False),
                        dict(data, controls=list(reversed(data['controls'])))]:
            with self.assertRaises(ValueError):
                audit.review_edits(self.data, altered)
        data['controls'][1]['reply_sha256'][0] = data['controls'][0]['reply_sha256'][0]
        with self.assertRaises(ValueError):
            audit.review_edits(self.data, data)

    def test_reject_changed_project_client_budget_or_ownership(self):
        for keys, value in [
            (['identity', 'head'], 'a'*40), (['disk', 'bytes'], 512),
            (['unmounted'], False), (['project_uid'], 1000), (['submission_checks'], []),
            (['controls', 6, 'feedback'], False), (['controls', 2, 'config_sha256'], 'a'*64),
            (['controls', 7, 'client_exit'], 0), (['builds', 'mu-a'], self.data['builds']['mu-b']),
            (['entries', 'clients/bin/node'], 'b'*64), (['model_requests'], 1),
            (['offline_ledger', 'pending'], 1), (['offline_ledger', 'synthetic'], False),
            (['offline_ledger', 'receipts', 4, 'reply_sha256'], 'c'*64),
            (['offline_ledger', 'events', 5, 'charged'], 0)]:
            data = deepcopy(self.data)
            item = data
            for part in keys[:-1]:
                item = item[part]
            item[keys[-1]] = value
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                audit.review(self.root, data)


    def test_deliveries_are_bound_to_votes_collection_and_distinct_graders(self):
        prior = audit.v.parse((self.root / 'edits-kvm.json').read_bytes())
        evidence = audit.v.parse((self.root / 'delivery-kvm.json').read_bytes())
        self.assertEqual(audit.review_delivery(self.root, prior, evidence), (4, 2))
        for path, value in [
            (['model_requests'], 16), (['base_sha256'], 'a'*64), (['collector_uid'], 1010),
            (['controls', 0, 'collection'], 'collected'), (['controls', 0, 'tip'], 'a'*40),
            (['controls', 1, 'independent', 'rewards', 'p2p_passed'], 1403),
            (['controls', 1, 'independent', 'rewards', 'reward'], 1),
            (['controls', 1, 'independent', 'bundle_sha256'], 'b'*64),
            (['controls', 3, 'receipt_sha256'], 'c'*64),
            (['controls', 3, 'independent', 'log_sha256'], evidence['controls'][1]['independent']['log_sha256']),
            (['controls', 3, 'independent', 'elapsed_ms'], 1800000)]:
            data = deepcopy(evidence)
            target = data
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.review_delivery(self.root, prior, data)


if __name__ == '__main__':
    unittest.main()
