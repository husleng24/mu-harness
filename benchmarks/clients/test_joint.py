"""Offline contract checks for the paired client and project fixture."""
from pathlib import Path
import socket
import stat
from io import BytesIO
from types import SimpleNamespace
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import joint


class Joint(unittest.TestCase):
    def test_receipts_require_every_tool_run_and_disk_teardown(self):
        expected = ["JOINT_DISKS=verified", "DISK=/dev/vda RO=1 SECTORS=4",
                    "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880", "PROJECT_DISK=readonly"]
        for c, uid in joint.guest.CLIENTS.items():
            for limit in (2, 1):
                expected.extend(["PROJECT_SIGNAL", "PROJECT_RELEASE", f"PROJECT_OK {c} {limit} {uid} 1010"])
        expected += ["JOINT_DETACHED=1", "WORK_JOB_EXIT=0", "WORKSPACE_UNMOUNTED=1"]
        self.assertEqual(joint.verify(expected, 4), 8)
        for records in (expected[:-1], expected[1:], expected+expected, list(reversed(expected)),
                        expected[:5]+expected[6:], expected+["PROJECT_FAILED"],
                        [s.replace("1010", "1000") for s in expected]):
            with self.assertRaises(ValueError):
                joint.verify(records, 4)
        with self.assertRaises(ValueError):
            joint.verify(expected, 9)

    def test_disk_drift_after_client_run_withholds_artifact(self):
        import runner_joint as runner
        w = runner.workspace
        v = runner.v
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            meta = base/"benchmarks/goal"
            meta.mkdir(parents=True)
            folder = base/"root"
            folder.mkdir()
            disk = b"x"*512
            identity = dict(head="a"*40, tree="b"*40, disk_sha256=v.sha(disk), clean=True)
            spec = dict(id=w.NAME, identity=identity, disk=dict(bytes=512, disk_sha256=identity["disk_sha256"]))
            (meta/"public.json").write_text(v.canonical(dict(D1=spec)))
            out = base/"out"
            self.enterContext(patch.object(runner, "HERE", meta.parent/"clients"))
            self.enterContext(patch.object(runner.platform, "system", return_value="Linux"))
            self.enterContext(patch.object(runner.platform, "machine", return_value="x86_64"))
            self.enterContext(patch.object(runner.os, "getuid", return_value=1000))
            self.enterContext(patch.object(runner.os, "access", return_value=True))
            self.enterContext(patch.object(runner.runner_inputs, "prepare"))

            def stage(project, spec):
                path = project/"input.disk"
                path.write_bytes(disk)
                path.chmod(0o400)

            def changed(root, report, *, project, disk):
                report.write_text("{}")
                path = project/"input.disk"
                path.chmod(0o600)
                path.write_bytes(b"y"*512)
                path.chmod(0o400)

            with patch.object(w, "prepare", side_effect=stage), \
                    patch.object(runner.runner_client, "run", side_effect=changed), \
                    self.assertRaisesRegex(ValueError, "changed input"):
                runner.run(folder, out)
            self.assertFalse(out.exists())
            self.assertEqual(list(folder.iterdir()), [])

    def test_supervisor_requires_exact_command_owned_by_guest_root(self):
        info = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o444)

        def read(*args, **kwargs):
            file = BytesIO(raw)
            file.fileno = lambda: 8
            return file

        with patch("builtins.open", read), patch.object(joint.os, "fstat", return_value=info):
            raw = joint.guest.COMMAND.encode()
            joint.verify_command()
            for info.st_uid in (1004, 65534):
                with self.assertRaises(ValueError):
                    joint.verify_command()
            info.st_uid = 0
            for info.st_mode in (stat.S_IFIFO | 0o444, stat.S_IFREG | 0o644):
                with self.assertRaises(ValueError):
                    joint.verify_command()
            info.st_mode = stat.S_IFREG | 0o444
            raw += b" "
            with self.assertRaises(ValueError):
                joint.verify_command()

    def test_peer_cannot_send_a_command_or_change_uid(self):
        with patch.object(joint, "peer", return_value=(100, 1000, 1000)), \
                patch.object(joint, "project_check") as proof:
            for value, uid in [(b"X", 1000), (b"P more", 1000), (b"P", 1003)]:
                a, b = socket.socketpair()
                with a, b, self.assertRaises(ValueError):
                    a.sendall(value)
                    a.shutdown(socket.SHUT_WR)
                    joint.respond(b, uid, "0"*32)
            proof.assert_not_called()
            a, b = socket.socketpair()
            with a, b:
                a.sendall(b"P")
                a.shutdown(socket.SHUT_WR)
                joint.respond(b, 1000, "1"*32)
                self.assertEqual(a.recv(34), b"1"*32+b"\n")
            proof.assert_called_once_with(1000, "1"*32)


if __name__ == "__main__":
    unittest.main()
