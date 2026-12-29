"""Pre-screen only invented candidates and controls."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import cases, cases_assets, cases_demo, cases_screen
from .test_cases import catalog, row


class Screening(unittest.TestCase):
    def setUp(self):
        self.data = catalog()
        pool = self.data.pop('pool')
        self.items = [(cases._digest(r), r) for r in pool + [row('extra')]]
        self.receipts = {}
        for key, item in self.items:
            pins = {k: item[k] for k in cases.ARTIFACTS + cases.COUNTS}
            pair = dict(nop=dict(target_passed=0, preserved_passed=7),
                        oracle=dict(target_passed=3, preserved_passed=7))
            self.receipts[key] = dict(bundle_sha256=key, pins=pins, controls=pair, cleanup=True)
        self.first = self.items[0][0]

    def test_missing_cannot_be_skipped(self):
        stats, selected = cases_screen.choose(self.data, self.items, self.receipts)
        self.assertEqual(stats['selected'], 36)
        self.assertNotIn(self.items[-1][1], selected['pool'])
        del self.receipts[self.first]
        stats, selected = cases_screen.choose(self.data, self.items, self.receipts)
        self.assertIsNone(selected)
        self.assertEqual(stats['missing']['L1'], 12)
        self.assertEqual(stats['selected'], 24)

    def test_calibration_rejections_remain_visible(self):
        first = self.receipts[self.first]
        first['controls']['nop']['target_passed'] = 1
        stats, selected = cases_screen.choose(self.data, self.items, self.receipts)
        self.assertEqual(stats['events']['target_tests'], 1)
        self.assertIn(self.items[-1][1], selected['pool'])
        first['controls']['oracle']['preserved_passed'] = 0
        stats, _ = cases_screen.choose(self.data, self.items, self.receipts)
        self.assertEqual(stats['events']['old_tests'], 1)
        del first['controls']
        first['error'] = 'import'
        stats, _ = cases_screen.choose(self.data, self.items, self.receipts)
        self.assertEqual(stats['events']['import'], 1)

    def test_unknown_state_never_excludes_or_admits(self):
        for update in (dict(cleanup=False), dict(bundle_sha256='0' * 64), dict(pins={}),
                       dict(controls={}), dict(error='tests'), dict(unexpected=True)):
            with self.subTest(fields=list(update)), self.assertRaises(ValueError):
                receipts = dict(self.receipts)
                receipts[self.first] = dict(receipts[self.first], **update)
                cases_screen.choose(self.data, self.items, receipts)

    def test_file_pins_and_receipt(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'bundles').mkdir()
            (root / 'prechecked').mkdir()

            def store(name, raw):
                path = root / name
                path.write_bytes(raw)
                path.chmod(0o600)
                return sha256(raw).hexdigest()

            bundle = cases_demo.example({'pytest.py': (0o644, b'fixture')})
            key = sha256(bundle).hexdigest()
            store('bundles/' + key, bundle)
            pins = cases_assets.precheck(root, key)[-1]
            order = store('preflight.json', cases._encode([dict(item_key=key, level='L1', bytes=len(bundle))]))
            data = dict(self.data, pool=[dict(row('case'), **pins)])
            manifest = store('candidate_catalog.json', cases._encode(data))
            fail = dict(bundle_sha256=key, pins=pins, cleanup=True, error='tests')
            store('prechecked/' + key + '.json', cases._encode(fail))
            stats, selected = cases_screen.screen(root, [(order, manifest)])
            self.assertIsNone(selected)
            self.assertEqual(stats['events'], {'tests': 1})
            for pair in ((order, '0' * 64), ('0' * 64, manifest)):
                with self.assertRaisesRegex(ValueError, 'changed'):
                    cases_screen.screen(root, [pair])

    def test_client_release_independent_of_private_grading_data(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            raw = cases_demo.example({'pytest.py': (0o644, b'fixture')})
            key = sha256(raw).hexdigest()
            workspace, deps, _, pins = cases_assets.unpack(raw, key)
            initial = pins['input_sha256']
            body = cases_assets.pack_client(workspace, deps)
            (root / 'client').mkdir()
            path = root / 'client' / initial
            path.write_bytes(body)
            path.chmod(0o600)
            with patch.object(cases, 'release', return_value=pins):
                self.assertEqual(cases_screen.client_input(root, root, root, 'D01/B'), (pins, body))
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, 'not a client bundle'):
                    cases_screen.client_input(root, root, root, 'D01/B')
            for folder, name, data in [('judge', initial, cases._encode(key)), ('bundles', key, raw)]:
                (root / folder).mkdir()
                path = root / folder / name
                path.write_bytes(data)
                path.chmod(0o600)
            with patch.object(cases, 'calibration', return_value=pins):
                self.assertEqual(cases_screen.grader_input(root, root, root, 'D01'), (pins, raw))
                pins['target_total'] += 1
                with self.assertRaisesRegex(ValueError, 'wrong grading'):
                    cases_screen.grader_input(root, root, root, 'D01')
