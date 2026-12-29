"""Offline checks for the public-only projection and measured KVM receipt path."""
import base64
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import runner_export
import runner_grade as r


class Runner(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = runner_export.controls(r.HERE.parents[1] / "docs/acceptance/r34-r41")

    def raw(self, key, mode, wrong=False):
        spec = self.plan[key]
        pins = spec["jobs"][mode]
        _, new, old = r.v.D[spec["id"]]
        done = int(mode == "oracle")
        result = dict(reward=done, p2p_passed=old-int(wrong), p2p_total=old, f2p_passed=new*done, f2p_total=new)
        return (f"JOB {pins['job_sha256']} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\n"
                f"INITRD {pins['initrd_sha256']}\nARCH=x86_64 KERNEL=test NET=lo\n"
                f"DISK=/dev/vda RO=1 SECTORS={spec['disk']['bytes']//512}\n"
                "NOFILE=65536\nMONGO_LOG=ready\n"
                f"HEAD {spec['identity']['head']}\n{spec['identity']['tree']}\n"
                f"{spec['patches'][mode]}  /mnt/logs/artifacts/model.patch\nVERIFIER_EXIT=0\n"
                f"REWARD\n{base64.b64encode(json.dumps(result).encode()).decode()}\nEND_REWARD\n"
                "GUEST_EXIT=0\n").encode()

    def test_only_public_baselines_and_minimal_grading_inputs(self):
        runner_export.export(self.root)
        names = {f.name for f in self.root.rglob("*") if f.is_file()}
        self.assertEqual(names, {"runner_fetch.py", "runner_grade.py", "grade.py", "images.py",
                                 "inventory.py", "catalog.py", "seal.py", "rootfs.py", "verify_goal.py",
                                 "source.json", "public.json", "init", "alpine.lock", "launch.py",
                                 "boot.py", "smoke.sh"})
        data = json.loads((self.root / "benchmarks/goal/public.json").read_bytes())
        self.assertEqual(list(data), ["D1", "D2", "D3"])
        self.assertEqual([s["id"] for s in data.values()], list(r.v.D))
        for spec in data.values():
            self.assertEqual(set(spec), {"disk", "identity", "id", "verifier_sha256", "patches", "jobs"})
            self.assertEqual(set(spec["jobs"]), {"nop", "oracle"})

    def test_wrong_accelerator_identity_input_and_db(self):
        spec = self.plan["D3"]
        raw = self.raw("D3", "oracle")
        self.assertTrue(r.measured(raw, spec, "oracle")["valid"])
        for change in (raw.replace(b"ACCEL_REQUEST=kvm\n", b""), raw.replace(b"SECTORS=", b"SECTORS=0"),
                       raw.replace(b"NOFILE=65536", b"NOFILE=100"), raw.replace(b"x86_64", b"aarch64"),
                       raw.replace(spec["identity"]["head"].encode(), b"1"*40),
                       raw.replace(spec["patches"]["oracle"].encode(), b"2"*64)):
            with self.assertRaises(ValueError):
                r.measured(change, spec, "oracle")

    def test_no_device_access_means_no_launch(self):
        with patch.object(r.os, "access", return_value=False), patch.object(subprocess, "run") as launch:
            with self.assertRaisesRegex(SystemExit, "KVM device unavailable"):
                r.execute(self.root, timeout=1800)
            launch.assert_not_called()

    def test_failed_boot_never_publishes_raw_guest_output(self):
        self.enterContext(patch.object(r.os, "access", return_value=True))
        raw = b"ACCEL_REQUEST=kvm\n::warning::private-guest-text\nQEMU exit 1\n"
        failed = subprocess.CompletedProcess([], 1, stdout=raw)
        with patch.object(subprocess, "run", return_value=failed) as start, \
                patch("sys.stdout", new_callable=io.StringIO) as report, self.assertRaises(ValueError):
            r.execute(self.root, timeout=1800)
        start.assert_called_once()
        self.assertIn("--kvm", start.call_args.args[0])
        self.assertEqual(set(start.call_args.kwargs["env"]), {"PATH", "TMPDIR", "LC_ALL"})
        self.assertNotIn("private-guest-text", report.getvalue())
        self.assertIn("QEMU exit 1", report.getvalue())
        self.assertIn(r.v.sha(raw), report.getvalue())

    def test_failed_smoke_cannot_start_any_control(self):
        with patch.object(r, "execute", return_value=b"GUEST_EXIT=0\n"), patch.object(r, "pair") as run:
            with self.assertRaises(ValueError):
                r.calibrate(self.root, self.root / "report", self.plan)
            run.assert_not_called()

    def test_retain_negative_counts_and_clean_work_directories(self):
        def fake(folder, work, key, spec):
            rows = [r.measured(self.raw(key, m, key == "D3"), spec, m) for m in ("nop", "oracle")]
            (work / "hidden").write_text("must be removed")
            return dict(rows=rows)
        fixture = b"ACCEL_REQUEST=kvm\nPAX_TAR_GZ=verified\nCHROOT=verified\nGUEST_EXIT=0\n"
        output = self.root / "results"
        with patch.object(r, "execute", return_value=fixture), patch.object(r, "pair", side_effect=fake):
            self.assertFalse(r.calibrate(self.root, output, self.plan))
        self.assertEqual(list(self.root.iterdir()), [output])
        for key in self.plan:
            data = json.loads((output / (key + ".json")).read_bytes())
            self.assertEqual(data["checks"], {"grade_" + key: key != "D3"})

    def test_resume_one_pair_with_the_complete_registered_plan(self):
        fixture = b"ACCEL_REQUEST=kvm\nPAX_TAR_GZ=verified\nCHROOT=verified\nGUEST_EXIT=0\n"
        output = self.root / "results"
        rows = [r.measured(self.raw("D3", m), self.plan["D3"], m) for m in ("nop", "oracle")]
        with patch.object(r, "execute", return_value=fixture) as launch, \
                patch.object(r, "pair", return_value=dict(rows=rows)) as pair:
            for plan, tag in [(self.plan, "V1"), ({"D3": self.plan["D3"]}, "D3")]:
                with self.assertRaises(ValueError):
                    r.calibrate(self.root, output, plan, only=tag)
            launch.assert_not_called()
            self.assertTrue(r.calibrate(self.root, output, self.plan, only="D3"))
            pair.assert_called_once()
            self.assertEqual(pair.call_args.args[2:], ("D3", self.plan["D3"]))
            self.assertEqual(list(output.iterdir()), [output / "D3.json"])

    def test_wrong_disk_does_not_start_job(self):
        spec = self.plan["D1"]
        with patch.object(r.rootfs, "export", return_value=dict(bytes=0, disk_sha256="bad")), \
                patch.object(r, "execute") as run:
            with self.assertRaisesRegex(ValueError, "different task input"):
                r.pair(self.root, self.root, "D1", spec)
            run.assert_not_called()

    def test_level_one_stream_has_no_timestamp_or_filename(self):
        data = bytes(range(256))*8193
        out = io.BytesIO()
        r.rootfs.compress(io.BytesIO(data), out)
        actual = subprocess.check_output([sys.executable, "-IB", r.rootfs.__file__, "--compress"], input=data)
        self.assertEqual(out.getvalue(), actual)
        self.assertEqual(actual[:9], bytes.fromhex("1f8b08000000000004"))
        self.assertEqual(gzip.decompress(actual), data)


if __name__ == "__main__":
    unittest.main()
