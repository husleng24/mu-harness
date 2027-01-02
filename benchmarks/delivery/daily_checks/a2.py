"""Exercise desktop admission at the guest launch boundary, without a guest."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd() / 'app/runtime'))
import client


class Launch(Exception):
    pass


class Manifest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / 'source'
        self.root.mkdir()
        (self.root / 'main').write_text('a')
        (self.root / 'ref').write_text('b')

    def check(self, changes, valid, profile='small'):
        path = self.root.parent / 'manifest'
        spec = dict(files=[['main', True], ['ref', False]], changes=changes,
                    verify=['/bin/true'], expected='', destination=str(path.with_suffix('.patch')))
        path.write_text(json.dumps(spec))
        argv = ['client.py', str(path), str(self.root), profile, 'fixture', '8', '24',
                '30000', 'rw', 'literal', '4096', '', '2', 'inspect']
        with patch.object(sys, 'argv', argv), patch.object(client, 'approve', return_value=True), \
                patch.object(client, 'backend', side_effect=Launch) as launch:
            with self.assertRaises((Launch, client.Stopped)) as caught:
                client.main()
            if valid:
                self.assertIsInstance(caught.exception, Launch)
                sent = launch.call_args.args[0]
                self.assertEqual(sent['spec']['changes'], changes)
                self.assertEqual(sent['contents'], ['YQ==', 'Yg=='])
            else:
                self.assertIsInstance(caught.exception, client.Stopped, 'invalid manifest reached launch')
                self.assertRegex(str(caught.exception), r'\S')
                launch.assert_not_called()

    def test_transitions(self):
        self.check([['ref', 'pkg/a'], ['main', None], [None, 'pkg/ab'], [None, 'pkg2']], True)
        for changes in (
            [[None, None]], [['MAIN', None]], [['absent', 'new']],
            [['main', None], ['main', 'new']], [['ref', 'main']],
            [[None, 'new'], ['main', 'new']], [[None, 'pkg/x'], [None, 'Pkg/y']],
            [[None, 'p'], [None, 'p/q']], [[None, 'p/q'], [None, 'p']],
        ):
            with self.subTest(changes=changes):
                self.check(changes, False)

    def test_slots(self):
        for profile, count in [('small', 64), ('build', 1024)]:
            # Renaming consumes a destination. Deleting does not free a slot.
            at_limit = [['main', 'moved'], ['ref', None]] + [[None, f'p/x{i}'] for i in range(count - 3)]
            with self.subTest(profile=profile):
                self.check(at_limit, True, profile)
                self.check(at_limit + [[None, 'extra']], False, profile)


if __name__ == '__main__':
    unittest.main()
