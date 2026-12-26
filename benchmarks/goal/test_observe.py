"""Synthetic process and image fixtures. Neither QEMU nor a guest is started."""
from contextlib import redirect_stderr, redirect_stdout
import io
import unittest
from unittest.mock import patch

from test_catalog import SyntheticInputs, write
from goal import blind, observe
from goal.seal import v


# A substitute for the launcher, never a job interpreter.
OUTPUT = r'''
import hashlib, os, pathlib, sys
args = dict(zip(sys.argv[1::2], sys.argv[2::2], strict=True))
assert args["--memory"] == "8192" and args["--cpus"] == "2" and args["--timeout"] == "1800"
assert sys.flags.isolated and sys.flags.dont_write_bytecode and not sys.stdin.read()
assert os.environ["HOME"] == os.environ["TMPDIR"] and "PRIVATE_MARKER" not in os.environ
def sha(data):
    return hashlib.sha256(data).hexdigest()
job = pathlib.Path(args["--job"]).read_bytes()
nonce = job.split(b"NONCE=")[1][:64].decode()
disk = pathlib.Path(args["--disk"])
head = (pathlib.Path(args["--inputs"])/disk.parent.name).read_text()
print("JOB", sha(job), "MEMORY_MIB 8192 CPUS 2")
print("INITRD", "f"*64)
print("ARCH=x86_64 KERNEL=fixture NET=lo")
print("DISK=/dev/vda RO=1 SECTORS="+str(disk.stat().st_size//512))
print("IDENTITY", nonce, sha(disk.read_bytes()), head, "c"*40)
print("GUEST_EXIT=0")
'''


