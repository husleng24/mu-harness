"""Temporary synthetic Debian archive and local cache only. No downloads or binaries."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from . import local_inputs as api


def archive(data):
    buf = io.BytesIO()
    with tarfile.open(mode='w:xz', fileobj=buf) as tar:
        item = tarfile.TarInfo('./usr/bin/patchelf')
        item.size = len(data)
        tar.addfile(item, io.BytesIO(data))
    value = buf.getvalue()
    return b'!<arch>\n' + b'data.tar.xz'.ljust(48) + str(len(value)).encode().ljust(10) + b'`\n' + value


def entry(data):
    return ('https://example.invalid/', hashlib.sha256(data).hexdigest(), len(data))


class Inputs(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data = {'patchelf.deb': archive(b'demo'), 'kernel': b'test'}
        self.enterContext(patch.object(api, 'INSTALLER', entry(self.data['patchelf.deb'])))
        self.enterContext(patch.object(api, 'ELF_SHA256', entry(b'demo')[1]))
        self.enterContext(patch.object(api.runner, 'plan', side_effect=lambda: {'inputs/kernel': entry(b'test')}))
        self.fetch = self.enterContext(patch.object(api.runner, 'download',
            side_effect=lambda p, *args: p.write_bytes(self.data[p.name])))

    def test_explicit_fetch_and_offline_replay(self):
        with self.assertRaises(FileNotFoundError):
            api.verify(self.root)
        self.fetch.assert_not_called()
        first = api.verify(self.root, prepare=True)
        self.assertEqual(first['archives'], 2)
        self.assertEqual(self.fetch.call_count, 2)
        self.fetch.reset_mock()
        self.assertEqual(api.patchelf(self.root), b'demo')
        self.assertEqual(first, api.verify(self.root))
        self.assertEqual(first, api.verify(self.root, prepare=True))
        self.fetch.assert_not_called()
        (self.root / 'inputs/kernel').unlink()
        self.assertEqual(first, api.verify(self.root, prepare=True))
        self.fetch.assert_called_once()
        self.assertEqual(self.fetch.call_args.args[0].name, 'kernel')

    def test_no_implicit_repair_or_unverified_installer(self):
        api.verify(self.root, prepare=True)
        self.fetch.reset_mock()
        with patch.object(api, 'ELF_SHA256', '0' * 64), self.assertRaises(ValueError):
            api.patchelf(self.root)
        package = self.root / 'patchelf.deb'
        package.write_bytes(b'x' * package.stat().st_size)
        with self.assertRaises(ValueError):
            api.patchelf(self.root)
        with self.assertRaises(ValueError):
            api.verify(self.root, prepare=True)
        self.fetch.assert_not_called()

    def test_private_directory_and_regular_files(self):
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            api.verify(self.root, prepare=True)
        self.fetch.assert_not_called()
        self.root.chmod(0o700)
        api.verify(self.root, prepare=True)
        alias = self.root / 'alias'
        package = self.root / 'patchelf.deb'
        package.rename(alias)
        package.symlink_to(alias)
        with self.assertRaises(ValueError):
            api.patchelf(self.root)

    def test_interrupted_download_is_never_published(self):
        def interrupt(path, *args):
            path.write_bytes(b'partial')
            raise OSError()

        self.fetch.side_effect = interrupt
        with self.assertRaises(OSError):
            api.verify(self.root, prepare=True)
        self.assertFalse(any(path.is_file() for path in self.root.rglob('*')))
