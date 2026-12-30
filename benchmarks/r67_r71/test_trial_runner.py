"""Build the private image inputs as a file tree, without starting a guest."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from . import trial_runner as runner


class Inputs(unittest.TestCase):
    def test_assembly(self):
        inputs = runner.sources(False)
        self.assertNotIn('benchmarks/r67_r71/grading_guest.py', inputs)
        self.assertNotIn('benchmarks/r67_r71/service.py', inputs)
        self.assertNotIn('benchmarks/r67_r71/ledger.py', inputs)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'src'
            build = Path(tmp)/'build'
            for name, (mode, raw) in inputs.items():
                path = source/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                path.chmod(mode & 0o777)
            subprocess.run(['cmake', '-S', source, '-B', build, '-G', 'Unix Makefiles',
                            '-DCMAKE_BUILD_TYPE=Release', '-DMU_BUILD_DEEPSEEK=ON',
                            '-DMU_BUILD_STORE=ON', '-DMU_BUILD_TESTS=OFF'],
                           stdout=subprocess.DEVNULL, check=True, timeout=60)
            subprocess.run(['cmake', '--build', build, '--target', 'mu', '--parallel', '4'],
                           stdout=subprocess.DEVNULL, check=True, timeout=300)

    def test_grader_has_no_client_or_credentials(self):
        files = runner.sources(True)
        self.assertIn('benchmarks/r67_r71/grading_guest.py', files)
        self.assertIn('app/runtime/check_delivery.py', files)
        self.assertFalse({'app/main.c', 'benchmarks/r67_r71/ledger.py',
                          'benchmarks/r67_r71/trial_guest.py'} & files.keys())


class Grading(unittest.TestCase):
    def test_check_actual_grader_image_before_start(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        report = dict(changes=[], delivery={})
        image = nullcontext(([], None, None, 'd'*64))
        with patch.object(runner, 'image', return_value=image), patch.object(runner.calibration, '_boot') as boot:
            with self.assertRaises(ValueError):
                runner.grade(None, b'control', report, expected_manifest='e'*64)
            boot.assert_not_called()