class Observer(SyntheticInputs, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.inputs = self.root/'inputs'
        self.inputs.mkdir()
        self.launcher = self.root/'boot.py'
        self.launcher.write_text(OUTPUT)
        self.bin = self.root/'bin'
        self.bin.mkdir()
        qemu = self.bin/'qemu-system-x86_64'
        qemu.write_text('#!/bin/sh\nexit 98\n')
        qemu.chmod(0o700)
        (self.inputs/'file').write_bytes(b'fixture')
        (self.root/'alpine.lock').write_text(v.sha(b'fixture')+'  file\n')
        for slot, info in self.observed.items():
            (self.inputs/slot).write_text(info['head'])
        self.manifest_path = self.root/'plan'
        self.history = self.root/'history'
        write(self.manifest_path, self.manifest)
        write(self.history, dict(used_repositories=[]))
        self.paths = self.manifest_path, self.archive, self.lock, self.history
        self.pin = blind.pin(*self.paths)
        index = self.root/'index.json'
        write(index, {m['image']: v.sha((self.root/(m['id']+'-manifest.json')).read_bytes())
                      for m in self.observed.values()})
        crane = self.bin/'export'
        crane.write_text('#!/bin/sh\ncat\n')
        crane.chmod(0o700)
        self.store = self.root/'new'
        self.store.mkdir(mode=0o700)
        self.args = list(map(str, (*self.paths, self.pin, self.root, v.sha(index.read_bytes()), crane,
                                  self.store, '--inputs', self.inputs)))
        capacity = patch('goal.rootfs.shutil.disk_usage')
        capacity.start().return_value.free = 10**12
        self.addCleanup(capacity.stop)
        for mock in (patch.object(observe, 'BOOT', self.launcher),
                     patch('goal.registry.acquire', side_effect=AssertionError),
                     patch('goal.images.obtain', side_effect=AssertionError),
                     patch.dict('os.environ', PATH=str(self.bin), PRIVATE_MARKER='private')):
            mock.start()
            self.addCleanup(mock.stop)

    def run_cli(self, *, fail=False):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            if fail:
                with self.assertRaises(SystemExit) as stopped:
                    observe.main(self.args)
                self.assertNotEqual(stopped.exception.code, 0)
                self.assertFalse((self.store/'draft').exists())
            else:
                observe.main(self.args)
        self.assertNotIn('private', log.getvalue())
        self.assertNotIn('IDENTITY', log.getvalue())
        self.assertNotIn(str(self.root), log.getvalue())
        return log.getvalue()

    def test_complete_opaque_freeze(self):
        result = v.parse(self.run_cli())
        draft = v.parse((self.store/'draft/manifest.json').read_bytes())
        self.assertEqual(result, dict(count=9, tasks_sha256=v.object_digest(draft['tasks'])))
        for slot in v.TASKS:
            self.assertTrue((self.store/slot/'probe.log').exists())
            self.assertTrue((self.store/slot/'input.disk').exists())

    def test_release_is_opt_in_and_keeps_raw_results(self):
        self.args.append('--discard-reproducible-disks')
        self.assertEqual(v.parse(self.run_cli())['count'], 9)
        for slot in v.TASKS:
            self.assertTrue((self.store/slot/'boot.raw').is_file())
            self.assertTrue((self.store/slot/'rebuild.json').is_file())
            self.assertFalse((self.store/slot/'input.disk').exists())

    def test_known_tcg_stderr_before_serial_device(self):
        note = "qemu-system-x86_64: warning: TCG doesn't support requested feature: CPUID."
        warnings = (note+"01H:EDX.ht [bit 28]\n"+note+"80000001H:ECX.cmp-legacy [bit 1]\n")*2
        lines = "sys.stdout.flush()\nsys.stderr.write("+repr(warnings)+")\nsys.stderr.flush()\n"
        self.launcher.write_text(OUTPUT.replace('print("ARCH=', lines+'print("ARCH='))
        self.assertEqual(v.parse(self.run_cli())['count'], 9)
        self.assertIn(warnings, (self.store/'V3/boot.raw').read_text())
        self.assertNotIn(warnings, (self.store/'V3/probe.log').read_text())

    def test_tcg_notice_inside_guest_is_never_removed(self):
        warning = b"qemu-system-x86_64: warning: TCG doesn't support requested feature: CPUID.01H:EDX.ht [bit 28]\n"
        start = b"JOB example\nINITRD example\n"
        guest = b"ARCH=x86_64\n"+warning
        self.assertEqual(observe.transcript(start+warning*3+guest), start+warning+guest)

    def test_unknown_output_fails_even_on_zero_exit(self):
        self.launcher.write_text(OUTPUT+"\nprint('private')\n")
        self.run_cli(fail=True)
        self.assertFalse((self.store/'D2').exists())

    def test_missing_last_image_stops_before_first_boot(self):
        item = self.observed['T3']
        key = v.parse((self.root/(item['id']+'-manifest.json')).read_bytes())['layers'][0]['digest']
        (self.root/key[7:]).unlink()
        self.run_cli(fail=True)
        self.assertFalse(any(self.store.iterdir()))

    def test_rejected_process_even_if_protocol_complete(self):
        self.launcher.write_text(OUTPUT+"\nraise SystemExit(3)\n")
        self.run_cli(fail=True)
        self.assertFalse((self.store/'D2').exists())

    def test_bounded_output(self):
        self.launcher.write_text("print('private'*50000)")
        self.run_cli(fail=True)
        self.assertEqual((self.store/'D1/boot.failed').stat().st_size, observe.MAX_OUTPUT)

    def test_timeout(self):
        self.launcher.write_text("import time\nprint('private',flush=True)\ntime.sleep(30)\n")
        with patch.object(observe, 'WALL', 0.2):
            self.run_cli(fail=True)
        self.assertFalse((self.store/'D2').exists())

    def test_missing_or_changed_guest_input(self):
        (self.inputs/'file').write_bytes(b'drift')
        self.run_cli(fail=True)
        self.assertEqual(list(self.store.iterdir()), [])

    def test_only_known_observation_job(self):
        with self.assertRaises(ValueError):
            observe.probe(self.inputs, self.bin, self.root/'V1/input.disk', b'other')

    def test_d_receipts_invalidate_pin(self):
        previous = self.pin
        for slot in ('D2','D3'):
            row = self.manifest['tasks'][slot]
            row.update(image_sha256=blind.smoke.TASKS[row['id']][1],
                       input_sha256=v.sha((self.root/slot/'input.disk').read_bytes()))
            write(self.manifest_path, self.manifest)
            current = blind.pin(*self.paths)
            self.assertNotEqual(current, previous)
            previous = current
        self.run_cli(fail=True)
        self.assertFalse(any(self.store.iterdir()))


if __name__ == '__main__':
    unittest.main()
