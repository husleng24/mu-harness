"""Audit only public preparation and trial receipts. No private slots, images or accounts are opened."""
from copy import deepcopy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_goal as v

ROOT = Path(__file__).resolve().parents[2] / 'docs/acceptance/r34-r41'


class RegisteredInputs(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp) / 'round'
        shutil.copytree(ROOT, self.root)
        self.path = self.root / 'manifest.json'
        self.plan = v.parse(self.path.read_bytes())
        self.registry = self.root / 'evidence/registry.json'

    def test_measured_limit_is_required_for_a_frozen_output_setting(self):
        identity = self.plan['versions']['A']
        self.plan['policy'] = dict(max_tokens=393216)
        launch = {k: identity[k] for k in v.LAUNCH}
        launch['version_sha256'] = v.object_digest(identity)
        v.check_launch(self.plan, 'A', dict(launch, max_tokens=393216))
        for changed in (None, 4096, True):
            with self.assertRaises(ValueError):
                v.check_launch(self.plan, 'A', dict(launch, max_tokens=changed))

    def test_rehashed_final_matrix_still_needs_prior_tests_and_common_sources(self):
        index = self.root/'results.jsonl'
        rows = list(map(v.parse, index.read_bytes().splitlines()))
        (self.root/'summary.json').unlink(missing_ok=True)
        for platform, change, reason in [
            ('darwin', 'release', 'missing prior CTest'),
            ('linux', 'asan_store', 'missing prior CTest'),
            ('linux', 'added', 'incorrect CTest additions'),
            ('darwin', 'source_sha256', 'different final sources'),
            ('linux', 'files', 'different final sources'),
            ('linux', 'suite', 'different suite source'),
        ]:
            plan = deepcopy(self.plan)
            row, = [r for r in rows if r['artifact'] == 'evidence/f-'+platform+'.json']
            path = self.root/row['artifact']
            original = path.read_bytes()
            data = v.parse(original)
            if change in v.CTEST:
                # Rewrite both lists to agree. B Release and A Debug must
                # still catch the missing test independently of F.
                suite = data['details'][change]
                omitted = 'restricted_entry' if change == 'release' else suite['passed'][0]
                suite['passed'].remove(omitted)
                suite['total'] -= 1
                plan['inventory']['R41/F/'+platform][change].remove(omitted)
            elif change == 'added':
                data['added']['release'] = ['restricted_entry']
            elif change == 'source_sha256':
                data[change] = 'c'*64
            elif change == 'files':
                data[change] += 1
            else:
                data['details']['asan_tools']['source_sha256'] = 'e'*64
            raw = (v.canonical(data)+'\n').encode()
            path.write_bytes(raw)
            row['sha256'] = v.sha(raw)
            index.write_text(''.join(v.canonical(item)+'\n' for item in rows))
            self.path.write_text(v.canonical(plan))
            with self.subTest(platform=platform, change=change), self.assertRaisesRegex(ValueError, reason):
                v.evaluate(self.root)
            path.write_bytes(original)
            row['sha256'] = v.sha(original)

    def test_rehashed_non_delivery_cannot_change_grade_or_activity(self):
        index = self.root/'results.jsonl'
        rows = list(map(v.parse, index.read_bytes().splitlines()))
        row, = [r for r in rows if r['artifact'] == 'evidence/trial-r39-d2-b-1.json']
        path = self.root/row['artifact']
        original = path.read_bytes()
        self.assertEqual(v.parse(original)['collection']['status'], 'no_commit')
        v.evaluate(self.root)
        # Even before a final summary exists, recompute the delivery and
        # telemetry against the same trial's grader and trace.
        (self.root/'summary.json').unlink(missing_ok=True)
        for change, reason in [('job', 'unverified non-delivery'), ('score', 'different published grade'),
                               ('tree', 'unverified non-delivery'), ('approvals', 'different published activity'),
                               ('repeated', 'different published activity'), ('missing', 'missing or conflicting grade')]:
            data = v.parse(original)
            if change == 'job':
                data['nop_receipt']['job_sha256'] = 'e'*64
            elif change == 'score':
                data['nop_receipt']['rewards']['p2p_passed'] -= 1
            elif change == 'tree':
                data['collection']['tree'] = 'd'*40
            elif change == 'missing':
                del data['nop_receipt']
            else:
                data['events'][0][change] += 1
            raw = (v.canonical(data)+'\n').encode()
            path.write_bytes(raw)
            row['sha256'] = v.sha(raw)
            index.write_text(''.join(v.canonical(item)+'\n' for item in rows))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                v.evaluate(self.root)

    def test_missing_acquisition_receipt_stops_total_review_and_admission(self):
        self.registry.unlink()
        with self.assertRaisesRegex(ValueError, 'missing or unsafe evidence'):
            v.evaluate(self.root)
        with self.assertRaisesRegex(ValueError, 'missing or unsafe evidence'):
            v.next_trial(self.root, v.ORDER[0], {})

    def test_changed_holdout_identity_cannot_reuse_preparation(self):
        for item in ('slots', 'history_sha256', 'archive_sha256', 'seed'):
            plan = deepcopy(self.plan)
            lock = plan['holdout_commitments']
            if item == 'slots':
                lock[item]['T3'] = lock[item]['V1']
            else:
                lock[item] = 'f'*64
            self.assertNotEqual(v.plan_digest(self.plan), v.plan_digest(plan))
            self.path.write_text(v.canonical(plan))
            with self.assertRaisesRegex(ValueError, 'holdout'):
                v.evaluate(self.root)

    def test_rehashed_receipt_still_needs_the_exact_index_archive_and_approval(self):
        original = v.parse(self.registry.read_bytes())
        for change in (dict(index_sha256='e'*64), dict(archive_sha256='c'*64), dict(approval_sha256='d'*64),
                       dict(images=8), dict(missing_bytes=1), dict(verified_blobs=1), dict(architecture='linux/arm64')):
            raw = v.canonical(dict(original, **change)).encode()
            self.registry.write_bytes(raw)
            plan = deepcopy(self.plan)
            plan['sealed_preparation']['registry'] = dict(artifact='evidence/registry.json', sha256=v.sha(raw))
            if plan['plan_sha256']:
                self.path.write_text(v.canonical(plan))
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'changed frozen plan'):
                    v.evaluate(self.root)
                # Exercise the independent provenance checks even when the
                # altered acquisition is rehashed into this temporary plan.
                plan['plan_sha256'] = v.plan_digest(plan)
            self.path.write_text(v.canonical(plan))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'image acquisition'):
                v.evaluate(self.root)


if __name__ == '__main__':
    unittest.main()
