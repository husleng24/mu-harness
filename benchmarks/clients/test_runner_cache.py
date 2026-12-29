"""Exercise the exact public input boundary with invented cache files only."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import runner_cache as c


class Cache(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root/'shared'
        self.source.mkdir(mode=0o700)
        self.client = self.root/'client'
        self.client.mkdir(mode=0o700)
        self.project = self.client/'project'
        self.project.mkdir(mode=0o700)
        self.slot = 'D1'
        self.enterContext(patch.dict(c.MANIFESTS, fixture=c.v.sha(b'{}')))
        self.spec = dict(id='fixture', disk=dict(bytes=512, disk_sha256=c.v.sha(b'X'*512), config_sha256=c.v.sha(b'{}')))
        self.files = {'inputs/deb/public.deb': b'one', 'cache/client.tgz': b'two',
                      'runtime/pkg.apk': b'three', 'inputs/vmlinuz-virt': b'kernel'}
        self.boot = {'inputs/vmlinuz-virt': b'kernel', 'extra/guest': b'boot'}
        self.enterContext(patch.object(c.workspace, 'diagnostic', return_value=self.spec))
        self.enterContext(patch.object(c.workspace, 'source', return_value=('D1', {}, dict(image='locked'))))
        self.metadata = self.enterContext(patch.object(c.workspace.images, 'catalog',
                                                       return_value=({'fixture': {'architecture': 'amd64'}}, {})))
        self.enterContext(patch.object(c.runner_inputs, 'plan', return_value={
            k: ('https://example.test/'+k, hashlib.sha256(x).hexdigest(), len(x))
            for k, x in self.files.items()}))
        self.enterContext(patch.object(c, 'boot_files', return_value={
            k: c.v.sha(x) for k, x in self.boot.items()}))
        self.client_build = self.enterContext(patch.object(c.runner_inputs, 'prepare',
            side_effect=lambda root: self.populate(root, self.files)))
        self.boot_build = self.enterContext(patch.object(c.workspace, 'prepare_boot',
            side_effect=lambda root: self.populate(root, self.boot)))
        def disk(root, *_):
            self.populate(root, {'input.disk': b'X'*512, 'commit-grader/fixture-manifest.json': b'{}',
                                 'commit-grader/fixture-config.json': b'{}'})
            (root/'input.disk').chmod(0o400)
        self.disk_build = self.enterContext(patch.object(c.workspace, 'prepare_disk', side_effect=disk))

    def populate(self, root, files):
        for key, data in files.items():
            path = root/key
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)

    def test_hit_rechecks_without_fetching_and_only_exposes_fresh_workdirs(self):
        c.prepare(self.source, self.slot)
        c.prepare(self.source, self.slot)
        c.consume(self.source, self.client, self.project, self.slot)
        self.assertEqual((self.client_build.call_count, self.boot_build.call_count, self.disk_build.call_count),
                         (1, 1, 1))
        for dest, files in ((self.client, self.files), (self.project, self.boot)):
            for key, data in files.items():
                self.assertEqual((dest/key).read_bytes(), data)
        self.assertEqual((self.project/'input.disk').read_bytes(), b'X'*512)
        self.assertFalse((self.project/'input.disk').stat().st_mode & 0o222)

    def test_tools_only_rechecks_without_materializing_a_task(self):
        c.prepare_tools(self.source)
        c.prepare_tools(self.source)
        c.consume_tools(self.source, self.project, client=self.client)
        self.assertEqual((self.client_build.call_count, self.boot_build.call_count), (1, 1))
        self.disk_build.assert_not_called()
        c.workspace.diagnostic.assert_not_called()
        self.assertEqual({p.name for p in self.project.iterdir()}, {'inputs', 'extra'})
        self.assertEqual((self.client/'cache/client.tgz').read_bytes(), b'two')

    def test_grader_only_takes_verified_boot_inputs_and_never_refills(self):
        c.prepare_tools(self.source)
        file = self.source/'tools/boot/inputs/vmlinuz-virt'
        file.write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            c.consume_tools(self.source, self.project)
        self.assertEqual(list(self.project.iterdir()), [])
        file.write_bytes(b'kernel')
        extra = self.source/'tools/assignment.json'
        extra.write_bytes(b'private')
        with self.assertRaises(ValueError):
            c.consume_tools(self.source, self.project)
        extra.unlink()
        c.consume_tools(self.source, self.project)
        self.assertEqual({p.name for p in self.project.iterdir()}, {'inputs'})
        self.assertEqual((self.project/'inputs/vmlinuz-virt').read_bytes(), b'kernel')
        with self.assertRaises(ValueError):
            c.consume_tools(self.source, self.project)
        self.disk_build.assert_not_called()
        self.assertEqual((self.client_build.call_count, self.boot_build.call_count), (1, 1))

    def test_bad_restores_stop_before_use_or_refill(self):
        c.prepare(self.source, self.slot)
        for path in ('tools/client/cache/client.tgz', 'tools/boot/extra/guest', 'D1/input.disk',
                     'D1/commit-grader/fixture-manifest.json', 'D1/commit-grader/fixture-config.json'):
            file = self.source/path
            raw = file.read_bytes()
            file.chmod(0o600)
            file.write_bytes(b'X' if len(raw) != 512 else b'Z'*512)
            file.chmod(0o400)
            with self.subTest(path=path), self.assertRaises(ValueError):
                c.consume(self.source, self.client, self.project, self.slot)
            file.chmod(0o600)
            file.write_bytes(raw)
            file.chmod(0o400)
        folder = self.source/'D1/commit-grader'
        for extra in ('archive.tar.gz', 'private.json', 'endpoint.key'):
            (folder/extra).touch()
            with self.assertRaises(ValueError):
                c.prepare(self.source, self.slot)
            (folder/extra).unlink()
        (folder/'link').symlink_to(self.project)
        with self.assertRaises(ValueError):
            c.prepare(self.source, self.slot)
        self.assertEqual(self.disk_build.call_count, 1)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_no_holdout_or_partial_cache(self):
        for slot in ('V1', 'T2', '..', 'D4'):
            with self.assertRaises(ValueError):
                c.prepare(self.source, slot)
        self.client_build.assert_not_called()
        (self.source/'tools').mkdir()
        with self.assertRaises(ValueError):
            c.prepare(self.source, 'D1')
        self.client_build.assert_not_called()


if __name__ == '__main__':
    unittest.main()
