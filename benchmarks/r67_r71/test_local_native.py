"""Local native controls with a synthetic serial transcript and no executable guest."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from . import local_guest, native_runner as runner

calibration = runner.calibration


class LocalNative(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=home))
        self.root = home/'.mu-r67-private/qemu'
        self.root.mkdir(parents=True)
        self.local = local_guest.Local(self.root/'executable', self.root/'firmware', 'a'*64)
        self.enterContext(patch.object(local_guest.Local, 'environment', return_value={'LC_ALL': 'C'}))
        self.enterContext(patch.object(local_guest.local_inputs, 'patchelf', return_value=b'ELF'))
        self.enterContext(patch.object(runner.matrix.launch, 'checked', return_value=b'kernel'))
        self.enterContext(patch.object(runner.matrix.launch.Initramfs, 'system'))
        self.install = self.enterContext(patch.object(runner.native_image, 'install'))
        self.spawn = self.enterContext(patch.object(calibration.subprocess, 'Popen', side_effect=self.boot))
        self.enterContext(patch.object(calibration.time, 'monotonic', return_value=1000))

    def transcript(self, client):
        pin = dict(entry=client, release=runner.native_image.RELEASE[client],
                   source_sha256='a'*64, adapter_sha256='b'*64)
        self.install.return_value = pin
        version = dict(pin, binary_sha256='c'*64, config_sha256='d'*64)
        if client == 'pi':
            version['node_sha256'] = 'e'*64
        output = b''
        for scenario, counts in (('repair', [4, 3, 0]), ('deny', [2, 0, 1]), ('budget', [1, 1, 0])):
            row = dict(scenario=scenario, counts=counts, blocked=scenario == 'budget', release=version,
                       initial_sha256='1'*64, final_sha256='1'*64)
            if scenario == 'repair':
                row.update(before=9, after=0, final_sha256='2'*64, patch_sha256='3'*64)
            output += b'R71 RESULT '+runner.matrix.canonical(row)+b'\n'
        return output+b'populated 0\nfrozen 0\nGUEST_EXIT=0\n'

    def boot(self, args, **kw):
        folder = kw['cwd']
        self.assertEqual(folder, self.root/'run')
        self.assertEqual(args[0], str(self.local.qemu))
        self.assertIn('tcg,thread=multi', args)
        self.assertIn('null', args)
        self.assertEqual(kw['pass_fds'], ())
        data = (folder/'initrd.cpio').read_bytes()
        self.assertIn(runner.JOB, data)
        self.digest = sha256(data).hexdigest()
        proc = self.process = MagicMock()
        proc.__enter__.return_value = proc
        proc.stdout = self.enterContext(tempfile.TemporaryFile())
        proc.stdout.write(self.output)
        proc.stdout.seek(0)
        proc.poll.return_value = proc.wait.return_value = 0
        return proc

    def test_native_controls_recheck_poweroff_identity_and_budget(self):
        for client in ('pi', 'codex'):
            self.output = self.transcript(client)
            result = runner.run(self.root, self.root/'cache', client, local=self.local)
            self.assertTrue(result['cleaned'] and result['synthetic'])
            self.assertEqual(result['image_sha256'], self.digest)
            self.assertEqual([c['scenario'] for c in result['controls']], ['repair', 'deny', 'budget'])
            self.process.wait.assert_called_once_with(timeout=900)
            self.assertFalse((self.root/'run').exists())
            for old, new in ((b'"blocked":true', b'"blocked":false'), (b'"deny"', b'"omit"'),
                             (b'"binary_sha256"', b'"other_sha256"')):
                self.output = self.transcript(client).replace(old, new)
                with self.assertRaises(ValueError):
                    runner.run(self.root, self.root/'cache', client, local=self.local)
                self.assertFalse((self.root/'run').exists())

    def test_failure_does_not_retry_on_another_platform(self):
        self.output = self.transcript('pi')
        with patch.object(calibration.select, 'select', return_value=([], [], [])), self.assertRaises(TimeoutError):
            runner.run(self.root, self.root/'cache', 'pi', local=self.local)
        self.spawn.assert_called_once()
        self.assertFalse((self.root/'run').exists())
        with patch.object(calibration.os, 'access', return_value=False), self.assertRaises(ValueError):
            runner.run(self.root, self.root/'cache', 'pi')
        self.spawn.assert_called_once()
