"""Synthetic D1 console, disk and metadata only. No guest, account or network."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_commit as r


class Independent(unittest.TestCase):
    def stub(self, target, name, **kwargs):
        return self.enterContext(patch.object(target, name, **kwargs))

    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.project / "commit-grader"
        self.disk = self.project / "input.disk"
        self.disk.write_bytes(b"x"*512)
        self.disk.chmod(0o400)
        source = r.v.parse(r.images.SOURCE.read_bytes())
        self.task = source["diagnostic"][r.NAME]
        sha = r.v.sha(self.disk.read_bytes())
        self.spec = dict(id=r.NAME, disk=dict(bytes=512, disk_sha256=sha,
                                             config_sha256=self.task["expected_image_sha256"]),
                         identity=dict(clean=True, head="a"*40, tree="b"*40, disk_sha256=sha),
                         verifier_sha256=self.task["verifier_sha256"])
        self.bundle = b"private synthetic object"
        self.delivery = dict(base="a"*40, tip="c"*40, tree="d"*40,
                             bundle_sha256=r.v.sha(self.bundle), patch_sha256=r.v.sha(b"fixture"))
        self.rewards = dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108)
        self.stub(r.platform, "system", return_value="Linux")
        self.stub(r.platform, "machine", return_value="x86_64")
        self.stub(r.os, "geteuid", return_value=1000)
        self.boot = self.stub(r.runner_grade, "execute", side_effect=self.launch)
        self.download = self.stub(r.fetch, "_download")
        self.read = self.stub(r.fetch, "_read")
        self.stub(r.fetch, "_crane")
        self.stub(r.time, "sleep")
        self.catalog = self.stub(r.images, "catalog", return_value=({r.NAME: dict(architecture="amd64")}, {}))
        self.transform = lambda raw: raw

    def ready(self):
        self.cache.mkdir()
        (self.cache / (r.NAME+"-config.json")).write_bytes(b'{"config":{"Env":[]}}')
        spec = ('[environment]\ndocker_image = "' + self.task["image"] + '"\n[[verifier.collect]]\n'
                'command = "cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory '
                '/app && git diff --binary aaaaaaa HEAD > /logs/artifacts/model.patch"\n')
        files = {"task.toml": spec.encode()}
        files.update({"tests/"+k: b"private verifier" for k in ("config.json", "test.sh", "grader.py", "test.patch")})
        self.stub(r.grade, "material", return_value=files)

    def launch(self, project, jobflag, script, diskflag, disk, *, timeout):
        self.assertEqual((project, jobflag, diskflag, disk, timeout),
                         (self.project, "--job", "--disk", self.disk, 1800))
        program = script.read_bytes()
        self.assertIn(base64.encodebytes(self.bundle), program)
        self.assertNotIn(b"reference.patch", program)
        result = base64.b64encode(r.v.canonical(self.rewards).encode()).decode()
        return self.transform((f"JOB {r.v.sha(program)} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\n"
                               f"INITRD {'e'*64}\nARCH=x86_64 KERNEL=6.12.0-virt NET=lo\r\n"
                               "DISK=/dev/vda RO=1 SECTORS=1\r\nPREPARE\r\nUNPACKED\r\n"
                               f"HEAD {'a'*40}\r\n{'b'*40}\r\nCOLLECTED\r\n"
                               f"{self.delivery['patch_sha256']}  /mnt/logs/artifacts/model.patch\r\n"
                               f"VERIFIER_EXIT=0\r\nREWARD\r\n{result}\r\nEND_REWARD\r\n\nGUEST_EXIT=0\n").encode())

    def verify(self):
        return r.verify(self.project, self.spec, self.delivery, self.bundle)

    def test_prepare_only_pinned_archive_and_d1_metadata(self):
        r.prepare(self.project, self.spec)
        self.download.assert_called_once_with(r.fetch.ARCHIVE, self.cache / "archive.tar.gz",
                                              r.v.parse(r.images.SOURCE.read_bytes())["archive_sha256"])
        self.assertEqual([c.args[0][1:] for c in self.read.call_args_list],
                         [[k, self.task["image"]] for k in ("manifest", "config")])
        self.catalog.assert_called_once_with(self.cache, {r.NAME: self.task})
        self.boot.assert_not_called()

    def test_wrong_task_or_grader_cannot_fetch_or_run(self):
        for bad in [dict(id="other"), dict(verifier_sha256="0"*64),
                    dict(identity=dict(self.spec["identity"], clean=False)),
                    dict(disk=dict(self.spec["disk"], config_sha256="1"*64))]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    r.prepare(self.project, dict(self.spec, **bad))
                with self.assertRaises(ValueError):
                    r.verify(self.project, dict(self.spec, **bad), self.delivery, self.bundle)
        self.download.assert_not_called()
        self.read.assert_not_called()
        self.boot.assert_not_called()

    def test_rebuilds_job_and_releases_only_measured_digests(self):
        self.ready()
        proof = self.verify()
        self.boot.assert_called_once()
        self.assertFalse(self.boot.call_args.args[2].exists())
        self.assertEqual(proof["rewards"], self.rewards)
        for field, value in dict(self.delivery, arch="x86_64", cpu=2, memory_mib=8192,
                                 accelerator="kvm", initrd_sha256="e"*64, guest_exit=0, ancestor=True,
                                 verifier_sha256=self.spec["verifier_sha256"],
                                 input_sha256=self.spec["disk"]["disk_sha256"]).items():
            self.assertEqual(proof[field], value)
        self.assertNotIn("private", r.v.canonical(proof))
        self.assertNotIn(base64.b64encode(self.bundle).decode(), r.v.canonical(proof))

    def test_boot_receipt_must_be_unambiguous(self):
        self.ready()
        for old, new in [(b"8192 CPUS 2", b"8192 CPUS 1"), (b"INITRD ", b"INITRD x"),
                         (b"INITRD ", b"JOB second\nINITRD "),
                         (b"ARCH=x86_64", b"ARCH=aarch64"), (b"NET=lo", b"NET=lo,eth0"),
                         (b"SECTORS=1", b"SECTORS=10"), (b"ACCEL_REQUEST=kvm", b""),
                         (b"HEAD "+b"a"*40, b"HEAD "+b"0"*40), (b"RO=1", b"RO=0"),
                         (b"GUEST_EXIT=0", b"GUEST_EXIT=1\nGUEST_EXIT=0"),
                         (b"VERIFIER_EXIT=0", b"VERIFIER_EXIT=1\nVERIFIER_EXIT=0")]:
            self.transform = lambda raw: raw.replace(old, new)
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.verify()

    def test_negative_control_requires_exact_counts(self):
        self.ready()
        for bad in [dict(reward=1), dict(p2p_passed=1403), dict(f2p_passed=1), dict(f2p_total=107)]:
            with self.subTest(bad=bad), patch.dict(self.rewards, bad), self.assertRaises(ValueError):
                self.verify()

    def test_changed_bundle_and_disk_fail_before_launch(self):
        self.ready()
        with self.assertRaises(ValueError):
            r.verify(self.project, self.spec, self.delivery, self.bundle+b"x")
        self.disk.chmod(0o600)
        with self.assertRaises(ValueError):
            self.verify()
        self.boot.assert_not_called()

    def test_late_receipt_is_discarded(self):
        self.ready()
        self.stub(r.time, "monotonic_ns", side_effect=[0, 1_800_000_000_000])
        with self.assertRaises(ValueError):
            self.verify()
        self.boot.assert_called_once()
        self.assertFalse(self.boot.call_args.args[2].exists())

    def test_post_boot_disk_drift_discards_receipt(self):
        self.ready()
        def change(raw):
            self.disk.chmod(0o600)
            self.disk.write_bytes(b"y"*512)
            self.disk.chmod(0o400)
            return raw
        self.transform = change
        with self.assertRaises(ValueError):
            self.verify()
        self.boot.assert_called_once()


if __name__ == "__main__":
    unittest.main()
