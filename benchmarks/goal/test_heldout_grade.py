"""Synthetic KVM receipts. No real archive, client, guest or sealed assignment."""
import base64
import unittest
from unittest.mock import patch

import grade
import heldout_grade as grader
from test_catalog import SyntheticInputs, write, change
from goal import catalog, holdout, seal
from goal.seal import v


class Heldout(SyntheticInputs, unittest.TestCase):
    def setUp(self):
        super().setUp()
        slot = 'V1'
        name = self.assignments[slot]['id']
        files = self.archive_data[name]
        files.update({'tests/'+n: n.encode() for n in ('test.sh', 'grader.py', 'test.patch')})
        self.pack()
        self.pin_lock()
        config = self.root/(name+'-config.json')
        change(config, config={'Env': ['HOME=/tmp']})
        digest = v.sha(config.read_bytes())
        change(self.root/(name+'-manifest.json'), config=dict(digest='sha256:'+digest, size=config.stat().st_size))
        change(self.root/slot/'disk.json', config_sha256=digest)
        result, _ = catalog.prepare(*self.args)
        draft, private = seal.prepare(self.manifest, result, self.assignments)
        draft.update(plan_sha256='0'*64, holdout_commitments=holdout.public_index(self.lock, draft['seed']))
        (self.root/'draft').mkdir()
        write(self.root/'draft/V.json', {slot: private[slot]})
        checks = {'R40/C/linux/candidate': {}}
        trials = {f'R40/D{i}/C': [dict(success=False)] for i in (1, 2, 3)}
        with patch.object(v, '_review', return_value=({}, draft, checks, trials, [])):
            self.spec = catalog.grader_input(self.root, self.lock, self.root, self.archive, slot)
        self.name = name
        self.patch = v.sha(b'observed patch')
        self.bundle = b'candidate object data'
        self.delivery = dict(base=self.spec['identity']['head'], tip='5'*40, tree='4'*40,
                             patch_sha256=self.patch, bundle_sha256=v.sha(self.bundle))

    def test_same_program_rejects_assignment_drift_and_keeps_oracle_separate(self):
        with self.assertRaises(ValueError):
            grade.material(self.archive, self.name)
        for mode in ('nop', 'oracle', 'commit'):
            kwargs = dict(delivery=self.delivery, bundle=self.bundle) if mode == 'commit' else {}
            job = grader.job(self.root, self.archive, self.spec, mode, **kwargs)
            self.assertEqual(b'reference.patch' in job, mode == 'oracle')
            self.assertEqual(b'candidate.bundle' in job, mode == 'commit')
            self.assertIn(b'/tests/test.sh', job)
        for field in ('checksum', 'image_sha256', 'prompt_sha256', 'verifier_sha256', 'start_sha256',
                      'input_sha256', 'f2p_total', 'p2p_total', 'slot', 'id'):
            value = 99 if field.endswith('_total') else '0'*64
            with self.subTest(field=field), self.assertRaises(ValueError):
                grader.job(self.root, self.archive, dict(self.spec, **{field: value}), 'nop')
        with self.assertRaises(ValueError):
            grader.job(self.root, self.archive, self.spec, 'nop', bundle=self.bundle)

    def test_receipt_needs_exact_program_boot_disk_counts_and_tree(self):
        for mode in ('nop', 'oracle', 'commit'):
            delivery = self.delivery if mode == 'commit' else None
            expected = dict(job_sha256='2'*64, initrd_sha256='3'*64)
            new = int(mode != 'nop')
            rewards = dict(f2p_total=1, f2p_passed=new, p2p_total=2, p2p_passed=2, reward=new)
            body = base64.b64encode(v.canonical(rewards).encode()).decode()
            identity = self.spec['identity']
            log = (f"JOB {'2'*64} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\nINITRD {'3'*64}\n"
                   "ARCH=x86_64 KERNEL=fixture NET=lo\nDISK=/dev/vda RO=1 SECTORS=1\n"
                   f"HEAD {identity['head']}\n{identity['tree']}\nCOLLECTED\n"
                   f"{self.patch if new else v.sha(b'')}  /mnt/logs/artifacts/model.patch\n"
                   f"VERIFIER_EXIT=0\nREWARD\n{body}\nEND_REWARD\nGUEST_EXIT=0\n").encode()
            row = grader.receipt(log, self.spec, mode, expected, delivery=delivery)
            self.assertEqual(row['task'], 'datacurve/'+v.object_digest(['id', self.name]))
            self.assertNotIn(self.name, v.canonical(row))
            self.assertEqual(row['rewards'], rewards)
            for token in (b'2'*64, b'3'*64, b'SECTORS=1', b'ACCEL_REQUEST=kvm',
                          identity['tree'].encode(), b'ARCH=x86_64'):
                with self.subTest(mode=mode, token=token), self.assertRaises(ValueError):
                    grader.receipt(log.replace(token, b'wrong'), self.spec, mode, expected, delivery=delivery)
            with self.assertRaises(ValueError):
                grader.receipt(log, dict(self.spec, p2p_total=4), mode, expected, delivery=delivery)
            if delivery:
                with self.assertRaises(ValueError):
                    grader.receipt(log, self.spec, mode, expected, delivery=dict(delivery, patch_sha256='1'*64))


if __name__ == '__main__':
    unittest.main()
