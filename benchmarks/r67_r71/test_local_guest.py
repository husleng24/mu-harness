"""Exercise TCG selection and local cleanup with synthetic images and no QEMU."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from . import calibration, local_guest as mac, trial_runner as trial
from .test_calibration import console, COUNTS, CLEAN


class LocalGuest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=home))
        self.enterContext(patch.object(mac.platform, 'system', return_value='Darwin'))
        self.enterContext(patch.object(mac.platform, 'machine', return_value='arm64'))
        self.root = home/'.mu-r67-private/qemu'
        self.run = self.root/'run'
        self.tool = self.root/'tool'
        self.client = self.root/'linux'
        for folder in (self.root.parent, self.root, self.tool, self.tool/'rom', self.tool/'lib', self.client):
            folder.mkdir(mode=0o700)
        self.qemu = self.tool/'qemu-system-x86_64'
        self.qemu.write_bytes(b'fake')
        self.qemu.chmod(0o700)
        self.local = mac.Local(self.qemu, self.tool/'rom', sha256(b'fake').hexdigest(), libraries=self.tool/'lib')
        self.install = self.enterContext(patch.object(mac.local_inputs, 'patchelf', return_value=b'guest ELF'))
        self.enterContext(patch.object(calibration.matrix.launch, 'checked', return_value=b'kernel'))
        self.enterContext(patch.object(calibration.matrix.launch.Initramfs, 'system'))
        self.spawn = self.enterContext(patch.object(calibration.subprocess, 'Popen',
                                                   side_effect=AssertionError('unexpected external process')))

    def check_boot(self, args, folder):
        self.assertEqual(folder, self.run)
        self.assertEqual(set(p.name for p in folder.iterdir()), {'kernel', 'initrd.cpio'})
        for path in (folder, *folder.iterdir()):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path == folder else 0o600)
        self.assertEqual((folder/'kernel').read_bytes(), b'kernel')
        self.assertEqual(args[0], str(self.qemu))
        for flag, value in (('-accel', 'tcg,thread=multi'), ('-cpu', 'max'), ('-smp', '2'), ('-m', '8192'),
                            ('-L', str(self.tool/'rom')), ('-nic', 'none'), ('-monitor', 'none'),
                            ('-initrd', 'initrd.cpio')):
            self.assertEqual(args.count(flag), 1)
            self.assertEqual(args[args.index(flag)+1], value)
        self.assertFalse(set(args) & {'-drive', '-blockdev', '-fsdev', '-virtfs', 'kvm', 'file:receipt'})
        self.assertNotIn('/proc/', ' '.join(args))
        body = (folder/'initrd.cpio').read_bytes()
        self.assertIn(b'guest ELF', body)
        return body

    def test_calibration_reuses_only_clean_prefix(self):
        jobs = [b'unique-data-1', b'unique-data-2']
        seen = []
        pins = calibration.cases_demo.checked(calibration.cases_demo.example({'a.py': (0o644, b'dep')}))

        def execute(args, folder, fd, *, local):
            self.assertIs(local, self.local)
            self.assertIn('null', args)
            image = self.check_boot(args, folder)
            payload = jobs[len(seen)]
            self.assertIn(payload, image)
            for earlier in seen:
                self.assertNotIn(earlier, image)
            seen.append(payload)
            return console(dict(bundle_sha256=sha256(payload).hexdigest(), pins=pins, controls=COUNTS)), 0

        with patch.object(calibration, '_boot', side_effect=execute), calibration.worker(
                self.client, local=self.local) as run:
            for data in jobs:
                self.assertTrue(json.loads(run('calibrate', data, None))['cleanup'])
                self.assertNotIn(data, (self.run/'initrd.cpio').read_bytes())
        self.assertEqual(seen, jobs)
        self.install.assert_called_once_with(self.client)
        self.assertFalse(self.run.exists())

    def test_trial_and_grade_use_distinct_images_and_bounded_log(self):
        files = {'policy': (0o100644, b'untrusted task context')}
        manifest = sha256(trial.matrix.canonical(trial.inventory(files))).hexdigest()
        content = dict(launch=dict(manifest_sha256=manifest, config=dict(entry='mu run')),
                       delivery=dict(final_sha256='a'*64), changes=[])
        process = MagicMock()
        process.wait.return_value = process.poll.return_value = 0
        process.__enter__.return_value = process

        def start(args, **kw):
            image = self.check_boot(args, kw['cwd'])
            self.assertIn(b'public prompt', image)
            self.assertNotIn(b'private criteria', image)
            self.assertEqual(kw['env'], {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                                         'DYLD_LIBRARY_PATH': str(self.tool/'lib')})
            fd, = kw['pass_fds']
            self.assertIn(f'file:/dev/fd/{fd}', args)
            os.write(fd, CLEAN)
            return process

        self.spawn.side_effect = start
        with patch.object(trial, 'sources', return_value=files), patch.object(
                trial.trial_console, 'serve', return_value=trial.cases._encode(content)):
            self.assertEqual(trial.trial(self.client, b'public prompt', None, local=self.local), content)
        self.assertFalse(self.run.exists())

        def grade(args, folder, fd, *, local):
            self.assertIs(local, self.local)
            image = self.check_boot(args, folder)
            self.assertIn(b'private criteria', image)
            self.assertNotIn(b'public prompt', image)
            self.assertNotIn(b'untrusted task context', image)
            control = sha256(b'private criteria').hexdigest()
            attempt = sha256(trial.cases._encode(dict(changes=[], delivery=content['delivery']))).hexdigest()
            result = dict(bundle_sha256=control, attempt_sha256=attempt, final_sha256='a'*64)
            return CLEAN+b'R67_GRADE '+trial.cases._encode(result)+b'\n', 0

        with patch.object(calibration, '_boot', side_effect=grade):
            row = trial.grade(self.client, b'private criteria', content, local=self.local)
            self.assertEqual(row['final_sha256'], 'a'*64)
        self.assertFalse(self.run.exists())

    def test_private_staging_refuses_bad_mode_symlinks_and_stale_data(self):
        self.root.chmod(0o755)
        with self.assertRaises(ValueError), calibration.worker(self.client, local=self.local):
            self.fail('unsafe staging')
        self.root.chmod(0o700)
        self.run.symlink_to(self.client)
        with self.assertRaises(FileExistsError), calibration.worker(self.client, local=self.local):
            self.fail('linked staging')
        self.assertTrue(self.run.is_symlink())
        self.run.unlink()
        self.run.mkdir(mode=0o700)
        (self.run/'kernel').write_bytes(b'earlier run')
        with self.assertRaises(FileExistsError), calibration.worker(self.client, local=self.local):
            self.fail('stale staging')
        self.assertEqual((self.run/'kernel').read_bytes(), b'earlier run')

    def test_tool_drift_platform_and_permissions_are_hard_stops(self):
        for target, key, val in ((mac.platform, 'system', 'Linux'), (mac.platform, 'machine', 'x86_64'),
                                 (mac.os, 'getuid', 0)):
            with patch.object(target, key, return_value=val), self.assertRaises(ValueError), \
                    calibration.worker(self.client, local=self.local):
                self.fail('unqualified local host')
        with calibration.worker(self.client, local=self.local) as run:
            self.qemu.write_bytes(b'drift')
            with self.assertRaises(ValueError):
                run('calibrate', b'control', None)
        self.spawn.assert_not_called()
        self.assertFalse(self.run.exists())

    def test_local_disk_and_log_limits(self):
        with patch.object(mac, 'DISK', 8), self.assertRaises(ValueError), \
                calibration.worker(self.client, local=self.local):
            self.fail('oversized image')
        self.assertFalse(self.run.exists())
        with mac.boot_log(['stdio'], 8) as ((fd,), finish):
            os.write(fd, b'payload-over-limit')
            self.assertEqual(len(finish()), 9)

    def test_boot_failure_does_not_retry_or_publish(self):
        self.spawn.side_effect = OSError('synthetic failed launch')
        with self.assertRaises(OSError), calibration.worker(self.client, local=self.local) as run:
            run('calibrate', b'control', None)
        self.spawn.assert_called_once()
        self.assertFalse(self.run.exists())

    def test_trial_disconnection_kills_and_reaps_before_cleanup(self):
        process = MagicMock()
        process.__enter__.return_value = process
        process.poll.return_value = None
        process.wait.side_effect = lambda: self.assertTrue(self.run.is_dir())
        self.spawn.side_effect = None
        self.spawn.return_value = process
        with patch.object(trial, 'sources', return_value={}), patch.object(
                trial.trial_console, 'serve', side_effect=TimeoutError), self.assertRaises(TimeoutError):
            trial.trial(self.client, b'prompt', None, local=self.local)
        self.spawn.assert_called_once()
        process.kill.assert_called_once()
        process.wait.assert_called_once()
        self.assertFalse(self.run.exists())
