"""Command construction only. No virtualization, network or project actions."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amd64 import boot


class Backend(unittest.TestCase):
    def test_existing_tcg(self):
        args = boot.command(8192, 2, None)
        self.assertEqual(args[args.index("-accel")+1], "tcg,thread=multi")
        self.assertEqual(args[args.index("-cpu")+1], "max")
        self.assertEqual(args[args.index("-nic")+1], "none")

    def test_kvm_only(self):
        with patch.object(boot.platform, "system", return_value="Linux"), \
                patch.object(boot.platform, "machine", return_value="x86_64"):
            args = boot.command(8192, 2, None, kvm=True)
        self.assertEqual(args.count("-accel"), 1)
        self.assertEqual(args[args.index("-accel")+1], "kvm")
        self.assertEqual(args[args.index("-cpu")+1], "host")
        self.assertEqual(args[args.index("-nic")+1], "none")
        self.assertNotIn("tcg", " ".join(args))

    def test_scratch_has_exactly_one_writable_device(self):
        with tempfile.TemporaryDirectory() as d, patch.object(boot.shutil, "disk_usage") as usage:
            usage.return_value.free = 21*1024**3
            temp = Path(d)
            payload = temp / "image,input"
            payload.write_bytes(bytes(512))
            (temp / "modloop-virt").write_bytes(bytes(512))
            args = boot.command(8192, 2, payload)
            original = args.copy()
            boot.add_workspace(args, temp)
            self.assertEqual(args[:len(original)], original)
            devices = [json.loads(args[i+1]) for i, flag in enumerate(args) if flag == "-blockdev"]
            self.assertEqual([dev["node-name"] for dev in devices], ["payload", "scratch", "modules"])
            self.assertEqual([dev["read-only"] for dev in devices], [True, False, True])
            for dev in devices:
                self.assertEqual(dev["file"]["read-only"], dev["read-only"])
            self.assertEqual(payload.read_bytes(), bytes(512))
            self.assertEqual(Path(devices[1]["file"]["filename"]).stat().st_size, 21*1024**3)
            with self.assertRaises(FileExistsError):
                boot.add_workspace(original, temp)

    def test_insufficient_host_space(self):
        with tempfile.TemporaryDirectory() as d, patch.object(boot.shutil, "disk_usage") as usage:
            usage.return_value.free = 21*1024**3-1
            with self.assertRaisesRegex(ValueError, "space"):
                boot.add_workspace([], Path(d))
            self.assertFalse(list(Path(d).iterdir()))

    def test_mismatched_initrd_never_starts_qemu(self):
        self.enterContext(patch("builtins.print"))
        with tempfile.TemporaryDirectory() as tmp, patch.object(boot, "pack", return_value="a"*64), \
                patch.object(boot.subprocess, "run") as run:
            folder = Path(tmp)
            args = SimpleNamespace(disk=None, job=None, inputs=folder, kvm=False, cpus=2, memory=8192,
                                   work_inputs=None, expect_initrd="b"*64, timeout=1800)
            with self.assertRaisesRegex(ValueError, "Unexpected boot image"):
                boot.boot(args, folder)
            run.assert_not_called()

    def test_kvm_smoke_matches_input_permissions_and_requires_a_real_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(boot, "pack", return_value="a"*64), \
                patch.object(boot.subprocess, "run") as run, patch("builtins.print"), \
                patch.object(boot.platform, "system", return_value="Linux"), \
                patch.object(boot.platform, "machine", return_value="x86_64"):
            folder = Path(tmp)
            args = SimpleNamespace(disk=None, job=None, inputs=folder, kvm=True, cpus=2, memory=8192,
                                   work_inputs=None, expect_initrd=None, timeout=120)
            for code, content, reason in [(1, b"0", "QEMU exit 1"), (0, b"", "Empty guest receipt"),
                                          (0, b"00", "Invalid guest receipt")]:
                work = folder / str(run.call_count)
                work.mkdir()
                (work / "receipt").write_bytes(content)
                run.return_value = SimpleNamespace(returncode=code)
                with self.assertRaisesRegex(SystemExit, reason):
                    boot.boot(args, work)
                self.assertEqual((work / "fixture.tar.gz").stat().st_mode & 0o777, 0o400)
            self.assertEqual(run.call_count, 3)

    def test_wrong_platform(self):
        for system, machine in [("Darwin", "arm64"), ("Linux", "aarch64"), ("Darwin", "x86_64")]:
            with self.subTest(system=system, machine=machine), \
                    patch.object(boot.platform, "system", return_value=system), \
                    patch.object(boot.platform, "machine", return_value=machine), \
                    self.assertRaisesRegex(ValueError, "Linux x86_64"):
                boot.command(8192, 2, None, kvm=True)


if __name__ == "__main__":
    unittest.main()
