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


class CommittedImage(unittest.TestCase):
    def test_reject_mixed_products_before_creating_guest(self):
        from unittest.mock import patch
        files = {'app/main.c': (0o100644, b'B')}
        installed = {'mu': b'production', 'mu-study': b'study'}
        digest = runner.matrix.launch.digest
        version = dict(entry='mu run', commit='a'*40,
                       source_sha256=digest(runner.matrix.canonical(runner.inventory(files))),
                       product_sha256=digest(installed['mu']), binary_sha256=digest(installed['mu-study']))
        with patch.object(runner, 'sources', return_value=files) as sources, \
                patch.object(runner.calibration, '_system') as boot:
            for key in ('source_sha256', 'product_sha256', 'binary_sha256'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    with runner.image(None, b'task', local=object(), installed=installed,
                                      product=dict(version, **{key: 'b'*64})):
                        self.fail()
                sources.assert_called_with(False, None, commit=version['commit'])
            with self.assertRaises(ValueError):
                with runner.image(None, b'task', local=object(), installed=installed):
                    self.fail()
            boot.assert_not_called()

    def test_unavailable_commit_is_never_used_for_grader_or_native(self):
        for grader, client in ((False, 'pi'), (False, 'codex'), (True, None)):
            with self.assertRaises(ValueError):
                runner.sources(grader, client, commit='a'*40)

    def test_changed_native_adapter_blocks_packing_the_task(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch
        from . import native_image, test_native_record
        stream = Mock()
        system = nullcontext(([], Path('guest'), stream, 0, set()))
        for name in ('codex', 'pi'):
            version = test_native_record._version(name)
            pin = {k: version[k] for k in ('entry', 'release', 'source_sha256', 'adapter_sha256')}
            version['executor_sha256'] = runner.cases._digest([
                runner.matrix.launch.digest(b'{}'), pin['adapter_sha256']])
            for key in (*pin, 'manifest'):
                files = {} if key != 'manifest' else {'file': (0o100644, b'drift')}
                changed = pin if files else dict(pin, **{key: 'b'*64})
                with self.subTest(client=name, key=key), patch.object(runner, 'sources', return_value=files), \
                        patch.object(runner.calibration, '_system', return_value=system), \
                        patch.object(runner.matrix.launch, 'Initramfs') as image, \
                        patch.object(native_image, 'install', return_value=changed) as install:
                    with self.assertRaises(ValueError):
                        with runner.image(Path('cache'), b'task', local=object(), native=name, product=version):
                            self.fail()
                    install.assert_called_once()
                    image.return_value.add.assert_not_called()
