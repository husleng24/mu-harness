"""Offline, retained KVM observations only."""
from copy import deepcopy
import shutil
import tempfile
import unittest
from pathlib import Path

import check_build as audit
from check_build import v


class NativeBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = v.parse((audit.ROOT / 'manifest.json').read_bytes())
        cls.proof = audit.reconstruct()

    def test_observed_launch_matches_registered_program(self):
        receipt = self.manifest['native_builds']
        self.assertEqual(self.proof, v.artifact(audit.ROOT, receipt['artifact'], receipt['sha256']))
        v.check_native_builds(self.manifest, self.proof)
        self.assertNotEqual(self.proof['A']['binary_sha256'], self.proof['B']['binary_sha256'])

    def test_total_audit_requires_original_control_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'round'
            shutil.copytree(audit.ROOT, root)
            self.assertEqual(v.evaluate(root)['summary']['results_sha256'], v.sha((root / 'results.jsonl').read_bytes()))
            for name in self.proof['observations']:
                path = root / 'evidence' / name
                raw = path.read_bytes()
                path.write_bytes(raw + b' ')
                with self.assertRaisesRegex(ValueError, 'artifact digest mismatch'):
                    v.evaluate(root)
                path.write_bytes(raw)
            self.assertNotEqual(v.plan_digest(self.manifest),
                                v.plan_digest(dict(self.manifest, native_builds={})))

    def test_wrong_build_inputs_are_not_launch_evidence(self):
        for tag in 'AB':
            row = self.proof[tag]
            for field, value in (('argv', row['argv'][:-1]), ('env', {}), ('inputs', {}),
                                 ('product', self.proof['B' if tag == 'A' else 'A']['product']),
                                 ('entry', 'mu run'), ('arch', 'aarch64')):
                with self.subTest(tag=tag, field=field), self.assertRaises(ValueError):
                    proof = deepcopy(self.proof)
                    proof[tag][field] = value
                    v.check_native_builds(self.manifest, proof)

    def test_neither_release_nor_fixed_probe_identifies_attempt(self):
        probes = v.parse((audit.ROOT / 'evidence/clients-kvm.json').read_bytes())
        for tag in 'AB':
            for program in (self.manifest['versions'][tag]['release']['binary_sha256'],
                            probes['builds']['mu-' + tag.lower()]):
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    plan = deepcopy(self.manifest)
                    plan['versions'][tag]['binary_sha256'] = program
                    v.check_native_builds(plan, self.proof)


if __name__ == '__main__':
    unittest.main()
