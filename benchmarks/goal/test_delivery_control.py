"""Check synthetic handoffs without a guest, input image, model or account."""
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery_control as c


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start = c.identity()
        self.payload = b"fixture"
        self.receipt = dict(base=self.start["head"], tip="a"*40, tree="b"*40,
                            patch_sha256="c"*64, bundle_sha256=c.v.sha(self.payload))

    def transcript(self, status="collected"):
        receipt = c.v.canonical(dict(self.receipt, status=status))
        bundle = ""
        if status == "collected":
            bundle = "BUNDLE\n" + base64.b64encode(self.payload).decode() + "\nEND_BUNDLE\n"
        return (f"JOB {c.v.sha(c.job())} MEMORY_MIB 8192 CPUS 2\n"
                "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880\n"
                f"FROZEN\n{'c'*64}  -\n{'a'*40}\n{'b'*40}\nRECEIPT\n{receipt}\n"
                f"{bundle}WORK_JOB_EXIT=0\nWORKSPACE_UNMOUNTED=1\n\nGUEST_EXIT=0\n").encode()

    def test_collect_preserves_original_bytes(self):
        self.assertIn(c.grade.CLEAN.encode(), c.job())
        self.assertEqual(c.read(self.transcript().replace(b"\n", b"\r\n"), self.root),
                         (self.receipt, self.payload))

    def test_collection_refusal_has_no_bundle(self):
        self.receipt.update(bundle_sha256="", patch_sha256="")
        with self.assertRaisesRegex(c.collect.Unavailable, "^empty_commit$"):
            c.read(self.transcript("empty_commit"), self.root)
        self.assertFalse((self.root/"collection/candidate.bundle").exists())

    def test_drift_timeout_or_unknown_cleanup(self):
        raw = self.transcript()
        for word in (c.v.sha(c.job()).encode(), b"AVAILABLE=5242880", b"WORK_JOB_EXIT=0",
                     b"WORKSPACE_UNMOUNTED=1", b"GUEST_EXIT=0", b"RECEIPT", b"FROZEN", b"BUNDLE"):
            with self.subTest(word=word), self.assertRaises(ValueError):
                c.read(raw.replace(word, b"failure"), self.root)
        for other in (raw + raw, b"x" * (c.observe.MAX_OUTPUT+1)):
            with self.assertRaises(ValueError):
                c.read(other, self.root)
        with self.assertRaisesRegex(ValueError, "does not match"):
            c.read(raw.replace(b"a"*40+b"\n", b"d"*40+b"\n"), self.root)

    def test_readonly_disk_and_identity_checks(self):
        disk = self.root/"input"
        disk.write_bytes(bytes(512))
        with patch.object(c, "identity", return_value={"disk_sha256": c.v.sha(bytes(512))}):
            with self.assertRaisesRegex(ValueError, "read-only"):
                c.check_disk(disk)
            disk.chmod(0o400)
            self.assertEqual(c.check_disk(disk), 1)
            other = self.root/"other"
            other.write_bytes(b"x"*512)
            other.chmod(0o400)
            with self.assertRaisesRegex(ValueError, "drift"):
                c.check_disk(other)


if __name__ == "__main__":
    unittest.main()
