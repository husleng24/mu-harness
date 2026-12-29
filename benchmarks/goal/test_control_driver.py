"""Synthetic launch and no-commit grade fixtures. No hosted check or model request."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import control_driver as driver, test_native_evidence as evidence

v = driver.v


class Control(unittest.TestCase):
    def setUp(self):
        f = self.fixture = evidence.NativeEvidence()
        f.setUp()
        f.end.update(counts=[2, 1, 1])
        f.collect.update(status='no_commit', tree=f.boot['tree'], tip=f.boot['head'],
                         patch_sha256='', bundle_sha256='')
        for key in ('tip', 'ancestor', 'bundle_sha256'):
            del f.grade[key]
        nop = f.grader['rows'][0]
        f.grade.update(tree=f.boot['tree'], delivery='none', rewards=nop['rewards'], patch_sha256=v.sha(b''),
                       job_sha256=nop['job_sha256'], initrd_sha256=nop['initrd_sha256'])

    def test_diagnostic_job_cannot_certify_a_client(self):
        run = (None, None, 'B', dict(deployment=dict(diagnostic=True)))
        with patch.object(driver, 'endpoint', return_value=run), self.assertRaisesRegex(ValueError, 'diagnostic'):
            driver.review(None, None, 'Codex')

    def test_replay_rejects_a_probe_even_with_a_valid_endpoint(self):
        with patch.object(sys, 'path', sys.path.copy()):
            from goal import control_evidence
        job = dict(control=True, product='B', diagnostic=True)
        record = dict(hosted=dict(deployment=job), details=dict(transport={}), checks=dict(transport=True), control={})
        with patch.object(control_evidence.hosted_proof, '_endpoint', return_value='1'*11), \
                patch.object(v, 'final_product', return_value='B'), self.assertRaisesRegex(ValueError, 'misplaced'):
            control_evidence.check({}, 'Codex', record, {})

    def test_each_measured_entry_and_grade_belong_to_one_guest(self):
        f = self.fixture
        for version in ('F', 'Pi', 'Codex'):
            identity = f.m['versions'][version]
            entry = evidence.fixtures.launched(f.m, version)
            boot, flat = deepcopy(f.boot), dict(f.launch, **entry)
            boot.update(name=driver.CLIENT[version], binary_sha256=entry['binary_sha256'])
            if version == 'F':
                boot['builds']['mu-b'] = boot['binary_sha256']
            else:
                path = 'clients/pi/dist/bundle/cli.js' if version == 'Pi' else 'clients/codex/bin/codex'
                boot.update(config_sha256=identity['config_sha256'], entries={path: boot['binary_sha256']})
            receipt = deepcopy(f.receipt)
            receipt['guest']['builds'] = boot['builds']
            receipt['launch_sha256'] = v.object_digest(boot)
            driver.check(f.m, f.grader, version, flat, boot, receipt)
            for section, key, value in [('guest', 'final_populated', 1), ('collection', 'status', 'collected'),
                                        ('independent', 'job_sha256', '0'*64), ('end', 'counts', [2, 2, 0])]:
                bad = deepcopy(receipt)
                bad[section][key] = value
                with self.assertRaises(ValueError):
                    driver.check(f.m, f.grader, version, flat, boot, bad)
            boot.update(name='wrong')
            receipt.update(launch_sha256=v.object_digest(boot))
            with self.assertRaises(ValueError):
                driver.check(f.m, f.grader, version, flat, boot, receipt)


if __name__ == '__main__':
    unittest.main()
