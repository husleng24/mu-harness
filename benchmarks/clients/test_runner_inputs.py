"""Exercise the runner download plan with public locks and a fake curl only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import runner_inputs as runner


class RunnerInputs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_real_locks_cover_exact_x86_inputs(self):
        files = runner.plan()
        self.assertEqual(len(files), 176 + 1 + 3 + 7)
        self.assertEqual(sum(size for key, (_, _, size) in files.items() if key.startswith('inputs/deb/')),
                         135846200)
        self.assertTrue(files['inputs/deb/git.deb'][0].startswith('https://deb.debian.org/debian/pool/main/g/git/'))
        self.assertIn('releases/x86_64/netboot-3.22.8/vmlinuz-virt', files['inputs/vmlinuz-virt'][0])
        for name, sha in runner.launch.AMD64_RUNTIME.items():
            self.assertEqual(files['runtime/'+name], (runner.ALPINE+'main/x86_64/'+name, sha, None))
        self.assertIn('cache/node-linux-x64-24.21.0.tgz', files)
        self.assertIn('cache/codex-0.180.0-linux-x64.tgz', files)
        self.assertNotIn('arm64', str(files))

    def test_reject_foreign_urls_and_duplicate_destinations_before_download(self):
        lock = (runner.HERE / 'packages.json').read_bytes()
        extra = (runner.HERE / 'packages-x86_64.json').read_bytes()
        for url in ('http://registry.npmjs.org/item.tgz', 'https://example.org/item.tgz',
                    'https://registry.npmjs.org/item.tgz?other',
                    json.loads(lock)['jiti']['url']):
            changes = json.loads(extra)
            changes['node-linux-x64']['url'] = url
            with self.subTest(url=url), patch.object(Path, 'read_bytes', side_effect=[lock, json.dumps(changes)]), \
                    patch.object(subprocess, 'run') as curl:
                with self.assertRaises(ValueError):
                    runner.prepare(self.root)
                curl.assert_not_called()
                self.assertEqual(list(self.root.iterdir()), [])

    def collect(self, raw, size, digest, *, status=0):
        def fake(args, **kwargs):
            self.assertEqual(args[:2], ['/usr/bin/curl', '-q'])
            self.assertEqual(args[args.index('--proto')+1], '=https')
            self.assertEqual(set(kwargs['env']), {'HOME'})
            self.assertEqual(list(Path(kwargs['env']['HOME']).iterdir()), [])
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            kwargs['stdout'].write(raw)
            if status:
                raise subprocess.CalledProcessError(status, args)

        entries = {name: ('https://registry.npmjs.org/item.tgz', digest, size) for name in
                   ['inputs/deb/pkg.deb', 'runtime/test.apk', 'cache/item.tgz']}
        with patch.object(runner, 'plan', return_value=entries), patch.object(subprocess, 'run', side_effect=fake):
            runner.prepare(self.root)
        self.assertEqual({p.relative_to(self.root).as_posix(): p.read_bytes()
                          for p in self.root.rglob('*') if p.is_file()}, dict.fromkeys(entries, raw))

    def test_offline_layout_and_empty_private_home(self):
        self.collect(b'known', 5, hashlib.sha256(b'known').hexdigest())

    def test_wrong_length_hash_or_transfer_leaves_nothing(self):
        digest = hashlib.sha256(b'known').hexdigest()
        for size, sha, code in [(4, digest, 0), (6, digest, 0), (None, '0'*64, 0), (5, digest, 22)]:
            with self.subTest(size=size, code=code), self.assertRaises(ValueError):
                self.collect(b'known', size, sha, status=code)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_interrupted_after_first_file_never_exposes_partial_inputs(self):
        def fake(args, **kwargs):
            if args[-1].endswith('second.tgz'):
                raise subprocess.TimeoutExpired(args, 180)
            kwargs['stdout'].write(b'ok')

        entries = {'cache/'+name: ('https://registry.npmjs.org/'+name, hashlib.sha256(b'ok').hexdigest(), 2)
                   for name in ('first.tgz', 'second.tgz')}
        with patch.object(runner, 'plan', return_value=entries), patch.object(subprocess, 'run', side_effect=fake) as curl:
            with self.assertRaisesRegex(ValueError, 'second.tgz'):
                runner.prepare(self.root)
            self.assertEqual(curl.call_count, 2)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_no_reuse_or_public_directory(self):
        with patch.object(subprocess, 'run') as curl:
            link = self.root/'link'
            link.symlink_to(self.root)
            self.addCleanup(self.root.chmod, 0o700)
            for directory in (link, self.root):
                with self.assertRaises(ValueError):
                    runner.prepare(directory)
            link.unlink()
            self.root.chmod(0o755)
            with self.assertRaises(ValueError):
                runner.prepare(self.root)
            curl.assert_not_called()


if __name__ == '__main__':
    unittest.main()
