"""Assemble synthetic guest inputs. No boot, network or project command."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import joint_image as joint


def package(*names):
    target = io.BytesIO()
    with tarfile.open(fileobj=target, mode="w:gz") as archive:
        for name in names:
            item = tarfile.TarInfo(name)
            item.size = 1
            item.mode = 0o755
            archive.addfile(item, io.BytesIO(b"x"))
        if names and names[0] == "sbin/mke2fs":
            item = tarfile.TarInfo("usr/lib/libext2fs.so.2")
            item.type, item.linkname = tarfile.SYMTYPE, "libext2fs.so.2.4"
            archive.addfile(item)
    return target.getvalue()


class Image:
    def __init__(self):
        self.seen = {"usr/lib/ld-musl-x86_64.so.1", "usr/bin/busybox", "etc/mke2fs.conf"}
        self.files = {}

    def add(self, name, mode, data):
        if name in self.seen:
            raise AssertionError(name)
        self.seen.add(name)
        self.files[name] = data


class Joint(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder, self.project, self.inputs = [root / name for name in ("boot", "project", "system")]
        for path in (self.folder, self.project, self.inputs, self.project / "inputs", self.project / "extra"):
            path.mkdir()
        self.disk = self.project / "input.disk"
        self.disk.write_bytes(bytes(1024))
        self.disk.chmod(0o400)
        self.image = Image()
        self.enterContext(patch("platform.system", return_value="Linux"))
        self.enterContext(patch("platform.machine", return_value="x86_64"))
        self.args = joint.boot.command(8192, 2, None, kvm=True)
        self.kernel = b"kernel"
        self.checked = self.enterContext(patch.object(joint.boot, "checked", side_effect=self.read))
        self.enterContext(patch.object(joint.boot, "kernel_module", side_effect=lambda data, name: name))
        self.workspace = self.enterContext(patch.object(joint.boot, "add_workspace"))
        self.work = package("sbin/mke2fs", "usr/sbin/tune2fs", "etc/mke2fs.conf", "usr/lib/libext2fs.so.2.4")

    def read(self, path, pin):
        self.assertRegex(pin, "^[0-9a-f]{64}$")
        if path.name in ("kernel", "vmlinuz-virt"):
            return self.kernel
        if path.name.startswith("alpine-minirootfs"):
            return package("bin/busybox", "lib/ld-musl-x86_64.so.1")
        if path.name.startswith("e2fsprogs-1"):
            return self.work
        if path.name == "modloop-virt":
            return b"readonly"
        return package()

    def attach(self):
        joint.attach(self.image, self.folder, self.args, self.project, self.inputs)

    def test_combines_locked_inputs_without_overwriting_debian(self):
        self.attach()
        files = self.image.files
        self.assertEqual(files["joint-work"], (joint.boot.HERE / "work.sh").read_bytes())
        self.assertNotIn("work-job", files)
        for program in ("mke2fs", "tune2fs", "busybox"):
            self.assertIn("work-tools/"+program, files)
        self.assertEqual(files["work-libs/libext2fs.so.2"], b"libext2fs.so.2.4")
        self.assertIn(b"--library-path /work-libs", files["joint-setup"])
        self.assertIn(b"/sys/block/vda/size", files["joint-setup"])
        self.assertIn(b"JOINT_DISKS=verified", files["joint-setup"])
        self.assertEqual((self.folder / "modloop-virt").read_bytes(), b"readonly")
        checks = {p.args[0] for p in self.checked.call_args_list}
        for kernel in (self.project / "inputs/vmlinuz-virt", self.inputs / "vmlinuz-virt", self.folder / "kernel"):
            self.assertIn(kernel, checks)
        self.workspace.assert_called_once_with(self.args, self.folder)
        payload = json.loads(self.args[self.args.index("-blockdev")+1])
        self.assertTrue(payload["read-only"] and payload["file"]["read-only"])
        self.assertEqual(Path(payload["file"]["filename"]), self.disk.resolve())

    def test_rejects_wrong_machine_or_writable_input_before_packaging(self):
        original = self.args
        for wrong in (joint.boot.command(8192, 2, None), original+["-drive", "other"]):
            self.args = wrong
            with self.assertRaises(ValueError):
                self.attach()
        self.args = original
        self.disk.chmod(0o600)
        with self.assertRaises(ValueError):
            self.attach()
        self.checked.assert_not_called()
        self.workspace.assert_not_called()

    def test_missing_or_conflicting_parts_do_not_attach_any_drives(self):
        self.image.seen.add("joint-setup")
        with self.assertRaises(ValueError):
            self.attach()
        self.image.seen.remove("joint-setup")
        self.work = package("sbin/mke2fs")
        with self.assertRaises(ValueError):
            self.attach()
        self.workspace.assert_not_called()
        self.assertNotIn("-blockdev", self.args)

    def test_kernel_drift_stops_assembly(self):
        def reject(path, pin):
            if path == self.inputs / "vmlinuz-virt":
                raise ValueError("different kernel")
            return self.read(path, pin)

        self.checked.side_effect = reject
        with self.assertRaisesRegex(ValueError, "different kernel"):
            self.attach()
        self.workspace.assert_not_called()


if __name__ == "__main__":
    unittest.main()
