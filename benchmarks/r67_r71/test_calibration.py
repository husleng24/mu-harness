"""Synthetic callbacks only. No boot, accounts, privileges, network or project code."""
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from . import calibration as api
from . import calibration_guest as guest
from . import cases_demo

CLEAN = b'populated 0\r\nfrozen 0\r\nGUEST_EXIT=0\r\n'
COUNTS = dict(nop=dict(target_passed=0, preserved_passed=1), oracle=dict(target_passed=1, preserved_passed=1))


def console(row):
    return b'private-log\r\n' + guest.PREFIX + api.matrix.canonical(row) + b'\r\n' + CLEAN


class Calibration(unittest.TestCase):
    def setUp(self):
        self.deps = {'lib/example.py': (0o644, b'private dependency')}
        self.raw = cases_demo.example(self.deps)
        self.key = sha256(self.raw).hexdigest()
        self.pins = cases_demo.checked(self.raw)
        self.row = dict(bundle_sha256=self.key, pins=self.pins, controls=COUNTS)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.check = self.enterContext(patch.object(guest.supervisor, 'require_guest'))
        self.lease = self.enterContext(patch.object(guest.execution, 'isolated'))

    def test_all_four_snapshots_and_verified_dependencies(self):
        calls = []

        @contextmanager
        def isolated(snapshot, cwd, command, deadline, channel):
            self.assertEqual(cwd, '.')
            self.assertTrue(command.startswith('python3 -IBS '))
            self.assertIsNone(channel)
            self.assertGreater(deadline, time.monotonic())
            self.assertEqual(snapshot.digest, guest.execution.snapshot_digest(snapshot.entries))
            files = {path: data for path, _, data in snapshot.entries}
            self.assertEqual(files['user.txt'], b'Keep this note.\n')
            self.assertNotIn('lib/example.py', files)
            self.assertTrue('test_add.py' in files and 'test_old.py' in files)
            passed = '::test_number' in command or b' + 1' in files['counter.py']
            yield 1-int(passed), b'mu-grade-v1 %d 1\n' % passed, b''
            calls.append(snapshot)

        self.lease.side_effect = isolated
        self.assertEqual(guest.controls(self.raw, self.folder/'deps'), self.row)
        self.assertEqual(guest.execution.freeze(self.folder/'deps').digest, self.pins['deps_sha256'])
        self.assertEqual(len({id(s) for s in calls}), 4)
        self.assertNotEqual(calls[0].digest, calls[2].digest)
        self.check.assert_called_once()

    def test_no_control_before_guest_and_dependency_validation(self):
        self.check.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            guest.controls(self.raw, self.folder/'no')
        self.assertFalse((self.folder/'no').exists())
        self.check.side_effect = None
        with patch.object(guest.execution, 'freeze', return_value=Mock(digest='wrong')):
            with self.assertRaisesRegex(ValueError, 'dependencies'):
                guest.controls(self.raw, self.folder/'deps')
        self.lease.assert_not_called()

    def test_uncertain_cleanup_stops_the_job(self):
        @contextmanager
        def unconfirmed(*args):
            yield 101, b'bad control', b''
            raise OSError('cleanup')

        self.lease.side_effect = unconfirmed
        with self.assertRaisesRegex(OSError, 'cleanup'):
            guest.controls(self.raw, self.folder/'deps')
        self.lease.assert_called_once()
        self.lease.side_effect = ValueError('bad isolation')
        with self.assertRaisesRegex(ValueError, 'bad isolation'):
            guest.controls(self.raw, self.folder/'other')

    def test_discard_bad_candidate_only_after_cleanup(self):
        for kind, err in [('import', b'ImportError'), ('tests', b'unknown'), ('build', b'CompileError')]:
            @contextmanager
            def broken(*args):
                yield 101, b'private details', err

            self.lease.side_effect = broken
            row = guest.controls(self.raw, self.folder/kind)
            self.assertEqual(row, dict(bundle_sha256=self.key, pins=self.pins, error=kind))
            result = api._receipt(console(row), 0, self.key)
            self.assertNotIn(b'private', result)
            self.assertEqual(json.loads(result), dict(row, cleanup=True))

    def test_bound_receipt_after_poweroff_only(self):
        out = console(self.row)
        self.assertEqual(json.loads(api._receipt(out, 0, self.key)), dict(self.row, cleanup=True))
        for raw, rc in [(out, 1), (out[:-len(CLEAN)], 0), (out + out, 0), (CLEAN, 0),
                        (out.replace(b'frozen 0', b'frozen 1'), 0), (out.replace(b'GUEST_EXIT=0', b'GUEST_EXIT=1'), 0)]:
            with self.assertRaises(ValueError):
                api._receipt(raw, rc, self.key)
        for row in [dict(self.row, bundle_sha256='b'*64), dict(self.row, private='data'),
                    dict(self.row, error='other'), dict(self.row, pins=dict(self.pins, preserved_total=True)),
                    dict(self.row, controls=dict(COUNTS, oracle=dict(target_passed=2, preserved_passed=1))),
                    dict(self.row, controls=dict(COUNTS, nop=dict(target_passed=False, preserved_passed=1)))]:
            with self.assertRaises(ValueError):
                api._receipt(console(row), 0, self.key)

    def test_synthetic_mode_rejects_unpinned_deps_and_failed_controls(self):
        run = Mock()
        with self.assertRaises(ValueError):
            api.synthetic(run, self.raw)
        run.assert_not_called()
        with patch.object(api, 'SYNTHETIC_DEPS', self.pins['deps_sha256']), redirect_stdout(StringIO()) as buf:
            run.return_value = api._receipt(console(dict(self.row, controls=dict(COUNTS, oracle=COUNTS['nop']))),
                                            0, self.key)
            with self.assertRaises(ValueError):
                api.synthetic(run, self.raw)
            self.assertNotIn('PASS', buf.getvalue())
            run.return_value = api._receipt(console(self.row), 0, self.key)
            api.synthetic(run, self.raw)
            self.assertIn('PASS', buf.getvalue())
            self.assertNotIn('private', buf.getvalue())

    def test_diagnostic_does_not_copy_console_bytes(self):
        with redirect_stdout(StringIO()) as buf:
            api._diagnose(b'LOADER restricted compile and run verified\n' + console(self.row), 0)
        self.assertEqual(buf.getvalue(), 'R67 synthetic guest boot setup controls cleanup\n')

    def test_reuses_prefix_erases_previous_payload_and_rejects_trial(self):
        unique = b'second-control-unique-private'
        sent = [self.raw, unique]
        seen = []

        def populate(stream, source, manifest, client, *, install):
            self.assertTrue(install)
            self.assertEqual(set(source), set(api.SOURCES))
            stream.write(b'BASE')
            return stream.tell(), set()

        def boot(args, folder, fd):
            self.assertNotIn('file:receipt', args)
            self.assertIn(f'/proc/self/fd/{fd}', args)
            self.assertEqual((folder/'kernel').read_bytes(), b'kernel')
            self.assertEqual(set(folder.iterdir()), {folder/'kernel'})
            image = os.pread(fd, os.fstat(fd).st_size, 0)
            self.assertTrue(image.startswith(b'BASE'))
            self.assertIn(b'control\0', image)
            self.assertIn(api.JOB, image)
            for raw in seen:
                self.assertNotIn(raw, image)
            raw = sent[len(seen)]
            self.assertIn(raw, image)
            seen.append(raw)
            return console(dict(self.row, bundle_sha256=sha256(raw).hexdigest())), 0

        fake = self.enterContext(tempfile.TemporaryFile())
        self.enterContext(patch.object(api.os, 'memfd_create', create=True, return_value=os.dup(fake.fileno())))
        self.enterContext(patch.object(api.os, 'access', return_value=True))
        self.enterContext(patch.object(api.os, 'getuid', return_value=1000))
        cmd = self.enterContext(patch.object(api.matrix.boot, 'command', return_value=['file:receipt', 'initrd.cpio']))
        self.enterContext(patch.object(api.matrix.launch, 'checked', return_value=b'kernel'))
        base = self.enterContext(patch.object(api.matrix, 'base_image', side_effect=populate))
        self.enterContext(patch.object(api, '_boot', side_effect=boot))
        with api.worker(self.folder) as run:
            with self.assertRaises(ValueError):
                run('trial', b'forbidden', None)
            for raw in sent:
                self.assertTrue(json.loads(run('calibrate', raw, None))['cleanup'])
                self.assertEqual(os.fstat(fake.fileno()).st_size, 4)
        self.assertEqual(seen, sent)
        cmd.assert_called_once_with(8192, 2, None, kvm=True)
        base.assert_called_once()

    def test_no_kvm_never_boots(self):
        with patch.object(api.os, 'access', return_value=False), patch.object(api, '_boot') as boot:
            with self.assertRaises(ValueError), api.worker(self.folder):
                self.fail('should not run')
            boot.assert_not_called()
