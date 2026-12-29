"""Exercise offline archive boundaries and redaction without starting any guests."""
import io
import tempfile
from pathlib import Path
import unittest

from amd64 import matrix, repository_setup


class Matrix(unittest.TestCase):
    def test_immutable_prefix_fresh_suffix(self):
        stream = io.BytesIO()
        frame = matrix.launch.Initramfs(stream)
        frame.add('init', 0o100755, b'bootstrap')
        base = stream.tell(), frame.seen.copy()
        prefix = stream.getvalue()
        matrix.finish_image(stream, base, 'tools')
        expected = stream.getvalue()
        self.assertNotIn(b'privileged\0', expected)
        for group in ('supervisor', 'repository-store', 'repository'):
            matrix.finish_image(stream, base, group)
            self.assertIn(b'privileged\0', stream.getvalue())
            self.assertTrue(stream.getvalue().startswith(prefix))
            matrix.finish_image(stream, base, 'tools')
            self.assertEqual(stream.getvalue(), expected)
        self.assertEqual(base[1], {'init'})
        with self.assertRaises(ValueError):
            matrix.finish_image(stream, base, 'unknown')

    def test_source_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'tests').mkdir()
            path = root/'tests/check.h'
            path.write_bytes(b'test')
            path.chmod(0o644)
            source = {'tests/check.h': [0o100644, 4, matrix.launch.digest(b'test')]}
            self.assertEqual(matrix.files(root, source)['tests/check.h'][1], b'test')
            path.write_bytes(b'edit')
            with self.assertRaises(ValueError):
                matrix.files(root, source)
            self.assertFalse(matrix.selected('benchmarks/decision/evidence/refactor/reference.zip'))
            self.assertFalse(matrix.selected('docs/acceptance/results.jsonl'))
            for required in ('worker.c', 'delivery.sh'):
                self.assertTrue(matrix.selected('benchmarks/harbor/'+required))
            self.assertFalse(matrix.selected('benchmarks/harbor/httpx-shape.jsonl'))

    def test_self_contained_toolchain_still_requires_the_original_loader(self):
        old = '*link:\n-dynamic-linker '+repository_setup.OLD+'\n'
        self.assertEqual(repository_setup.specs(old), '*link:\n-dynamic-linker '+repository_setup.NEW+'\n')
        for invalid in ('', repository_setup.OLD, '*link:\nother'):
            with self.assertRaises(ValueError):
                repository_setup.specs(invalid)
        example = 'GROUP ( AS_NEEDED ( '+repository_setup.OLD+' ) )'
        self.assertIn(repository_setup.NEW, repository_setup.libc_script(example))
        for wrong in (example+example, repository_setup.OLD, 'AS_NEEDED'):
            with self.assertRaises(ValueError):
                repository_setup.libc_script(wrong)
        observed = matrix.summary(b'LOADER bash original missing\nLOADER bash and cc verified 42\n'
                                  b'/src/tests/coding/test_repository.c:112: check failed: private\n'
                                  b'ValueError: private\n', 1)
        self.assertEqual(observed['observed'], ['LOADER bash original missing', 'LOADER bash and cc verified 42',
                                                'check test_repository.c 112', 'stopped ValueError'])
        self.assertFalse(matrix.complete(observed))

    def test_redaction_and_shutdown(self):
        body = (b'random diagnostic\nmemory.peak\r\n42\r\n'
                b'  1/1 Test  #1: checker ..... Passed   0.02 sec\n'
                b'{"scenario":"lookup","unknown":"private"}\n'
                b'PASS cleanup\nPASS cleanup private\nuid=1000(mu) gid=1000(mu) groups=1000(mu)\n')
        end = b'populated 0\nfrozen 0\nGUEST_EXIT=0\n'
        good = matrix.summary(body+end, 0)
        self.assertTrue(matrix.complete(good))
        self.assertNotIn('private', str(good))
        self.assertNotIn('diagnostic', str(good))
        self.assertIn('memory.peak 42', good['observed'])
        self.assertIn('PASS cleanup', good['observed'])
        for ending in [b'', end+end, b'GUEST_EXIT=0\n', end.replace(b'0', b'1', 1),
                       end.replace(b'EXIT=0', b'EXIT=2'), end.replace(b'frozen 0', b'frozen 1')]:
            self.assertFalse(matrix.complete(matrix.summary(body+ending, 0)))
        self.assertFalse(matrix.complete(matrix.summary(body+end, 1)))
