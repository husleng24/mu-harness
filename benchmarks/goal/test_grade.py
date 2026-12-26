"""Local grader protocol checks. No credentials or archive are required."""
import base64
import io
import json
import tarfile
import unittest

import grade
import rootfs


class Grade(unittest.TestCase):
    task = list(grade.v.D)[0]

    def receipt(self, mode):
        _, new, old = grade.v.D[self.task]
        solved = int(mode == "oracle")
        scores = dict(reward=solved, p2p_passed=old, p2p_total=old, f2p_passed=new*solved, f2p_total=new)
        patch_digest = grade.v.sha(b'changes' if solved else b'')
        data = base64.b64encode(json.dumps(scores).encode()).decode()
        return (f"ARCH=x86_64 KERNEL=selftest NET=lo\nDISK=/dev/vda RO=1 SECTORS=1\nPREPARE\nUNPACKED\n"
                f"HEAD {'a'*40}\n{'b'*40}\nCOLLECTED\n{patch_digest}  /mnt/logs/artifacts/model.patch\n"
                f"VERIFIER_EXIT=0\nREWARD\n{data}\nEND_REWARD\nGUEST_EXIT=0\n").encode()

    def test_positive_and_negative(self):
        rows = [grade.parse(self.receipt(c), self.task, c) for c in ("nop", "oracle")]
        grade.v.deep_swe.verify_controls(self.task, rows)

    def test_stale_control(self):
        with self.assertRaisesRegex(ValueError, "unexpected control"):
            grade.parse(self.receipt("nop"), self.task, "oracle")

    def test_failed_environment(self):
        raw = self.receipt("nop")
        for field in (b"GUEST_EXIT=0", b"VERIFIER_EXIT=0", b"NET=lo", b"RO=1"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                grade.parse(raw.replace(field, b"unavailable"), self.task, "nop")

    def test_wrong_tree_or_multiple_results(self):
        raw = self.receipt("oracle")
        for data in (raw.replace(b"a"*40, b"a"*7), raw+raw):
            with self.assertRaises(ValueError):
                grade.parse(data, self.task, "oracle")

    def test_tar_members_are_data(self):
        buf = io.BytesIO()
        with tarfile.open(mode="w", fileobj=buf) as stream:
            rootfs.member(stream, "config.json", b"payload")
        buf.seek(0)
        with tarfile.open(fileobj=buf) as archive:
            data, = archive
            self.assertTrue(data.isfile())
            self.assertEqual(archive.extractfile(data).read(), b"payload")


if __name__ == "__main__":
    unittest.main()
