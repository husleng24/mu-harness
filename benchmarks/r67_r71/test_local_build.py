"""Synthetic CPIO and UART checks. No model, external process or actual executable."""
from hashlib import sha256
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from . import calibration, local_build as build, local_guest, local_platform, trial_console, trial_runner

SOURCE = {'file': (0o100644, b'synthetic')}
INVENTORY = trial_runner.matrix.canonical(trial_runner.inventory(SOURCE))
PIN = sha256(INVENTORY).digest()
HEADER = b'\x7fELF\x02\x01\x01'+bytes(9)+struct.pack('<HHI', 3, 62, 1)+bytes(40)
PRODUCT = HEADER+b'https://api.deepseek.com/chat/completions'
STUDY = HEADER+b'mu-r67-synthetic'
CLEAN = b'populated 0\nfrozen 0\nGUEST_EXIT=0\n'


def bundle(product=PRODUCT, study=STUDY, source=PIN):
    return build.HEADER.pack(b'mub1', len(product), len(study), source,
                             sha256(product).digest(), sha256(study).digest())+product+study


def output(packet):
    return (b'LOADER restricted compile and run verified\nR67 built cmake\nR67 built cmake\n'
            b'R67 built python3\nR67 binary '+sha256(STUDY).hexdigest().encode()+
            b'\nR67_BUILD '+sha256(packet).hexdigest().encode()+b'\n'+CLEAN)


def frame(packet):
    return trial_console.FRAME.pack(b'mut1', 1, b'r', len(packet), sha256(packet).digest())+packet


class Build(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.home))
        self.root = self.home/'.mu-r67-private/qemu'
        self.root.mkdir(parents=True)
        local = local_guest.Local(self.root/'fake', self.root/'firmware', 'a'*64)
        self.deployment = local_platform.Deployment(local, self.root, '1'*40, '2'*64)
        self.enterContext(patch.object(local_guest.Local, 'environment', return_value={'LC_ALL': 'C'}))
        self.enterContext(patch.object(local_guest.local_inputs, 'patchelf', return_value=b'guest ELF'))
        self.enterContext(patch.object(trial_runner.matrix.launch, 'checked', return_value=b'kernel'))
        self.enterContext(patch.object(trial_runner.matrix.launch.Initramfs, 'system'))
        self.sources = self.enterContext(patch.object(trial_runner, 'sources', return_value=SOURCE))
        self.spawn = self.enterContext(patch.object(calibration.subprocess, 'Popen', side_effect=self.boot))
        self.message, self.log = frame(bundle()), output(bundle())

    def boot(self, args, **kwargs):
        self.assertEqual(args[0], str(self.deployment.local.qemu))
        self.assertIn('tcg,thread=multi', args)
        image = (kwargs['cwd']/'initrd.cpio').read_bytes()
        self.assertIn(build.SUITE, image)
        self.assertIn(Path(build.__file__).read_bytes(), image)
        for word in (b'trial\0', b'control\0', b'attempt\0'):
            self.assertNotIn(word, image)
        log, = kwargs['pass_fds']
        os.write(log, self.log)
        proc = self.proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.poll.return_value = proc.wait.return_value = 0
        proc.stdout = self.enterContext(tempfile.TemporaryFile())
        proc.stdout.write(self.message)
        proc.stdout.seek(0)
        proc.stdin = self.enterContext(tempfile.TemporaryFile())
        return proc

    def test_one_build_no_payload_and_one_bound_receipt(self):
        with patch.object(trial_runner, '_diagnose'), patch.object(trial_console, 'serve') as model:
            result = build.build(self.deployment)
        self.assertEqual(result, {'mu': PRODUCT, 'mu-study': STUDY})
        self.spawn.assert_called_once()
        model.assert_not_called()
        self.assertFalse((self.root/'run').exists())
        self.proc.stdin.seek(0)
        raw = self.proc.stdin.read()
        digest = sha256(bundle()).digest()
        self.assertEqual(raw, trial_console.FRAME.pack(b'mut1', 1, b'R', len(digest),
                                                     sha256(digest).digest())+digest)

    def test_source_roles_architecture_and_length(self):
        raw = bundle()
        for wrong in (raw[:-1], raw+b'_', raw[:3], bundle(product=STUDY, study=PRODUCT),
                      bundle(study=STUDY[:18]+b'\xb7\x00'+STUDY[20:]), bundle(source=bytes(32)),
                      bundle(product=b'malformed'), raw[:-1]+b'!'):
            with self.assertRaises(ValueError):
                build._unpack(wrong, PIN, len(wrong))
        with self.assertRaises(ValueError):
            build._unpack(raw, PIN, len(raw)-1)

    def test_reject_tampering_duplicates_partial_log_or_incomplete_cleanup(self):
        good, clean = self.message, self.log
        for self.message, self.log in ((good+good, clean), (good[:-1], clean),
                                       (good, clean.replace(b'R67_BUILD', b'BAD')),
                                       (good, clean.replace(b'python3', b'other')),
                                       (good, clean.replace(b'populated 0', b'populated 1')),
                                       (frame(bundle(source=bytes(32))), clean)):
            with patch.object(trial_runner, '_diagnose'), self.assertRaises(ValueError):
                build.build(self.deployment)
            self.assertFalse((self.root/'run').exists())

    def test_changed_host_and_guest_sources_stop_export(self):
        self.sources.side_effect = (SOURCE, {'file': (0o100644, b'drift')})
        with patch.object(trial_runner, '_diagnose'), self.assertRaises(ValueError):
            build.build(self.deployment)
        source, manifest = self.home/'src', self.home/'manifest.json'
        source.mkdir()
        manifest.write_bytes(INVENTORY)
        (source/'file').write_bytes(b'synthetic')
        (source/'file').chmod(0o644)
        with patch.object(Path, 'lstat', return_value=type('Info', (), dict(
                st_uid=0, st_mode=stat.S_IFREG | 0o644, st_size=9))):
            self.assertEqual(build._source(source, manifest), PIN)
            (source/'file').write_bytes(b'changed!!')
            with self.assertRaises(ValueError):
                build._source(source, manifest)

    def test_no_host_build(self):
        with self.assertRaises(ValueError):
            build.build(None)
        with self.assertRaises(ValueError):
            build._guest()
        self.spawn.assert_not_called()
