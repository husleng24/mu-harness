"""Offline public D evidence checks using fake archives and console transcripts only."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_workspace as w


def projection(test):
    """A synthetic runner_export projection with distinct Git and disk identities."""
    root = Path(test.enterContext(tempfile.TemporaryDirectory()))
    test.enterContext(patch.object(w, "PUBLIC", root / "public.json"))
    tasks = w.v.parse(w.images.SOURCE.read_bytes())["diagnostic"]
    specs = {}
    for i, (slot, name) in enumerate(zip(w.SLOTS, w.v.D, strict=True)):
        task = tasks[name]
        digest = w.v.sha(bytes([ord("x")+i])*512)
        specs[slot] = dict(id=name, identity=dict(head="aef"[i]*40, tree="b89"[i]*40,
                                                 clean=True, disk_sha256=digest),
                           disk=dict(disk_sha256=digest, bytes=512, config_sha256=task["expected_image_sha256"]),
                           verifier_sha256=task["verifier_sha256"],
                           patches=dict(nop=w.v.sha(b""), oracle="1"*64),
                           jobs=dict(nop=dict(job_sha256="2"*64, initrd_sha256="3"*64),
                                     oracle=dict(job_sha256="4"*64, initrd_sha256="5"*64)))
    w.PUBLIC.write_text(w.v.canonical(specs))
    return specs


class Workspace(unittest.TestCase):
    def setUp(self):
        private = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(private)
        self.disk = b"x"*512
        self.plan = projection(self)
        self.spec = self.plan["D1"]

    def log(self):
        return (f"JOB {w.v.sha(w.job(self.spec))} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\n"
                f"INITRD {'d'*64}\nARCH=x86_64 KERNEL=6.12.0-virt NET=lo\r\n"
                "DISK=/dev/vda RO=1 SECTORS=1\r\nWORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880\r\n"
                "PREPARE\r\nUNPACKED\r\nPROJECT uid=1000 gid=1000 writable=1 clean=1 residual=1\r\n"
                "DRAIN populated=0 frozen=0\r\nFROZEN ro=1 clean=1 write_refused=1\r\n"
                "USAGE memory_peak=1801234 pids_peak=4 cpu_usec=321\r\nGROUP_REMOVED=1\r\n"
                "WORK_JOB_EXIT=0\r\nWORKSPACE_UNMOUNTED=1\r\n\nGUEST_EXIT=0\n").encode()

    def test_prepare_fetches_only_selected_layers_and_work_pins(self):
        for slot in w.SLOTS:
            with self.subTest(slot=slot), tempfile.TemporaryDirectory() as folder:
                spec = w.diagnostic(slot)
                self.assertEqual(spec, self.plan[slot])
                self.spec = spec
                self.check_prepare(Path(folder), spec)
                row = w.receipt(self.log(), spec)
                self.assertEqual((row["task"], row["head"]), (slot, spec["identity"]["head"]))

    def check_prepare(self, folder, spec):
        def stub(target, name, **options):
            return self.enterContext(patch.object(target, name, **options))

        name = spec["id"]
        source = w.v.parse(w.images.SOURCE.read_bytes())["diagnostic"][name]
        stub(w.time, "sleep")
        stub(w.fetch, "_alpine")
        stub(w.fetch, "_crane")
        download = stub(w.fetch, "_download")
        read = stub(w.fetch, "_read", side_effect=lambda args, path: path.write_text(args[1]))
        stub(w.images, "catalog", return_value=({name: dict(architecture="amd64", manifest_sha256="a"*64)},
                                                {"sample": (100, "digest")}))
        obtain = stub(w.images, "obtain")
        export = stub(w.runner_grade.rootfs, "export", return_value=spec["disk"])
        w.prepare(folder, spec)
        self.assertEqual(download.call_count, 8)
        self.assertEqual([c.args[0][1:] for c in read.call_args_list],
                         [[kind, source["image"]] for kind in ("manifest", "config")])
        obtain.assert_called_once()
        self.assertTrue(obtain.call_args.kwargs["paced"])
        self.assertEqual(export.call_args.args[1], name)
        self.assertFalse(export.call_args.args[0].exists())
        self.assertEqual({p.name: p.read_text() for p in (folder/"commit-grader").iterdir()},
                         {f"{name}-{k}.json": k for k in ("manifest", "config")})

    def test_bad_assignment_precedes_all_acquisition(self):
        with patch.object(w.fetch, "_alpine") as fetch:
            with self.assertRaises(ValueError):
                w.diagnostic("invalid")
            for key in ("identity", "disk", "id", "verifier_sha256"):
                bad = dict(self.spec, **{key: self.plan["D2"][key]})
                with self.subTest(key=key), self.assertRaises(ValueError):
                    w.prepare(self.folder, bad)
            w.PUBLIC.write_text(w.v.canonical(dict(self.plan, D1=self.plan["D3"])))
            with self.assertRaises(ValueError):
                w.prepare(self.folder, self.spec)
            fetch.assert_not_called()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_requires_unchanged_boot_identity_and_cleanup(self):
        row = w.receipt(self.log(), self.spec)
        self.assertEqual(row["task"], "D1")
        self.assertEqual(row["model_requests"], 0)
        self.assertEqual(row["memory_peak"], 1801234)
        for part in (b"ACCEL_REQUEST=kvm", b"INITRD", b"NET=lo", b"SECTORS=1", b"AVAILABLE=5242880",
                     b"uid=1000", b"gid=1000", b"residual=1", b"populated=0", b"frozen=0", b"write_refused=1",
                     b"GROUP_REMOVED=1", b"WORK_JOB_EXIT=0", b"WORKSPACE_UNMOUNTED=1", b"GUEST_EXIT=0"):
            with self.subTest(missing=part), self.assertRaises(ValueError):
                w.receipt(self.log().replace(part, b"missing"), self.spec)
        for bad in (self.log()+b"GUEST_EXIT=0\n", self.log().replace(b"PREPARE", b"PREPARE\nPREPARE"),
                    self.log().replace(b"pids_peak=4", b"pids_peak=1000"),
                    self.log().replace(b"memory_peak=1801234", b"memory_peak=0"),
                    self.log().replace(b"JOB ", b"JOB x")):
            with self.assertRaises(ValueError):
                w.receipt(bad, self.spec)

    def test_setup_diagnostics_are_not_identity_or_output(self):
        log = self.log().replace(b"WORKSPACE=", b"filesystem tool diagnostic\nWORKSPACE=")
        row = w.receipt(log, self.spec)
        self.assertNotIn("diagnostic", json.dumps(row))
        self.assertEqual(row["log_sha256"], w.v.sha(log))

    def test_guest_script_uses_only_pinned_git_ids(self):
        for spec in (dict(self.spec, id="unexpected"),
                     dict(self.spec, identity=dict(self.spec["identity"], tree="bad;false")),
                     dict(self.spec, identity=dict(self.spec["identity"], clean=False))):
            with self.assertRaises(ValueError):
                w.job(spec)
        script = w.job(self.spec)
        self.assertIn(b"--userspec=1000:1000 --groups=", script)
        self.assertIn(b"cgroup.kill", script)
        self.assertIn(b"HEAD^{tree}", script)
        self.assertNotIn(b"git commit", script)
        self.assertNotIn(b"git add", script)

    def test_rechecks_readonly_disk_and_deletes_guest_files(self):
        def prepare(folder, spec):
            disk = folder / "input.disk"
            disk.write_bytes(self.disk)
            disk.chmod(0o400)

        def boot(folder, *args, timeout):
            self.assertEqual(timeout, 1800)
            self.assertEqual(args[args.index("--job")+1].read_bytes(), w.job(self.spec))
            self.assertIn("--work-inputs", args)
            self.assertEqual(args[args.index("--disk")+1].read_bytes(), self.disk)
            return self.log()

        with patch.object(w, "prepare", side_effect=prepare), patch.object(w.runner_grade, "execute", side_effect=boot):
            row = w.run(self.folder, self.spec)
            self.assertEqual(row["guest_exit"], 0)
            self.assertEqual(list(self.folder.iterdir()), [])

            with patch.object(w.time, "monotonic_ns", side_effect=[0, 1_800_000_000_000]), self.assertRaises(ValueError):
                w.run(self.folder, self.spec)
            self.assertEqual(list(self.folder.iterdir()), [])

            def drift(folder, *args, timeout):
                (folder / "input.disk").chmod(0o600)
                return self.log()

            with patch.object(w.runner_grade, "execute", side_effect=drift), self.assertRaises(ValueError):
                w.run(self.folder, self.spec)
            self.assertEqual(list(self.folder.iterdir()), [])
            self.disk = b"z"*512
            with patch.object(w.runner_grade, "execute") as start, self.assertRaises(ValueError):
                w.run(self.folder, self.spec)
            start.assert_not_called()

    def test_failure_never_echoes_guest_or_publishes_evidence(self):
        output = self.folder / "report.json"
        with patch.object(w.platform, "system", return_value="Linux"), \
                patch.object(w.platform, "machine", return_value="x86_64"), patch.object(w.os, "geteuid", return_value=1000), \
                patch.object(w.os, "access", return_value=True), patch.object(w, "run", side_effect=ValueError("private text")), \
                patch.object(w, "diagnostic", return_value=self.spec), \
                patch("sys.stdout", new_callable=io.StringIO) as log, self.assertRaises(SystemExit) as error:
            w.main(self.folder, output)
        self.assertNotIn("private text", str(error.exception) + log.getvalue())
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
