"""Only private fixtures and synthetic Linux headers. Do not start a guest."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import local_platform, local_products as cache, test_local_build


class Products(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.deployment = local_platform.Deployment(object(), base/'linux', 'a'*40, 'b'*64)
        self.pair = {'mu': test_local_build.PRODUCT, 'mu-study': test_local_build.STUDY}
        self.version = dict(commit='5'*40, product_sha256=cache.sha(self.pair['mu']),
                            binary_sha256=cache.sha(self.pair['mu-study']), source_sha256='1'*64)
        self.build = self.enterContext(patch('r67_r71.local_build.build', return_value=self.pair))

    def test_reuse_only_complete_read_only_product_pair(self):
        for _ in range(2):
            self.assertEqual(cache.prepare(self.deployment, self.version), self.pair)
        folder = cache._folder(self.deployment, '1'*64)
        for child in folder.iterdir():
            self.assertEqual(child.stat().st_mode & 0o777, 0o400)
        other = local_platform.Deployment(object(), self.deployment.client, 'a'*40, 'e'*64)
        with self.assertRaisesRegex(ValueError, 'inputs'):
            cache.load(other, self.version)
        with self.assertRaisesRegex(ValueError, 'product'):
            cache.load(self.deployment, dict(self.version, binary_sha256='f'*64))
        (folder/'mu').unlink()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            cache.prepare(self.deployment, self.version)
        self.build.assert_called_once_with(self.deployment, commit=self.version['commit'])

    def test_no_rebuild_on_missing_registered_product(self):
        with self.assertRaises(FileNotFoundError):
            cache.load(self.deployment, self.version)
        self.build.assert_not_called()

    def test_different_clean_build_is_not_cached(self):
        self.build.return_value = dict(self.pair, mu=b'wrong')
        with self.assertRaisesRegex(ValueError, 'clean build'):
            cache.prepare(self.deployment, self.version)
        self.assertFalse(cache._folder(self.deployment, '1'*64).exists())
