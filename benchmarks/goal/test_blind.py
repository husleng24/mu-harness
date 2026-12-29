"""End-to-end preparation from synthetic private inputs. No network or guest."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
import re
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_catalog import SyntheticInputs, write
from goal import blind
from goal.seal import v


class Blind(SyntheticInputs, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.store = self.root/'prepared'
        self.store.mkdir(mode=0o700)
        self.manifest_path = self.root/'plan'
        write(self.manifest_path, self.manifest)
        self.history = self.root/'history'
        write(self.history, dict(used_repositories=[]))
        self.args = self.manifest_path, self.archive, self.lock, self.history
        self.pin = blind.pin(*self.args)
        self.index = self.root/'index.json'
        write(self.index, {m['image']: v.sha((self.root/(m['id']+'-manifest.json')).read_bytes())
                           for m in self.observed.values()})
        self.bundle = self.pin, self.root, v.sha(self.index.read_bytes())
        # A local stand-in consumes the actual verified image stream. It never touches the network.
        self.crane = self.root/'fixture-export'
        self.crane.write_text('#!/bin/sh\nset -eu\ntest "$*" = "export - -"\necho private-warning >&2\ncat\n')
        self.crane.chmod(0o700)
        storage = patch('goal.rootfs.shutil.disk_usage')
        storage.start().return_value.free = 10**12
        self.addCleanup(storage.stop)

    def test_only_opaque_pin_and_slot(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch(
                'goal.rootfs.subprocess.Popen', wraps=subprocess.Popen) as children:
            blind.main(['pin', *map(str, self.args)])
            blind.main(['export', *map(str, (*self.args, *self.bundle, self.crane, self.store)), 'V1'])
        for call in children.call_args_list:
            self.assertEqual(call.kwargs.get('stderr'), subprocess.DEVNULL)
            self.assertNotIn('private-', str(call.args))
        lines = output.getvalue().splitlines()
        self.assertEqual(lines, [self.pin, 'V1'])
        self.assertEqual((self.store/'V1/input.disk').stat().st_mode & 0o777, 0o400)
        self.assertFalse((self.store/'draft').exists())
        with self.assertRaises(FileExistsError):
            blind.export(*self.args, *self.bundle, self.crane, self.store, 'V1')

    def test_no_leak_on_missing_private_inputs(self):
        (self.root/'private-v1-config.json').unlink()
        text = io.StringIO()
        with redirect_stdout(text), redirect_stderr(text), self.assertRaises(SystemExit):
            blind.main(['export', *map(str, (*self.args, *self.bundle, self.crane, self.store)), 'V1'])
        self.assertNotIn('private-', text.getvalue())
        self.assertFalse((self.store/'V1').exists())

    def test_mismatched_image_or_changed_plan(self):
        for digest in ['f'*64, v.sha(self.index.read_bytes())]:
            if digest != 'f'*64:
                write(self.history, dict(used_repositories=['github.com/new/repo']))
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                blind.export(*self.args, self.pin, self.root, digest, self.crane, self.store, 'T2')
        write(self.history, dict(used_repositories=[]))
        table = v.parse(self.index.read_bytes())
        table[self.observed['T2']['image']] = table[self.observed['V2']['image']]
        write(self.index, table)
        with self.assertRaises(ValueError):
            blind.export(*self.args, self.pin, self.root, v.sha(self.index.read_bytes()), self.crane, self.store, 'T2')

    def test_already_recorded_disk_must_match(self):
        self.manifest['tasks']['D1']['input_sha256'] = 'e'*64
        write(self.manifest_path, self.manifest)
        with self.assertRaises(ValueError):
            blind.export(*self.args, blind.pin(*self.args), *self.bundle[1:], self.crane, self.store, 'D1')
        self.assertFalse((self.store/'D1').exists())

    def test_corrupt_blob_never_publishes_a_disk(self):
        name = self.observed['T1']['id']
        layer = v.parse((self.root/(name+'-manifest.json')).read_bytes())['layers'][0]
        (self.root/layer['digest'][7:]).write_bytes(b'x'*layer['size'])
        with self.assertRaises(ValueError):
            blind.export(*self.args, *self.bundle, self.crane, self.store, 'T1')
        self.assertFalse((self.store/'T1').exists())

    def probe(self, disk, job):
        slot = disk.parent.name
        item = self.observed[slot]
        self.assertNotIn(b'patch', job)
        self.assertNotIn(b'/tests', job)
        self.assertNotIn(item['id'].encode(), job)
        nonce, = re.findall(rb'NONCE=([a-f0-9]{64})', job)
        return (f"JOB {v.sha(job)} MEMORY_MIB 8192 CPUS 2\nINITRD {'c'*64}\n"
                f"ARCH=x86_64 KERNEL=local NET=lo\nDISK=/dev/vda RO=1 SECTORS={disk.stat().st_size//512}\n"
                f"IDENTITY {nonce.decode()} {v.sha(disk.read_bytes())} {item['head']} {item['tree']}\n"
                "GUEST_EXIT=0\n").encode()

    def test_freeze_uses_fresh_observations_only(self):
        result = blind.freeze(*self.args, *self.bundle, self.crane, self.store, self.probe)
        draft = v.parse((self.store/'draft/manifest.json').read_bytes())
        self.assertEqual(result, dict(tasks_sha256=v.object_digest(draft['tasks']), count=9))
        self.assertIsNone(draft['plan_sha256'])
        self.assertNotIn('private-', v.canonical(result))
        for slot in v.TASKS:
            self.assertEqual(draft['tasks'][slot]['input_sha256'], v.sha((self.store/slot/'input.disk').read_bytes()))

    def compact(self, probe=None):
        return blind.freeze(*self.args, *self.bundle, self.crane, self.store, probe or self.probe,
                            discard_reproducible_disks=True)

    def test_release_only_after_independent_rebuild_and_restore(self):
        def one_at_a_time(path, job):
            self.assertEqual(list(self.store.rglob('input.disk')), [path])
            return self.probe(path, job)
        with patch.object(blind.rootfs, 'pack', wraps=blind.rootfs.pack) as runs, patch(
                'shutil.disk_usage') as space:
            # Exactly the reserve remains. The second generation must not write a second disk.
            space.return_value.free = 20480*1024**2
            result = self.compact(one_at_a_time)
            self.assertEqual(runs.call_count, 18)
        frozen = self.store/'draft/manifest.json'
        for slot in v.TASKS:
            folder = self.store/slot
            self.assertFalse((folder/'input.disk').exists())
            for name in ('disk.json', 'probe.log', 'probe.job'):
                self.assertTrue((folder/name).is_file())
            record = v.parse((folder/'rebuild.json').read_bytes())
            self.assertEqual(record['rebuilt'], v.parse((folder/'disk.json').read_bytes()))
            self.assertEqual(record['compared_bytes'], record['rebuilt']['bytes'])
        trial = self.root/'trial'
        trial.mkdir(mode=0o700)
        restore = [*self.args, *self.bundle, self.crane, trial, 'V2', frozen]
        with self.assertRaises(ValueError):
            blind.restore(*restore, '0'*64)
        self.assertFalse((trial/'V2').exists())
        self.crane.write_text('#!/bin/sh\ncat; echo changed\n')
        with self.assertRaises(ValueError):
            blind.restore(*restore, result['tasks_sha256'])
        self.assertFalse((trial/'V2').exists())
        self.crane.write_text('#!/bin/sh\ncat\n')
        output = io.StringIO()
        with redirect_stdout(output):
            blind.main(['restore', *map(str, restore), result['tasks_sha256']])
        self.assertEqual(output.getvalue(), 'V2\n')
        self.assertEqual(v.sha((trial/'V2/input.disk').read_bytes()),
                         v.parse(frozen.read_bytes())['tasks']['V2']['input_sha256'])

    def test_failed_later_slot_keeps_evidence_and_never_resumes(self):
        calls = []
        def drift(disk, job):
            calls.append(disk.parent.name)
            raw = self.probe(disk, job)
            if len(calls) == 2:
                self.crane.write_text('#!/bin/sh\ncat; echo changed\n')
            return raw
        with self.assertRaises(ValueError):
            self.compact(drift)
        with self.assertRaises(ValueError):
            self.compact(drift)
        self.assertEqual(calls, ['D1', 'D2'])
        for key in calls:
            for name in ('probe.job', 'probe.log', 'disk.json'):
                self.assertTrue((self.store/key/name).exists())
        self.assertTrue((self.store/'D1/rebuild.json').exists())
        self.assertFalse((self.store/'D1/input.disk').exists())
        self.assertTrue((self.store/'D2/input.disk').exists())
        self.assertFalse(v.parse((self.store/'D2/rebuild.json').read_bytes())['identical'])
        self.assertFalse((self.store/'draft').exists())

    def test_earlier_probe_tampering_invalidates_draft(self):
        def change(path, job):
            if path.parent.name == 'D2':
                (self.store/'D1/probe.log').write_bytes(b'drift')
            return self.probe(path, job)
        with self.assertRaisesRegex(ValueError, 'changed reproduction evidence'):
            self.compact(change)
        self.assertFalse((self.store/'draft').exists())

    def test_explicit_boolean_required_for_disk_release(self):
        with self.assertRaises(ValueError):
            blind.freeze(*self.args, *self.bundle, self.crane, self.store, self.probe,
                         discard_reproducible_disks='false')
        self.assertFalse(any(self.store.iterdir()))

    def test_byte_comparison_not_just_export_receipts(self):
        compare = blind.rootfs.compare_stream
        def forged(stream, original):
            disk = original.read()
            changed = bytes([disk[0] ^ 1])+disk[1:]
            result = compare(stream, io.BytesIO(changed))
            self.assertEqual(result['disk_sha256'], v.sha(disk))
            self.assertFalse(result['identical'])
            return result
        with patch.object(blind.rootfs, 'compare_stream', side_effect=forged), self.assertRaises(ValueError):
            self.compact()
        self.assertTrue((self.store/'D1/input.disk').exists())
        self.assertFalse((self.store/'draft').exists())

    def test_exact_bytes_length_padding_and_digest(self):
        class ShortReads(io.BytesIO):
            def read(self, size):
                if size < 1 or size > 1024*1024:
                    raise AssertionError('unbounded read')
                return super().read(min(size, 113))

        for size in (1, 511, 512, 513, 1050500):
            raw = b'x'*size
            full = raw+bytes(-size%512)
            for original in (full, full[:-1], full+b'x', full[:-1]+b'y', full+bytes(512)):
                with self.subTest(size=size, original=len(original)):
                    result = blind.rootfs.compare_stream(ShortReads(raw), io.BytesIO(original))
                    self.assertEqual(result['identical'], original == full)
                    self.assertEqual(result['disk_sha256'], v.sha(full))
                    self.assertEqual(result['bytes'], len(full))
                    self.assertEqual(result['padding_bytes'], len(full)-size)
        with self.assertRaises(ValueError):
            blind.rootfs.compare_stream(io.BytesIO(), io.BytesIO())

    def test_independent_digest_required_even_after_exact_comparison(self):
        compare = blind.rootfs.compare_stream
        def stale(stream, original):
            return dict(compare(stream, original), disk_sha256='b'*64)
        with patch.object(blind.rootfs, 'compare_stream', side_effect=stale), self.assertRaises(ValueError):
            self.compact()
        self.assertTrue((self.store/'D1/input.disk').is_file())
        self.assertFalse((self.store/'draft').exists())

    def test_export_exit_failure_after_complete_output(self):
        def nonzero(path, job):
            self.crane.write_text('#!/bin/sh\ncat; exit 4\n')
            return self.probe(path, job)
        with self.assertRaises(ValueError):
            self.compact(nonzero)
        self.assertTrue((self.store/'D1/input.disk').is_file())
        self.assertFalse((self.store/'draft').exists())

    def test_compressor_exit_failure_after_complete_output(self):
        broken = self.root/'gzip-failure'
        broken.write_text('#!/bin/sh\n/usr/bin/gzip "$@"\nexit 9\n')
        broken.chmod(0o700)
        start = subprocess.Popen
        def launch(command, **kwargs):
            if command[0] == '/usr/bin/gzip' and kwargs['stdout'] == subprocess.PIPE:
                command = [broken, *command[1:]]
            return start(command, **kwargs)
        with patch('subprocess.Popen', side_effect=launch), self.assertRaisesRegex(ValueError, 'compression'):
            self.compact()
        self.assertTrue((self.store/'D1/input.disk').is_file())
        self.assertFalse((self.store/'draft').exists())

    def test_space_dips_while_rebuilding(self):
        compare = blind.rootfs.compare_stream
        with patch('shutil.disk_usage') as space:
            space.return_value.free = 20480*1024**2
            def drop(stream, original):
                result = compare(stream, original)
                space.return_value.free -= 1
                return result
            with patch.object(blind.rootfs, 'compare_stream', side_effect=drop), self.assertRaises(ValueError):
                self.compact()
        self.assertTrue((self.store/'D1/input.disk').is_file())
        self.assertFalse((self.store/'draft').exists())

    def test_stalled_export_is_stopped(self):
        def stalled(path, job):
            self.crane.write_text('#!/bin/sh\nexec sleep 20\n')
            return self.probe(path, job)
        with patch.object(blind.rootfs, 'STREAM_SECONDS', 0.25), self.assertRaises((ValueError, TimeoutError)):
            self.compact(stalled)
        self.assertTrue((self.store/'D1/input.disk').is_file())
        self.assertFalse((self.store/'draft').exists())

    def test_bidirectional_pipeline_above_pipe_capacity(self):
        # The producer writes incompressible output before reading a large input.
        self.bin_file = self.root/'fixture'
        self.bin_file.write_bytes(os.urandom(2*1024*1024))
        self.crane.write_text('#!/bin/sh\ncat "' + str(self.bin_file) + '"\ncat\n')
        folder = self.store/'test'
        folder.mkdir(mode=0o700)
        task = dict(image='fake', expected_image_sha256='0'*64, manifest_sha256='a'*64)
        def large(cache, name, task, stream):
            stream.write(self.bin_file.read_bytes())
        disk = folder/'input.disk'
        with patch.object(blind.rootfs, 'pack', side_effect=large), patch.object(blind.rootfs, 'STREAM_SECONDS', 5):
            first = blind.rootfs.export(self.root, 'test', self.crane, disk, task=task)
            result = blind.rootfs.rebuild(self.root, 'test', self.crane, disk, task=task)
        self.assertEqual(result['rebuilt'], first)
        self.assertTrue(result['identical'])
        self.assertEqual(list(folder.iterdir()), [disk])

    def test_never_delete_a_replacement_disk(self):
        def replace(disk, job):
            raw = self.probe(disk, job)
            original = disk.rename(disk.parent/'original')
            disk.write_bytes(original.read_bytes())
            disk.chmod(0o400)
            return raw
        with self.assertRaises(ValueError):
            self.compact(replace)
        self.assertTrue((self.store/'D1/input.disk').exists())
        self.assertFalse((self.store/'draft').exists())

    def test_space_falls_below_reserve_after_export(self):
        with patch('shutil.disk_usage') as space:
            space.side_effect = [SimpleNamespace(free=20480*1024**2-n) for n in (0, 1)]
            with self.assertRaises(ValueError):
                self.compact()
        self.assertTrue((self.store/'D1/input.disk').exists())
        self.assertFalse((self.store/'draft').exists())

    def test_wrong_disk_or_uncertain_guest(self):
        disk = self.root/'V1/input.disk'
        receipt = v.parse((self.root/'V1/disk.json').read_bytes())
        for old, new in [(b'GUEST_EXIT=0', b'GUEST_EXIT=1'), (b'NET=lo', b'NET=other'),
                         (b'RO=1', b'RO=0'), (receipt['disk_sha256'].encode(), b'f'*64),
                         (b'INITRD', b'WRONG'), (b'IDENTITY ', b'IDENTITY fake')]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                blind.observe(lambda d, job: self.probe(d, job).replace(old, new), disk, receipt)

    def test_image_replacement_after_probe(self):
        def replace(path, job):
            raw = self.probe(path, job)
            path.chmod(0o600)
            path.write_bytes(b'other')
            path.chmod(0o400)
            return raw
        with self.assertRaises(ValueError):
            blind.freeze(*self.args, *self.bundle, self.crane, self.store, replace)
        self.assertFalse((self.store/'draft').exists())

    def test_replayed_or_handwritten_identity_cannot_freeze(self):
        def replay(disk, job):
            return self.probe(disk, job.replace(b'NONCE=', b'\nNONCE='))
        with self.assertRaises(ValueError):
            blind.freeze(*self.args, *self.bundle, self.crane, self.store, replay)
        self.assertFalse((self.store/'draft').exists())
        with self.assertRaises(ValueError):
            blind.freeze(*self.args, *self.bundle, self.crane, self.root, self.probe)
        self.assertFalse((self.root/'draft').exists())


if __name__ == '__main__':
    unittest.main()
