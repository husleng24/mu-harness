"""Inert archive and descriptor fixtures. No registry access."""
import json
from unittest.mock import patch
import unittest

from test_catalog import SyntheticInputs, write
from goal import blind, registry
from goal.seal import v


class Registry(SyntheticInputs, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.manifest_path = self.root/'plan'
        self.history = self.root/'history'
        write(self.manifest_path, self.manifest)
        write(self.history, dict(used_repositories=[]))
        self.paths = (self.manifest_path, self.archive, self.lock, self.history)
        self.pin = blind.pin(*self.paths)
        self.crane = self.root/'fixture'
        self.crane.touch()
        self.args = (*self.paths, self.pin, self.root, self.crane)

    def test_metadata_from_previous_private_download(self):
        with patch('subprocess.run', side_effect=AssertionError):
            result = registry.descriptors(*self.args)
            self.assertEqual(result, registry.descriptors(*self.args, index=result['index_sha256']))
        self.assertEqual(result['images'], 9)
        self.assertNotIn('private-', json.dumps(result))
        self.assertEqual(result['index_sha256'], v.sha((self.root/'index.json').read_bytes()))

    def test_no_implicit_refresh(self):
        result = registry.descriptors(*self.args)
        with self.assertRaises(ValueError):
            registry.descriptors(*self.args)
        with self.assertRaises(ValueError):
            registry.descriptors(*self.args, index='a'*64)
        item = self.root/'private-v1-manifest.json'
        item.write_bytes(item.read_bytes()+b' ')
        with self.assertRaises(ValueError):
            registry.descriptors(*self.args, index=result['index_sha256'])

    def test_storage_rejected_before_first_layer(self):
        result = registry.descriptors(*self.args)
        with patch('shutil.disk_usage') as free, patch('subprocess.run', side_effect=AssertionError):
            free.return_value.free = 1
            with self.assertRaisesRegex(ValueError, 'storage'):
                registry.descriptors(*self.args, index=result['index_sha256'], download=True)

    def test_reject_wrong_pin_before_acquisition(self):
        with patch('subprocess.run', side_effect=AssertionError), self.assertRaises(ValueError):
            registry.descriptors(*self.paths, '0'*64, self.root, self.crane)


if __name__ == '__main__':
    unittest.main()
