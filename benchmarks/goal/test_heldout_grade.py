"""Synthetic KVM receipts. No real archive, client, guest or sealed assignment."""
import base64
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import grade
import runner_export
import runner_holdout as runner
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
        self.public = dict(draft, policy=dict(accelerator='kvm'))
        self.name = name
        self.patch = v.sha(b'observed patch')
        self.bundle = b'candidate object data'
        self.delivery = dict(base=self.spec['identity']['head'], tip='5'*40, tree='4'*40,
                             patch_sha256=self.patch, bundle_sha256=v.sha(self.bundle))

    def test_exported_helpers_match_without_private_catalog_or_desktop_imports(self):
        overlay = self.root/'overlay'
        with patch.object(runner_export, 'controls', return_value={}):
            runner_export.export(overlay)
        package = overlay/'benchmarks/goal'
        shutil.copyfile(grader.__file__, package/'heldout_grade.py')
        # Only the existing public checkout's two constants are needed.
        for rel, content in [('harbor/smoke.py', f'DEEP = {seal.smoke.DEEP!r}'),
                             ('live/deep_swe.py', 'class runner:\n    DEEP_SWE = {}')]:
            path = package.parent/rel
            path.parent.mkdir()
            path.write_text(content)
        for path in overlay.rglob('*.py'):
            self.assertNotIn(self.name.encode(), path.read_bytes())
        code = """from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import heldout_grade as g
assert not hasattr(g.catalog, 'grader_input') and 'goal.holdout' not in sys.modules
spec = g.v.parse(sys.stdin.buffer.read())
for mode in ('nop', 'oracle'):
    print(g.v.sha(g.job(Path('.'), Path('archive'), spec, mode)))
"""
        expected = [v.sha(grader.job(self.root, self.archive, self.spec, mode)) for mode in ('nop', 'oracle')]
        raw = subprocess.check_output([sys.executable, '-IB', '-c', code, str(package)],
                                      input=v.canonical(self.spec).encode(), cwd=self.root, env={}, timeout=15)
        self.assertEqual(raw.decode().splitlines(), expected)

    def test_only_affected_grader_supplies_guest_loopback_for_all_outcomes(self):
        for mode in ('nop', 'oracle', 'commit'):
            kwargs = dict(delivery=self.delivery, bundle=self.bundle) if mode == 'commit' else {}
            original = grader.job(self.root, self.archive, dict(self.spec, slot='V2'), mode, **kwargs)
            actual = grader.job(self.root, self.archive, self.spec, mode, **kwargs)
            copy = b'cp /etc/hosts /mnt/etc/hosts'
            self.assertEqual(actual.count(copy), 1)
            self.assertIn(b'test ! -L /mnt/etc/hosts', actual)
            self.assertLess(actual.index(copy), actual.index(b'inside /bin/bash'))
            self.assertEqual(actual.replace(grade.LOOPBACK.encode(), b''), original)
            self.assertIn(b'test "$(ls /sys/class/net)" = lo', actual)
            self.assertNotIn(b'resolv.conf', actual)

    def test_only_t1_releases_the_temporary_collection_clone_before_testing(self):
        for mode in ('nop', 'oracle', 'commit'):
            kwargs = dict(delivery=self.delivery, bundle=self.bundle) if mode == 'commit' else {}
            build = lambda slot: grader.job(self.root, self.archive, dict(self.spec, slot=slot), mode, **kwargs)
            original = build('V2')
            self.assertEqual(build('T2'), original)
            self.assertEqual(build('T3'), original)
            actual = build('T1')
            self.assertIn(b'mount -t tmpfs -o size=6g,nodev,nosuid tmpfs /mnt', actual)
            if mode == 'nop':
                self.assertEqual(actual, original)
                continue
            self.assertEqual(actual.count(b'rm -rf -- "$review"'), 1)
            self.assertLess(actual.index(b'git diff --binary' if mode == 'oracle' else b'diff --binary'),
                            actual.index(b'rm -rf -- "$review"'))
            self.assertLess(actual.index(b'test "$after" -gt "$before"'), actual.index(b'echo COLLECTED'))
            self.assertEqual(actual.split(b'echo COLLECTED')[1], original.split(b'echo COLLECTED')[1])
            self.assertIn(b'test ! -L "$review"', actual)
            self.assertIn(b'test ! -e "$review"', actual)
            self.assertEqual(actual.count(b'mktemp -d /tmp/collect.XXXXXXXX'), 1)
            subprocess.run(['sh', '-n'], input=actual, check=True)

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

    def test_kvm_pair_closes_each_guest_and_removes_task_before_return(self):
        folder = self.root/'runner'
        folder.mkdir(mode=0o700)
        launches = []

        def provision(project, spec, *, prepared):
            self.assertIsNone(prepared)
            (project/'input.disk').write_bytes((self.root/'V1/input.disk').read_bytes())
            (project/'input.disk').chmod(0o400)
            return self.root, self.archive

        def execute(project, jobflag, script, diskflag, disk, expect, pin, *, timeout):
            self.assertEqual((jobflag, diskflag, expect, timeout), ('--job', '--disk', '--expect-initrd', 1800))
            self.assertEqual(script.parent.parent, project)
            self.assertEqual(disk, project/'input.disk')
            self.assertEqual(pin, v.sha(script.read_bytes()))
            launches.append(script.name)
            solved = int(script.name == 'oracle.job')
            scores = dict(f2p_total=1, f2p_passed=solved, p2p_total=2, p2p_passed=2, reward=solved)
            body = base64.b64encode(v.canonical(scores).encode()).decode()
            return (f"JOB {pin} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\nINITRD {pin}\n"
                    "ARCH=x86_64 KERNEL=fixture NET=lo\nDISK=/dev/vda RO=1 SECTORS=1\nPREPARE\nUNPACKED\n"
                    f"HEAD {self.spec['identity']['head']}\n{self.spec['identity']['tree']}\nCOLLECTED\n"
                    f"{self.patch if solved else v.sha(b'')}  /mnt/logs/artifacts/model.patch\n"
                    f"VERIFIER_EXIT=0\nREWARD\n{body}\nEND_REWARD\nGUEST_EXIT=0\n").encode()

        with patch.object(runner, 'provision', side_effect=provision), \
                patch.object(runner, 'initrd', side_effect=lambda project, script, sectors: v.sha(script)), \
                patch.object(runner.runner_grade, 'execute', side_effect=execute) as run:
            with patch.object(runner, 'require_guest', side_effect=ValueError):
                with self.assertRaises(ValueError):
                    runner.measure(folder, self.spec)
                run.assert_not_called()
            with patch.object(runner, 'require_guest'):
                raw = runner.measure(folder, self.spec)
                result = catalog.grader_result(self.public, self.spec, raw)
                self.assertEqual(result, v.parse(raw))
                nop, oracle = result['rows']
                corrupt = [dict(result, label=self.name), dict(result, rows=[oracle, nop]),
                           dict(result, identity=dict(result['identity'], tree='f'*40))]
                for field in (dict(elapsed_ms=1_800_000), dict(accelerator='tcg'), dict(job_sha256=nop['job_sha256']),
                              dict(rewards=dict(oracle['rewards'], p2p_passed=1)),
                              dict(rewards=dict(oracle['rewards'], info=self.name)), dict(debug=self.name)):
                    corrupt.append(dict(result, rows=[nop, dict(oracle, **field)]))
                for item in corrupt:
                    with self.assertRaises(ValueError):
                        catalog.grader_result(self.public, self.spec, v.canonical(item).encode())
                with self.assertRaises(ValueError):
                    catalog.grader_result(self.public, dict(self.spec, slot='T1'), raw)
                self.assertEqual(launches, ['nop.job', 'oracle.job'])
                self.assertEqual([row['rewards']['reward'] for row in result['rows']], [0, 1])
                self.assertNotIn(self.name, v.canonical(result))
                self.assertEqual(list(folder.iterdir()), [])
                run.side_effect = ValueError
                with self.assertRaises(ValueError):
                    runner.measure(folder, self.spec)
                self.assertEqual(run.call_count, 3)
                self.assertEqual(list(folder.iterdir()), [])
                run.side_effect = execute
                with patch.object(runner.time, 'monotonic_ns', side_effect=[0, 1800*10**9]), \
                        self.assertRaisesRegex(ValueError, 'late grading guest'):
                    runner.measure(folder, self.spec)
                self.assertEqual(run.call_count, 4)
                self.assertEqual(list(folder.iterdir()), [])

    def test_one_private_trial_grades_only_the_frozen_pair(self):
        project = self.root/'V1'
        cache = project/'commit-grader'
        cache.mkdir()
        shutil.copyfile(self.archive, cache/'archive.tar.gz')
        for tag in ('manifest', 'config'):
            source = self.root/(self.name+'-'+tag+'.json')
            shutil.copyfile(source, cache/source.name)
        identity = self.spec['identity']
        write(project/'project.json', {k: identity[k] for k in ('head', 'tree', 'disk_sha256')})
        prompt, facts = runner.launch_input(project, self.spec)
        self.assertEqual(prompt, self.archive_data[self.name]['instruction.md'])
        self.assertEqual(facts, {k:self.spec[k] for k in v.TASK_DIGESTS})
        with self.assertRaises(ValueError):
            runner.launch_input(project, dict(self.spec, prompt_sha256='0'*64))
        launches = []

        def execute(folder, jobflag, script, diskflag, disk, expect, pin, *, timeout):
            self.assertEqual((folder, disk, timeout), (project, project/'input.disk', 1800))
            self.assertEqual(pin, v.sha(script.read_bytes()))
            launches.append(script.name)
            changed = script.name == 'commit.job'
            rewards = dict(f2p_total=1, f2p_passed=int(changed), p2p_total=2, p2p_passed=2, reward=int(changed))
            body = base64.b64encode(v.canonical(rewards).encode()).decode()
            return (f"JOB {pin} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\nINITRD {pin}\n"
                    "ARCH=x86_64 KERNEL=fixture NET=lo\nDISK=/dev/vda RO=1 SECTORS=1\nPREPARE\nUNPACKED\n"
                    f"HEAD {identity['head']}\n{identity['tree']}\nCOLLECTED\n"
                    f"{self.patch if changed else v.sha(b'')}  /mnt/logs/artifacts/model.patch\n"
                    f"VERIFIER_EXIT=0\nREWARD\n{body}\nEND_REWARD\nGUEST_EXIT=0\n").encode()

        with patch.object(runner, 'require_guest'), \
                patch.object(runner, 'initrd', side_effect=lambda project, script, sectors: v.sha(script)), \
                patch.object(runner.runner_grade, 'execute', side_effect=execute) as run:
            for delivery, bundle in ((self.delivery, None), (None, self.bundle), (self.delivery, b'other')):
                with self.assertRaises(ValueError):
                    runner.evaluate(project, self.spec, delivery, bundle)
            run.assert_not_called()
            for delivery, bundle in ((None, None), (self.delivery, self.bundle)):
                proof = runner.evaluate(project, self.spec, delivery, bundle)
                self.assertEqual(proof['task'], 'V1')
                self.assertNotIn(self.name, v.canonical(proof))
                self.assertEqual(proof['delivery'], 'commit' if delivery else 'none')
                self.assertEqual(proof['rewards']['reward'], int(bool(delivery)))
                if delivery:
                    self.assertTrue(proof['ancestor'])
                    self.assertEqual({k:proof[k] for k in delivery}, delivery)
                else:
                    self.assertEqual(proof['tree'], identity['tree'])
            self.assertEqual(launches, ['nop.job', 'commit.job'])
            run.side_effect = ValueError
            with self.assertRaises(ValueError):
                runner.evaluate(project, self.spec, self.delivery, self.bundle)
            self.assertEqual(run.call_count, 3)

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
