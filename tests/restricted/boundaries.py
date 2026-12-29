"""Host-side protocol and export checks. Never run a project program on the host."""
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from exercise import invoke
sys.path.insert(0, str(HERE.parents[1] / "app/runtime"))
import client

BINARY = Path(sys.argv.pop(1)).resolve()


class Boundary(unittest.TestCase):
    def setUp(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.root = Path(parent.name).resolve()
        self.source = self.root / "source"
        self.install = self.root / "control"
        self.install.mkdir()
        self.source.mkdir()
        (self.source/"main").write_text("initial")
        self.target = self.root/"out.patch"
        self.spec = dict(build=False, files=[["main", True]], changes=[], verify=["/bin/true"], expected="")

    def test_terminal_receipts(self):
        nonce = "f" * 32
        start = b"MU1\nREADY\n"
        request = f'{nonce} 1 model {{"model":"fixture"}}\n'.encode()
        task = dict(model="fixture", requests=1)
        flags = dict(ok=True, empty=True, unmounted=True, removed=True, errors=[], started=1)
        stopped = dict(ok=False, outcome="none", posts=1, started=0, code=-1, diagnostic="")
        for reason, prefix, result, facts in (
            ("prepare_failed", b"MU1\n", None, dict(flags, reason="prepare_failed", started=0, exit=125)),
            ("deadline", start + request, None, dict(flags, reason="deadline", exit=-9)),
            ("request_budget", start + request, dict(stopped, stop="request_budget"),
             dict(flags, reason="exited", exit=1)),
            ("model_refused", start + request, dict(stopped, stop="model_refused"),
             dict(flags, reason="exited", exit=1)),
            ("cleanup failed", start + request, dict(stopped, stop="request_budget"),
             dict(flags, reason="exited", exit=1, ok=False, removed=False, errors=["workspace"])),
        ):
            with self.subTest(reason=reason), patch.object(client.secrets, "token_hex", return_value=nonce), \
                    patch.object(client, "upload"), patch.object(client, "model", return_value=b"{}"), \
                    patch.object(client, "notify") as audit:
                if result:
                    prefix += f"{nonce} 2 finish ".encode() + client.encoded(result) + b"\n"
                wire = io.BytesIO(prefix + b"CLEAN " + client.encoded(facts) + b"\n")
                with self.assertRaisesRegex(client.Stopped, reason):
                    client.execute(wire, io.BytesIO(), task, self.spec, [], self.target, None)
                audit.assert_called_with("cleanup", **facts)
                if result:
                    audit.assert_any_call("result", **result)
                self.assertFalse(self.target.exists())

    def test_unavailable_inputs(self):
        client.snapshot(self.source, self.spec, self.target)
        self.spec["files"].append(["missing.h", False])
        with self.assertRaises(client.Stopped):
            client.snapshot(self.source, self.spec, self.target)
        self.spec["files"].pop()
        (self.source/"main").unlink()
        (self.source/"main").symlink_to("missing.h")
        with self.assertRaises(OSError):
            client.snapshot(self.source, self.spec, self.target)

    def test_wide_directory_does_not_materialize_unselected_entries(self):
        for i in range(512):
            (self.source / f"other-{i}").touch()
        (self.source / "Case").mkdir()
        with patch.object(client.os, "listdir", side_effect=AssertionError("unbounded directory list")):
            self.spec["changes"] = [[None, "Case/added"]]
            client.snapshot(self.source, self.spec, self.target)
            self.spec["changes"] = [[None, "case/added"]]
            with self.assertRaisesRegex(client.Stopped, "ambiguous"):
                client.snapshot(self.source, self.spec, self.target)
            self.spec["files"] = [["MAIN", True]]
            with self.assertRaisesRegex(client.Stopped, "spelling"):
                client.snapshot(self.source, self.spec, self.target)

    def test_start_approval_shows_effective_output_limit(self):
        shutil.copyfile(HERE.parents[1] / "app/runtime/client.py", self.install / "client.py")
        manifest = self.root / "spec"
        manifest.write_text(json.dumps(dict(destination="", verify=[], expected="", files=[["main", False]],
                                            changes=[])))
        for ui in ("run", "tui"):
            for args, limit in (([], 4096), (["--max-tokens", "513"], 513)):
                with self.subTest(ui=ui, limit=limit):
                    cmd = [str(BINARY), ui, "--runtime", "restricted", "--deployment", str(self.install),
                           "--manifest", str(manifest), "--provider", "stdio", "--model", "control",
                           "--requests", "2", "--workspace", str(self.source), "--allow-read", *args, "--", "inspect"]
                    rc, trace = invoke(cmd, lambda note, pid: "no", timeout=20)
                    self.assertEqual(rc, 1)
                    self.assertIn('"tokens":'+str(limit)+',', trace)
                    self.assertIn("start denied", trace)
                    self.assertNotIn("dispatch {", trace)

    def test_spelling(self):
        (self.source / "Dir").mkdir()
        self.spec["changes"] = [[None, "dir/added"]]
        with self.assertRaisesRegex(client.Stopped, "ambiguous"):
            client.snapshot(self.source, self.spec, self.target)
        self.assertFalse(client.outside(self.source / "Dir", self.source))
        alias = self.root / "SOURCE"
        if alias.exists():
            self.assertFalse(client.outside(alias / "Dir", self.source))

    def test_maxima(self):
        self.spec.update(build=True, files=[])
        for i in range(17):
            name = f"data{i}"
            (self.source/name).write_bytes(b"\0" * 1048576)
            self.spec["files"].append([name, False])
        with self.assertRaisesRegex(client.Stopped, "manifest capacity"):
            client.snapshot(self.source, self.spec, self.target)
        self.spec["files"].pop()
        client.snapshot(self.source, self.spec, self.target)
        with (self.source / "data0").open("ab") as stream:
            stream.write(b".")
        with self.assertRaisesRegex(client.Stopped, "file type or size"):
            client.snapshot(self.source, self.spec, self.target)

    def test_creation_failure_and_unknown_receipt(self):
        with patch.object(client, "notify") as audit:
            original = client.identity(self.root)
            self.target.write_text("existing")
            with self.assertRaises(FileExistsError):
                client.publish(self.target, original, b"private")
            self.assertEqual(self.target.read_text(), "existing")
            self.target.unlink()
            with patch.object(client.os, "fsync", side_effect=[None, OSError("no directory sync")]):
                with self.assertRaises(OSError):
                    client.publish(self.target, original, b"complete")
            self.assertEqual(audit.call_args[0][0], "publication_uncertain")
            self.assertTrue(audit.call_args[1]["linked"])
            self.assertEqual(self.target.read_bytes(), b"complete")
            self.assertFalse(any(x.name.startswith(".mu-") for x in self.root.iterdir()))

    @unittest.skipUnless(sys.platform == "darwin", "Darwin launcher")
    def test_transport_stops(self):
        image = self.install / "image"
        image.mkdir()
        shutil.copyfile(HERE.parents[1] / "app/runtime/client.py", self.install / "client.py")
        manifest = self.root / "spec"
        manifest.write_text(json.dumps({k: v for k,v in self.spec.items() if k != "build"} |
                                       dict(destination=str(self.target))))
        emulator = self.install / "qemu-system-aarch64"
        command = [str(BINARY), "run", "--runtime", "restricted", "--deployment", str(self.install),
                   "--manifest", str(manifest), "--provider", "stdio", "--model", "control",
                   "--requests", "2", "--workspace", str(self.source), "--allow-read",
                   "--allow-write", "--allow-exec", "--command-timeout-ms", "30000", "--", "inspect"]
        for case in ("missing_guest", "start_failure", "disconnect", "stale_reply"):
            with self.subTest(case=case):
                if case != "missing_guest":
                    (image/"kernel").touch()
                    (image/"initrd.cpio").touch()
                if case in ("disconnect", "stale_reply"):
                    emulator.write_text(
                        "#!/usr/bin/python3 -IB\nimport sys\nprint('MU1', flush=True)\n"
                        "assert input() == 'small'\nprint('READY', flush=True)\n"
                        "line = input()\n" +
                        ("print(line.split()[0], '2 model {}', flush=True)\n" if case == "stale_reply" else ""))
                    emulator.chmod(0o700)
                rc, trace = invoke(command, lambda note, pid: "yes", timeout=20)
                self.assertEqual(rc, 1)
                self.assertNotIn("dispatch {", trace)
                self.assertNotIn("published {", trace)
                self.assertIn({"missing_guest": "missing guest image", "start_failure": "FileNotFoundError",
                               "disconnect": "guest channel closed", "stale_reply": "stale guest response"}[case], trace)
                self.assertFalse(self.target.exists())
                self.assertEqual((self.source/"main").read_text(), "initial")
                self.assertEqual(sorted(p.name for p in self.install.iterdir() if p.name.startswith("tmp")), [])


if __name__ == "__main__":
    unittest.main()
