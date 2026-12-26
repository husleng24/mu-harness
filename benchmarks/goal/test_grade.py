"""Local grader protocol checks. No credentials or archive are required."""
import base64
import io
import json
import subprocess
import tarfile
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch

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

    def test_accelerator_receipt(self):
        raw = self.receipt("nop")
        self.assertEqual(grade.parse(raw, self.task, "nop")["accelerator"], "tcg")
        boot = b"ACCEL_REQUEST=kvm\n"
        self.assertEqual(grade.parse(boot+raw, self.task, "nop")["accelerator"], "kvm")
        for prefix in [boot+boot, b"ACCEL_REQUEST=unknown\n"]:
            with self.assertRaises(ValueError):
                grade.parse(prefix+raw, self.task, "nop")

    def test_measured_program_and_boot_are_required_for_check(self):
        job = dict(job_sha256="c"*64, initrd_sha256="d"*64)
        for accel in ("tcg", "kvm"):
            start = f"JOB {job['job_sha256']} MEMORY_MIB 8192 CPUS 2\n".encode()
            if accel == "kvm":
                start += b"ACCEL_REQUEST=kvm\n"
            start += f"INITRD {job['initrd_sha256']}\n".encode()
            raw = start+self.receipt("nop")
            row = grade.calibration_row(raw, self.task, "nop", job)
            self.assertEqual(row["accelerator"], accel)
            self.assertEqual(row["log_sha256"], grade.v.sha(raw))
            self.assertEqual((row["cpu"], row["memory_mib"], row["guest_exit"]), (2, 8192, 0))
            for stale in (self.receipt("nop"), start+raw, raw.replace(b"8192", b"2048"),
                          raw.replace(b"c"*64, b"e"*64), raw.replace(b"d"*64, b"e"*64)):
                with self.assertRaises(ValueError):
                    grade.calibration_row(stale, self.task, "nop", job)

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

    def test_db_can_rotate_files_in_a_private_log_mount(self):
        name = "eicrud-keyset-pagination-cursor"
        image = json.loads(grade.images.SOURCE.read_bytes())["diagnostic"][name]["image"]
        command = ("cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory /app "
                   "&& git diff --binary 1234567 HEAD > /logs/artifacts/model.patch")
        files = {"task.toml": (f'[environment]\ndocker_image="{image}"\n'
                               f'[[verifier.collect]]\ncommand="{command}"\n').encode()}
        files.update({"tests/"+leaf: b"" for leaf in ("config.json", "grader.py", "test.patch", "test.sh")})
        with tempfile.TemporaryDirectory() as folder, patch.object(grade.images, 'catalog'), \
                patch.object(grade, 'material', return_value=files):
            cache = Path(folder)
            (cache/(name+"-config.json")).write_text('{"config":{"Env":[]}}')
            program = grade.job(cache, None, name, "nop").decode()
        stages = ["ulimit -n 65536", "test ! -L /mnt/var/log", "mount -t tmpfs -o mode=700,uid=1000",
                  "test -w /var/log", "test ! -e /var/log/mongod.log", "test -w /data/db", "MONGO_LOG=ready",
                  "inside /bin/bash /tests/test.sh"]
        offsets = [program.index(k) for k in stages]
        self.assertEqual(offsets, sorted(offsets))
        self.assertNotIn("chown -R 1000:1000 /mnt/var", program)
        self.assertNotIn("touch /mnt/var/log/mongod.log", program)
        self.assertIn(grade.CLEAN, program)

    def test_clean_state_requires_a_successful_status_command(self):
        for rc, output in [(0, ""), (1, ""), (0, " M changed")]:
            with self.subTest(exit=rc, output=output):
                run = subprocess.run(["/bin/bash", "-eu", "-c",
                                      'git() { printf "%s" "$fixture"; return "$result"; }\n' + grade.CLEAN],
                                     env=dict(fixture=output, result=str(rc)), capture_output=True)
                self.assertEqual(run.returncode == 0, rc == 0 and not output)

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
