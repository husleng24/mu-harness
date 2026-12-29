"""Offline controls for packaging and boot evidence. No guest or privileges needed."""

import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import launch


BASE = "0735d53e7afc9754ead90e02f3c68e640028962c"


class GuestTests(unittest.TestCase):
    def test_inputs_and_variants(self):
        clean, old, repaired = (launch.snapshot(BASE, case) for case in ("clean", "defect", "fixed"))
        self.assertEqual((len(clean), sum(len(data) for _, data in clean.values())), (614, 8605435))
        self.assertEqual(sum(b"\0" in data for _, data in clean.values()), 29)
        self.assertEqual(clean.keys(), old.keys())
        self.assertEqual(clean.keys(), repaired.keys())
        for variant in old, repaired:
            self.assertEqual([name for name in clean if clean[name] != variant[name]], ["tests/check.h"])
        self.assertEqual(old["tests/check.h"][1], launch.USER_LINE + clean["tests/coding/fixtures/check-a5a4389.h"][1])
        self.assertEqual(repaired["tests/check.h"][1], launch.USER_LINE + clean["tests/check.h"][1])

    def test_revision(self):
        for bad in ("HEAD", BASE[:8], launch.git("rev-parse", BASE + "^{tree}").decode().strip()):
            with self.assertRaises(ValueError):
                launch.snapshot(bad, "clean")

    def test_missing_or_wrong_input(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "package"
            with self.assertRaises(FileNotFoundError):
                launch.checked(path, launch.KERNEL)
            path.write_bytes(b"payload")
            with self.assertRaises(ValueError):
                launch.checked(path, launch.KERNEL)
            with self.assertRaises(ValueError):
                launch.checked(path, launch.digest(b"payload"), 6)

    def test_guest_path(self):
        for path in ("", "/src", "src/../file", "src/./file", "src//file"):
            with self.assertRaises(ValueError):
                launch.Initramfs(io.BytesIO()).add(path, 0o100644)

    def test_package_locks_are_selected_by_guest_architecture(self):
        for arch, lock in [('aarch64', 'debian-arm64.lock'), ('x86_64', 'amd64/debian.lock')]:
            first = (launch.HERE / lock).read_text().split()[0] + '.deb'
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as tmp:
                image = launch.Initramfs(io.BytesIO())
                with self.assertRaises(FileNotFoundError) as stopped:
                    image.system(Path(tmp), None, arch=arch)
                self.assertEqual(Path(stopped.exception.filename).name, first)
        with self.assertRaises(ValueError):
            launch.Initramfs(io.BytesIO()).system(Path('.'), None, arch='other')

    def test_isolated_boot(self):
        with mock.patch("launch.subprocess.run") as boot, mock.patch("builtins.print"):
            boot.return_value = subprocess.CompletedProcess([], 0, b"GUEST_EXIT=0\r\n")
            launch.run(Path("."), 30)
        command = boot.call_args.args[0]
        self.assertIn("-nodefaults", command)
        self.assertEqual(command[command.index("-nic") + 1], "none")
        self.assertTrue({"-drive", "-fsdev", "-virtfs", "-netdev"}.isdisjoint(command))
        self.assertEqual(set(boot.call_args.kwargs["env"]), {"PATH", "LC_ALL"})

    def test_timeout(self):
        with mock.patch("launch.subprocess.run", side_effect=subprocess.TimeoutExpired([], 1)), \
                mock.patch("builtins.print"), self.assertRaises(SystemExit):
            launch.run(Path("."), 1)

    def test_boot_failure(self):
        ok = b"GUEST_EXIT=0\r\n"
        for status, body in ((1, ok), (0, ok + ok), (0, b""), (0, b"GUEST_EXIT=1\r\n")):
            with mock.patch("launch.subprocess.run", return_value=subprocess.CompletedProcess([], status, body)), \
                    mock.patch("builtins.print"), self.assertRaises(SystemExit):
                launch.run(Path("."), 1)


if __name__ == "__main__":
    unittest.main()
