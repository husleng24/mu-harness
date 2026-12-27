"""No boot or account access. Validate the exact offline client launch selection."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import preflight
import launch


class Machine(unittest.TestCase):
    def test_default_arm64_kernel_and_command(self):
        with patch.object(launch, 'checked', return_value=b'kernel') as read:
            kernel, args = preflight.machine(Path('input'), 'aarch64')
        self.assertEqual(kernel, b'kernel')
        self.assertEqual(args, launch.command())
        read.assert_called_once_with(Path('input/kernel'), launch.KERNEL)

    def test_amd64_is_a_disconnected_guest_with_fixed_resources(self):
        with patch.object(launch, 'checked', return_value=b'kernel') as read:
            kernel, args = preflight.machine(Path('input'), 'x86_64-tcg')
        self.assertEqual(read.call_args.args[0], Path('input/vmlinuz-virt'))
        self.assertEqual(kernel, b'kernel')
        self.assertEqual(args[0], 'qemu-system-x86_64')
        for option, expected in [('-accel', 'tcg,thread=multi'), ('-m', '8192'), ('-smp', '2'), ('-nic', 'none')]:
            self.assertEqual(args.count(option), 1)
            self.assertEqual(args[args.index(option)+1], expected)
        self.assertTrue({'-drive', '-blockdev', '-fsdev', '-virtfs', '-netdev'}.isdisjoint(args))

    def test_no_implicit_fallback(self):
        with patch('platform.system', return_value='Darwin'), self.assertRaisesRegex(ValueError, 'KVM'):
            preflight.machine(Path('.'), 'x86_64-kvm')
        with self.assertRaises(ValueError):
            preflight.machine(Path('.'), 'x86_64')
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'vmlinuz-virt').write_bytes(b'corrupted')
            with self.assertRaisesRegex(ValueError, 'Unexpected input'):
                preflight.machine(Path(d), 'x86_64-tcg')


if __name__ == '__main__':
    unittest.main()
