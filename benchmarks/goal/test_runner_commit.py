"""Synthetic public D consoles, disks and metadata only. No guest, account or network."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_commit as r
from test_catalog import SyntheticInputs, write
from test_runner_workspace import projection


class Launch(SyntheticInputs, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.plan = projection(self)
        self.enterContext(patch.object(r.images, "SOURCE", self.root / "source.json"))
        for slot, spec in self.plan.items():
            folder, name = self.root / slot, spec["id"]
            spec["identity"] = r.v.parse((folder / "identity.json").read_bytes())
            spec["disk"] = r.v.parse((folder / "disk.json").read_bytes())
            source = self.diagnostic[name]
            source.update(image=self.observed[slot]["image"], expected_image_sha256=spec["disk"]["config_sha256"])
            spec["verifier_sha256"] = source["verifier_sha256"]
            write(folder / "project.json", {k: spec["identity"][k] for k in ("head", "tree", "disk_sha256")})
            cache = folder / "commit-grader"
            cache.mkdir()
            (cache / "archive.tar.gz").write_bytes(self.archive.read_bytes())
            for suffix in ("-config.json", "-manifest.json"):
                (cache / (name+suffix)).write_bytes((self.root / (name+suffix)).read_bytes())
        write(r.workspace.PUBLIC, self.plan)
        self.source = dict(diagnostic=self.diagnostic, cpu=2, memory_mb=8192, storage_mb=20480,
                           archive_sha256=r.workspace.inventory.ARCHIVE)
        write(r.images.SOURCE, self.source)

    def test_only_instruction_bytes_and_launch_digests_leave_the_archive(self):
        for slot, spec in self.plan.items():
            with self.subTest(slot=slot):
                prompt, facts = r.launch_input(self.root / slot, spec)
                name = spec["id"]
                files = self.archive_data[name]
                row = r.grade.catalog.source(name, files, None, set())["row"]
                self.assertEqual(prompt, files["instruction.md"])
                self.assertEqual(set(facts), set(r.v.TASK_DIGESTS))
                self.assertEqual(facts, dict(start_sha256=row["start_sha256"], prompt_sha256=row["prompt_sha256"],
                                             verifier_sha256=row["verifier_sha256"],
                                             input_sha256=spec["disk"]["disk_sha256"],
                                             image_sha256=spec["disk"]["config_sha256"]))
                if slot == "D3":
                    self.assertNotEqual(facts["start_sha256"], r.v.object_digest(spec["identity"]["head"]))

    def test_prompt_preserves_original_bytes_and_rejects_bad_native_arguments(self):
        spec = self.plan["D1"]
        files = self.archive_data[spec["id"]]
        for prompt in (b"line 1\r\nline 2\n", b"", b"a\0b", b"\xff", b"x"*16385):
            with self.subTest(size=len(prompt)), patch.object(
                    r.grade, "material", return_value={**files, "instruction.md": prompt}):
                self.diagnostic[spec["id"]]["prompt_sha256"] = r.v.sha(prompt)
                write(r.images.SOURCE, self.source)
                if prompt.startswith(b"line"):
                    self.assertEqual(r.launch_input(self.root / "D1", spec)[0], prompt)
                else:
                    with self.assertRaises(ValueError):
                        r.launch_input(self.root / "D1", spec)

    def test_short_base_still_requires_full_pinned_head_and_tree(self):
        path = self.root / "D3" / "project.json"
        identity = r.v.parse(path.read_bytes())
        for key in identity:
            with self.subTest(key=key), self.assertRaises(ValueError):
                write(path, dict(identity, **{key: identity[key][:7]+"a"*len(identity[key][7:])}))
                r.launch_input(path.parent, self.plan["D3"])

    def test_recheck_selected_archive_image_disk_and_source(self):
        project, spec = self.root / "D2", self.plan["D2"]
        cache = project / "commit-grader"
        for path in (cache / "archive.tar.gz", cache / (spec["id"]+"-config.json"), project / "input.disk"):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.chmod(0o600)
                path.write_bytes(b"x"*len(original))
                path.chmod(0o400)
                with self.assertRaises(ValueError):
                    r.launch_input(project, spec)
                path.chmod(0o600)
                path.write_bytes(original)
                path.chmod(0o400)
        for key in ("prompt_sha256", "start_sha256", "verifier_sha256"):
            with self.subTest(key=key), patch.dict(self.diagnostic[spec["id"]], {key: "f"*64}):
                write(r.images.SOURCE, self.source)
                with patch.dict(spec, verifier_sha256=self.diagnostic[spec["id"]]["verifier_sha256"]):
                    write(r.workspace.PUBLIC, self.plan)
                    with self.assertRaises(ValueError):
                        r.launch_input(project, spec)


class Independent(unittest.TestCase):
    def stub(self, target, name, **kwargs):
        return self.enterContext(patch.object(target, name, **kwargs))

    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.project / "commit-grader"
        self.disk = self.project / "input.disk"
        self.disk.write_bytes(b"x"*512)
        self.disk.chmod(0o400)
        self.plan = projection(self)
        self.spec = self.plan["D1"]
        self.tasks = r.v.parse(r.images.SOURCE.read_bytes())["diagnostic"]
        self.task = self.tasks[r.NAME]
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
        self.catalog = self.stub(r.images, "catalog", return_value=({n: dict(architecture="amd64") for n in r.v.D}, {}))
        self.transform = lambda raw: raw

    def ready(self, slot="D1"):
        self.spec = self.plan[slot]
        name = self.spec["id"]
        self.task = self.tasks[name]
        self.delivery["base"] = self.spec["identity"]["head"]
        self.disk.chmod(0o600)
        self.disk.write_bytes(bytes([ord("x") + r.workspace.SLOTS.index(slot)])*512)
        self.disk.chmod(0o400)
        self.cache.mkdir(exist_ok=True)
        (self.cache / (name+"-config.json")).write_bytes(b'{"config":{"Env":[]}}')
        spec = ('[environment]\ndocker_image = "' + self.task["image"] + '"\n[[verifier.collect]]\n'
                'command = "cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory '
                '/app && git diff --binary ' + self.delivery["base"][:7] + ' HEAD > /logs/artifacts/model.patch"\n')
        files = {"task.toml": spec.encode()}
        files.update({"tests/"+k: b"private verifier" for k in ("config.json", "test.sh", "grader.py", "test.patch")})
        self.material = self.stub(r.grade, "material", return_value=files)
        program = r.grade.job(self.cache, self.cache / "archive.tar.gz", name, "nop")
        self.spec["jobs"]["nop"]["job_sha256"] = r.v.sha(program)
        r.workspace.PUBLIC.write_text(r.v.canonical(self.plan))
        _, new, old = r.v.D[name]
        self.rewards.update(f2p_total=new, p2p_total=old, p2p_passed=old)

    def launch(self, project, jobflag, script, diskflag, disk, *options, timeout):
        self.assertEqual((project, jobflag, diskflag, disk, timeout),
                         (self.project, "--job", "--disk", self.disk, 1800))
        program = script.read_bytes()
        if script.name == "commit.job":
            self.assertIn(base64.encodebytes(self.bundle), program)
            self.assertEqual(options, ())
            initrd, digest = "e"*64, self.delivery["patch_sha256"]
        else:
            self.assertEqual(script.name, "nop.job")
            self.assertNotIn(b"candidate.bundle", program)
            self.assertNotIn(base64.encodebytes(self.bundle), program)
            self.assertIn(b"test ! -s /logs/artifacts/model.patch", program)
            initrd, digest = self.spec["jobs"]["nop"]["initrd_sha256"], r.v.sha(b"")
            self.assertEqual(options, ("--expect-initrd", initrd))
        self.assertNotIn(b"reference.patch", program)
        result = base64.b64encode(r.v.canonical(self.rewards).encode()).decode()
        database = "NOFILE=65536\r\nMONGO_LOG=ready\r\n" if self.spec == self.plan["D3"] else ""
        health = "MONGO_LOG=written\r\nMONGO_LISTENING=yes\r\n" if database else ""
        identity = self.spec["identity"]
        return self.transform((f"JOB {r.v.sha(program)} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\n"
                               f"INITRD {initrd}\nARCH=x86_64 KERNEL=6.12.0-virt NET=lo\r\n"
                               "DISK=/dev/vda RO=1 SECTORS=1\r\nPREPARE\r\nUNPACKED\r\n"
                               f"{database}HEAD {identity['head']}\r\n{identity['tree']}\r\nCOLLECTED\r\n"
                               f"{digest}  /mnt/logs/artifacts/model.patch\r\n"
                               f"VERIFIER_EXIT=0\r\n{health}REWARD\r\n{result}\r\nEND_REWARD\r\n\nGUEST_EXIT=0\n").encode())

    def verify(self):
        return r.verify(self.project, self.spec, self.delivery, self.bundle)

    def evaluate(self, delivered):
        pair = (self.delivery, self.bundle) if delivered else (None, None)
        proof = r.evaluate(self.project, self.spec, *pair)
        expected = dict(nofile=65536, mongo_log=True, mongo_ready=True) if self.spec == self.plan["D3"] else None
        self.assertEqual(proof.get("database"), expected)
        return proof

    def test_commits_grade_all_d_on_actual_counts(self):
        for slot in r.workspace.SLOTS:
            with self.subTest(slot=slot):
                self.ready(slot)
                name = self.spec["id"]
                checksum, new, old = r.v.D[name]
                for passed, retained, reward in [(new, old, 1), (new-1, old-1, 0)]:
                    self.rewards.update(f2p_passed=passed, p2p_passed=retained, reward=reward)
                    proof = self.evaluate(True)
                    self.assertEqual(proof["task"], slot)
                    self.assertEqual(proof["checksum"], checksum)
                    self.assertEqual(proof["delivery"], "commit")
                    self.assertEqual(proof["rewards"], self.rewards)
                    self.assertEqual(proof["base"], self.spec["identity"]["head"])
                    self.assertEqual(proof["input_sha256"], self.spec["disk"]["disk_sha256"])
                    self.assertEqual(proof["verifier_sha256"], self.spec["verifier_sha256"])
                    self.assertEqual(self.material.call_args.args[1], name)
                    self.assertFalse(self.boot.call_args.args[2].exists())
                if slot != "D1":
                    with self.assertRaises(ValueError):
                        self.verify()
        self.assertEqual(self.boot.call_count, 6)

    def test_non_delivery_reboots_same_baseline_and_reads_each_score(self):
        for slot in r.workspace.SLOTS:
            with self.subTest(slot=slot):
                self.ready(slot)
                for loss in (0, 1):
                    self.rewards["p2p_passed"] = self.rewards["p2p_total"] - loss
                    proof = self.evaluate(False)
                    self.assertEqual(proof["delivery"], "none")
                    self.assertEqual(proof["task"], slot)
                    self.assertEqual(proof["rewards"], self.rewards)
                    self.assertEqual(proof["patch_sha256"], r.v.sha(b""))
                    self.assertEqual(proof["tree"], self.spec["identity"]["tree"])
                    self.assertEqual(proof["base"], self.spec["identity"]["head"])
                    self.assertFalse({"tip", "ancestor", "bundle_sha256"} & proof.keys())
                    for k, value in self.spec["jobs"]["nop"].items():
                        self.assertEqual(proof[k], value)
                    self.assertFalse(self.boot.call_args.args[2].exists())
        self.assertEqual(self.boot.call_count, 6)

    def test_invalid_delivery_or_changed_nop_never_falls_back(self):
        self.ready("D2")
        for args in [(None, self.bundle), (self.delivery, None), (dict(self.delivery, base="0"*40), self.bundle),
                     (self.delivery, self.bundle+b"!")]:
            with self.assertRaises(ValueError):
                r.evaluate(self.project, self.spec, *args)
        self.material.return_value["tests/test.sh"] = b"unexpected"
        with self.assertRaisesRegex(ValueError, "different baseline grader"):
            self.evaluate(False)
        self.boot.assert_not_called()

    def test_wrong_task_directory_cannot_boot_either_grader(self):
        self.cache.mkdir()
        (self.cache / (r.NAME+"-config.json")).write_bytes(b'{"config":{"Env":[]}}')
        with patch.object(r.grade.catalog, "selected", return_value={r.NAME: {"task.toml": b"changed"}}):
            for delivered in (True, False):
                with self.assertRaisesRegex(ValueError, "task directory mismatch"):
                    self.evaluate(delivered)
        self.boot.assert_not_called()

    def test_invalid_nop_boot_and_changed_guest_counts(self):
        self.ready("D3")
        for old, new in [(b"MONGO_LOG=ready", b""), (b"NOFILE=65536", b"NOFILE=1"),
                         (b"MONGO_LOG=written", b""), (b"MONGO_LISTENING=yes", b"MONGO_LISTENING=no"),
                         (b"MONGO_LISTENING=yes", b"MONGO_LISTENING=yes\nMONGO_LISTENING=yes"),
                         (b"COLLECTED", b"COLLECTED\nCOLLECTED"), (b"UNPACKED", b""),
                         (b"ACCEL_REQUEST=kvm", b"ACCEL_REQUEST=tcg"), (b"GUEST_EXIT=0", b"GUEST_EXIT=1")]:
            self.transform = lambda raw: raw.replace(old, new)
            for delivered in (True, False):
                with self.subTest(old=old, delivered=delivered), self.assertRaises(ValueError):
                    self.evaluate(delivered)
        for old in (b"3"*64, r.v.sha(b"").encode(), self.spec["identity"]["tree"].encode()):
            self.transform = lambda raw: raw.replace(old, b"1"*len(old))
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.evaluate(False)
        self.transform = lambda raw: raw
        for delivery in (True, False):
            for bad in (dict(f2p_total=91), dict(p2p_total=1404), dict(reward=True)):
                with self.subTest(bad=bad), patch.dict(self.rewards, bad), self.assertRaises(ValueError):
                    self.evaluate(delivery)

    def test_failed_guest_removes_job_and_rechecks_disk(self):
        self.ready("D2")
        self.boot.side_effect = RuntimeError("failed")
        with patch.object(r.workspace, "check_disk", wraps=r.workspace.check_disk) as check:
            with self.assertRaisesRegex(RuntimeError, "failed"):
                self.evaluate(False)
            self.assertEqual(check.call_count, 2)
        self.boot.assert_called_once()
        self.assertFalse(self.boot.call_args.args[2].exists())

    def metadata(self):
        self.cache.mkdir()
        for kind in ("manifest", "config"):
            (self.cache/f"{r.NAME}-{kind}.json").write_text(kind)

    def test_missing_descriptor_must_not_trigger_a_second_fetch(self):
        self.metadata()
        (self.cache/f"{r.NAME}-manifest.json").unlink()
        with self.assertRaisesRegex(ValueError, "workspace metadata"):
            r.prepare(self.project, self.spec)
        self.read.assert_not_called()
        self.download.assert_not_called()
        self.boot.assert_not_called()

    def test_prepare_only_pinned_archive_and_d1_metadata(self):
        self.metadata()
        self.spec["jobs"]["nop"]["job_sha256"] = r.v.sha(b"fixture")
        r.workspace.PUBLIC.write_text(r.v.canonical(self.plan))
        with patch.object(r.grade, "job", return_value=b"fixture") as build:
            r.prepare(self.project, self.spec)
        build.assert_called_once_with(self.cache, self.cache/"archive.tar.gz", r.NAME, "nop")
        self.download.assert_called_once_with(r.fetch.ARCHIVE, self.cache / "archive.tar.gz",
                                              r.v.parse(r.images.SOURCE.read_bytes())["archive_sha256"])
        self.read.assert_not_called()
        self.catalog.assert_called_once_with(self.cache, {r.NAME: self.task})
        self.boot.assert_not_called()

    def test_preparation_rejects_grader_drift_before_client(self):
        self.metadata()
        with patch.object(r.grade, "job", return_value=b"different"), self.assertRaisesRegex(
                ValueError, "different baseline grader"):
            r.prepare(self.project, self.spec)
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
