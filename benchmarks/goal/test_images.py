"""Exercise local image identification without a registry or an executable."""
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import images


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PublicImage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = b'fixture'
        self.gz = gzip.compress(self.raw)
        self.key = "sha256:"+sha(self.gz)
        self.blob = self.root / self.key[7:]
        self.blob.write_bytes(self.gz)
        cfg = dict(architecture="amd64", os="linux", rootfs=dict(type="layers",
                   diff_ids=["sha256:"+sha(self.raw)]))
        data = json.dumps(cfg).encode()
        (self.root/"example-config.json").write_bytes(data)
        self.meta = dict(config=dict(size=len(data), digest="sha256:"+sha(data)), schemaVersion=2,
                         layers=[dict(digest=self.key, mediaType="application/test.gzip", size=len(self.gz))])
        self.manifest = self.root/"example-manifest.json"
        self.manifest.write_text(json.dumps(self.meta))
        self.tasks = dict(example=dict(expected_image_sha256=sha(data), image=images.REGISTRY+":local"))

    def test_verified(self):
        summary, entries = images.catalog(self.root, self.tasks)
        self.assertEqual(summary["example"]["architecture"], "amd64")
        self.assertEqual(images.obtain(self.root, None, (self.key, entries[self.key])), len(self.raw))

    def test_config_drift(self):
        (self.root/"example-config.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "config"):
            images.catalog(self.root, self.tasks)

    def test_untrusted_descriptor(self):
        self.meta["layers"][0]["digest"] = "sha256:../outside"
        self.manifest.write_text(json.dumps(self.meta))
        with self.assertRaisesRegex(ValueError, "metadata"):
            images.catalog(self.root, self.tasks)

    def test_missing_layer_and_different_rootfs(self):
        _, entries = images.catalog(self.root, self.tasks)
        with self.assertRaisesRegex(ValueError, "rootfs"):
            images.verify(self.blob, self.key, len(self.gz), "sha256:"+sha(b""))
        self.blob.unlink()
        with self.assertRaisesRegex(ValueError, "layer size"):
            images.obtain(self.root, None, (self.key, entries[self.key]))

    def test_same_size_different_blob(self):
        self.blob.write_bytes(b"\0" * len(self.gz))
        with self.assertRaisesRegex(ValueError, "compressed"):
            images.verify(self.blob, self.key, len(self.gz), "sha256:"+sha(self.raw))


if __name__ == "__main__":
    unittest.main()

