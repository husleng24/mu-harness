"""Synthetic public archives and a temporary adapter, with no client or guest execution."""
from base64 import b64encode
from contextlib import redirect_stdout
from hashlib import sha256, sha512
from io import BytesIO, StringIO
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from . import native_image as image


PI = '@earendil-works/pi-coding-agent'
CODEX = '@openai/codex'
NODE = 'node-linux-x64'
SAMPLE = b'fake instruction template'


class NativeIdentity(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(image.preflight, 'HERE', self.root))
        self.enterContext(patch.object(image, 'PROMPT', (b'fake', len(SAMPLE), sha256(SAMPLE).hexdigest())))
        self.lock = {}
        self.package(PI, b'pi')
        self.package(CODEX, SAMPLE)
        self.package(NODE, b'node')
        self.source = self.root/'native_console.py'
        self.source.write_bytes(b'# example\n')
        assets = image.assets

        def sources(client):
            for name, path, mode in assets(client):
                yield name, self.source if path.name == self.source.name else path, mode

        self.enterContext(patch.object(image, 'assets', sources))

    def package(self, name, data):
        leaf, dest = {PI: ('pi.tgz', 'dist/bundle/cli.js'), NODE: ('node.tgz', 'bin/node'),
                      CODEX: ('codex.tgz', 'vendor/x86_64-unknown-linux-musl/bin/codex')}[name]
        path = self.root/leaf
        with tarfile.open(path, 'w:gz') as archive:
            entry = tarfile.TarInfo('package/'+dest)
            entry.size = len(data)
            entry.mode = 0o644 if name == PI else 0o755
            archive.addfile(entry, BytesIO(data))
        raw = path.read_bytes()
        version = {PI: image.RELEASE['pi'], NODE: '24.21.0', CODEX: image.RELEASE['codex']+'-linux-x64'}
        self.lock[name] = dict(version=version[name], url='https://registry.npmjs.org/demo/'+leaf,
                               size=len(raw), sha256=sha256(raw).hexdigest(),
                               integrity='sha512-'+b64encode(sha512(raw).digest()).decode())
        base = {PI: self.lock[PI], CODEX: dict(version=image.RELEASE['codex']+'-linux-arm64'),
                'node-linux-arm64': dict(version=version[NODE])}
        (self.root/'packages.json').write_text(json.dumps(base))
        (self.root/'packages-x86_64.json').write_text(json.dumps({k: v for k, v in self.lock.items() if k != PI}))

    def version(self, client):
        class Inventory:
            seen = set()

            def add(self, name, mode, raw):
                self.seen.add(name)

        pin = image.install(Inventory(), self.root, client)
        binary = b'pi' if client == 'pi' else SAMPLE
        version = dict(pin, binary_sha256=sha256(binary).hexdigest(),
                       config_sha256='1'*64, executor_sha256='2'*64)
        if client == 'pi':
            version['node_sha256'] = sha256(b'node').hexdigest()
        return version

    def test_recheck_only_existing_bytes_once(self):
        for client in ('pi', 'codex'):
            version = self.version(client)
            before = {p: p.read_bytes() for p in self.root.iterdir()}
            with patch.object(image.preflight, 'packages', wraps=image.preflight.packages) as packages:
                self.assertIsNone(image.verify(self.root, client, version))
                packages.assert_called_once()
            self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
            for k in version:
                invalid = 'a'*64 if k not in ('config_sha256', 'executor_sha256') else 'invalid'
                with self.subTest(client=client, field=k), self.assertRaises(ValueError):
                    image.verify(self.root, client, dict(version, **{k: invalid}))
                with self.subTest(client=client, missing=k), self.assertRaises(ValueError):
                    image.verify(self.root, client, {n: v for n, v in version.items() if n != k})
            with self.assertRaises(ValueError):
                image.verify(self.root, client, dict(version, other=True))

    def test_changed_adapter_or_package_after_success(self):
        client = 'pi'
        version = self.version(client)
        image.verify(self.root, client, version)
        self.source.write_bytes(b'# changed\n')
        with self.assertRaises(ValueError):
            image.verify(self.root, client, version)
        self.source.write_bytes(b'# example\n')
        path = self.root/'pi.tgz'
        data = path.read_bytes()
        path.write_bytes(data[:-1]+bytes([data[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            image.verify(self.root, client, version)
        # Even a self-consistent new archive and lock cannot change the frozen entry.
        self.package(PI, b'other')
        with self.assertRaises(ValueError):
            image.verify(self.root, client, version)

    def test_changed_codex_catalog(self):
        version = self.version('codex')
        with patch.object(image, '_catalog', return_value=b'changed'), self.assertRaises(ValueError):
            image.verify(self.root, 'codex', version)
