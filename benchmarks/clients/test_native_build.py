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

    def test_new_control_requires_matching_product_and_attempt_binaries(self):
        data = v.parse((audit.ROOT/'evidence/joint-kvm.json').read_bytes())
        product = dict(data['sources']['mu-b'], commit='c'*40, digest='b'*64)
        data['sources']['mu-b'] = product
        for row in data['controls']:
            if row['client'] == 'mu-b':
                row['version'] = product['commit']
        with self.assertRaises(ValueError):
            audit.measured_candidate(audit.ROOT, data, product, self.proof)
        data['builds']['mu-b'] = 'c'*64
        build = audit.measured_candidate(audit.ROOT, data, product, self.proof)
        self.assertEqual(build, dict(self.proof['B'], product=product, binary_sha256='c'*64))
        with self.assertRaises(ValueError):
            audit.check_joint.review(audit.ROOT/'evidence', data)
        for field, key, wrong in [('sources', 'mu-b', dict(product, digest='e'*64)),
                                  ('sources', 'mu-a', product), ('builds', 'mu-a', 'f'*64)]:
            changed = deepcopy(data)
            changed[field][key] = wrong
            with self.assertRaises(ValueError):
                audit.measured_candidate(audit.ROOT, changed, product, self.proof)
        data['controls'][2]['version'] = self.proof['B']['product']['commit']
        with self.assertRaises(ValueError):
            audit.measured_candidate(audit.ROOT, data, product, self.proof)

    def test_candidate_cannot_change_the_driver_or_relabel_b(self):
        manifest = deepcopy(self.manifest)
        base = self.proof['B']
        source = dict(base['product'], commit='c'*40, digest='b'*64)
        driver = dict(base, product=source, binary_sha256='c'*64)
        candidate = manifest['versions']['C'] = dict(commit=source['commit'], source_sha256=source['digest'],
            entry=base['entry'], arch=base['arch'], binary_sha256=driver['binary_sha256'],
            driver_build_sha256=v.object_digest(driver), driver=driver)
        self.assertEqual(v.check_candidate_build(manifest, self.proof), driver)
        for delta in (dict(uid=0), dict(inputs={}), dict(argv=base['argv'][:-1]),
                      dict(product=base['product']), dict(binary_sha256=base['binary_sha256']),
                      dict(product=dict(source, count=True)), dict(executable='/tmp/other')):
            changed = dict(driver, **delta)
            manifest['versions']['C'] = dict(candidate, driver=changed, driver_build_sha256=v.object_digest(changed),
                commit=changed['product']['commit'], source_sha256=changed['product']['digest'],
                binary_sha256=changed['binary_sha256'])
            with self.subTest(field=list(delta)), self.assertRaises(ValueError):
                v.check_candidate_build(manifest, self.proof)
        for field in ('commit', 'source_sha256', 'binary_sha256', 'arch', 'entry', 'driver_build_sha256'):
            manifest['versions']['C'] = dict(candidate, **{field: 'd'*len(candidate[field])})
            with self.subTest(field=field), self.assertRaises(ValueError):
                v.check_candidate_build(manifest, self.proof)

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
