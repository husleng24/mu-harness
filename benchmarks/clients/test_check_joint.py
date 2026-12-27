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


if __name__ == '__main__':
    unittest.main()
