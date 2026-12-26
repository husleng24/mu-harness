"""Command construction only. No virtualization, network or project actions."""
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

    def test_wrong_platform(self):
        for system, machine in [("Darwin", "arm64"), ("Linux", "aarch64"), ("Darwin", "x86_64")]:
            with self.subTest(system=system, machine=machine), \
                    patch.object(boot.platform, "system", return_value=system), \
                    patch.object(boot.platform, "machine", return_value=machine), \
                    self.assertRaisesRegex(ValueError, "Linux x86_64"):
                boot.command(8192, 2, None, kvm=True)


if __name__ == "__main__":
    unittest.main()
