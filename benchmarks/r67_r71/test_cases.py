"""Invented case receipts only. Never inspect a previous or current holdout."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from . import cases


def row(name, level='L1'):
    fields = {k: cases._digest([name, k]) for k in cases.ARTIFACTS + cases.PRIVATE_HASHES}
    return dict(id='example:' + name, repository='example.org/group/' + name, level=level,
                production_files=2 if level in ('L3', 'L4') else 1, target_total=3,
                preserved_total=7, prompt='Unseen case ' + name, scope='src/', **fields)


def catalog():
    blocked = {key: [cases.fingerprints(row(key))] for key in ('history', 'debug', 'control')}
    pool = [row(slot.lower(), level) for slot, level in cases.levels().items()]
    return dict(pool=pool, exclusions=blocked, seed='1' * 64)


class Selection(unittest.TestCase):
    def test_design(self):
        assignments, digest = cases.select(catalog())
        self.assertEqual(Counter(case['level'] for case in assignments.values()),
                         dict(L1=12, L2=8, L3=8, L4=8))
        self.assertEqual([cases.levels()[s] for s in cases.levels() if s.startswith('D')],
                         ['L1'] * 5 + ['L2'] * 5 + ['L3'] * 5 + ['L4'] * 5)
        plan = cases.order()
        self.assertEqual(len(set(plan)), 60)
        self.assertEqual(plan[:20], [f'D{i:02d}/B' for i in range(1, 21)])
        self.assertEqual(plan[20:24], ['V01/B', 'V01/C', 'V02/C', 'V02/B'])
        self.assertEqual(plan[36:45], ['T01/F', 'T01/Pi', 'T01/Codex', 'T02/Pi', 'T02/Codex',
                                       'T02/F', 'T03/Codex', 'T03/F', 'T03/Pi'])
        data = catalog()
        data['pool'].reverse()
        self.assertEqual(cases.select(data), (assignments, digest))
        data['seed'] = '2' * 64
        self.assertNotEqual(cases.select(data)[0], assignments)

    def test_shared_groups_and_held_out_multifile(self):
        data = catalog()
        # L1 has an alternative repository. L2 must have exclusive access to d06.
        data['pool'].append(dict(row('extra'), repository=data['pool'][5]['repository']))
        for entry in data['pool']:
            if entry['level'] == 'L4' and entry['id'] != 'example:d16':
                entry['production_files'] = 1
        selection, _ = cases.select(data)
        self.assertEqual(selection['T08']['id'], 'example:d16')
        self.assertEqual(len(set(x['repository'] for x in selection.values())), 36)
        data['pool'][15]['production_files'] = 1
        with self.assertRaisesRegex(ValueError, 'T08'):
            cases.select(data)

    def test_invalid_cases(self):
        for key, value in [('level', 'L5'), ('production_files', 2), ('target_total', 0),
                           ('preserved_total', True), ('id', 'example:d02'), ('prompt', '   '),
                           ('repository', 'https://EXAMPLE.ORG/repo.git'), ('scope', 'a\0b'),
                           ('reference_sha256', 'missing'), ('extra', 1)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = catalog()
                data['pool'][0][key] = value
                cases.select(data)

    def test_ambiguous_and_near_duplicates(self):
        for key in ('repository', 'family_sha256', 'source_sha256', 'reference_sha256', 'input_sha256',
                    'prompt'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'insufficient'):
                data = catalog()
                data['pool'][0][key] = 'UNSEEN， case Ｄ０２' if key == 'prompt' else data['pool'][1][key]
                cases.select(data)
        for name in ('debug', 'history', 'control'):
            data = catalog()
            data['pool'].append(dict(row(name), repository=data['pool'][0]['repository']))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'insufficient'):
                cases.select(data)
            del data['exclusions'][name]
            with self.assertRaisesRegex(ValueError, 'exclusion'):
                cases.select(data)

    def test_closed_projects_need_only_the_public_repository_fingerprint(self):
        data = catalog()
        digest = cases.fingerprints(data['pool'][0])['repository']
        data['exclusions']['history'] = [dict(repository=digest)]
        with self.assertRaisesRegex(ValueError, 'insufficient'):
            cases.select(data)
        data['exclusions']['history'] = [dict(source=digest)]
        with self.assertRaisesRegex(ValueError, 'incomplete exclusion'):
            cases.select(data)


class Sealing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.vault = self.root / 'private'
        self.source = self.root / 'cases.json'
        self.source.write_text(json.dumps(catalog()))
        self.source.chmod(0o600)
        self.tasks = cases.prepare(self.source, self.vault)
        self.gate = Mock()
        self.gate.next_calibration.return_value = dict(tasks=self.tasks)
        self.gate.next_position.return_value = dict(tasks=self.tasks, calibrations={})
        self.enterContext(patch.dict(sys.modules, {cases.__package__ + '.verify': self.gate}))

    def test_exclusive_reproducible_storage(self):
        self.assertEqual(self.vault.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.vault / 'V01.json').stat().st_mode & 0o777, 0o400)
        self.assertNotIn('Unseen', str(self.tasks))
        self.assertNotIn('example', str(self.tasks))
        self.assertNotEqual(self.tasks, cases.prepare(self.source, self.root / 'another'))
        with self.assertRaises(FileExistsError):
            cases.prepare(self.source, self.vault)
        cases.audit(self.source, self.vault, self.tasks)
        data = catalog()
        data['pool'].append(row('other'))
        self.source.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'drift'):
            cases.audit(self.source, self.vault, self.tasks)

    def test_public_drift(self):
        for change in ({'level': 'L3'}, {'extra': True}, self.tasks['D02'],
                       {'case_sha256': self.tasks['V01']['case_sha256']}, {'case_sha256': '0' * 63}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                tasks = dict(self.tasks, D01=dict(self.tasks['D01'], **change))
                cases.audit(self.source, self.vault, tasks)
        del self.tasks['V08']
        with self.assertRaisesRegex(ValueError, 'missing'):
            cases.validate(self.tasks)

    def test_gate_before_private_read(self):
        self.gate.next_position.side_effect = ValueError('not authorized')
        self.gate.next_calibration.side_effect = ValueError('not frozen')
        missing = self.root / 'absent'
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            cases.release(self.root, missing, 'V01/B', 2)
        self.gate.next_position.assert_called_once_with(self.root, 'V01/B', 2)
        with self.assertRaisesRegex(ValueError, 'not frozen'):
            cases.calibration(self.root, missing, 'T01')
        self.gate.next_calibration.assert_called_once_with(self.root, 'T01')

    def test_minimal_release_and_calibration_binding(self):
        (self.vault / 'T01.json').unlink()
        (self.vault / 'V02.json').unlink()
        grader = cases.calibration(self.root, self.vault, 'V01')
        self.assertEqual(set(grader), {'slot', 'case_sha256', *cases.ARTIFACTS, *cases.COUNTS})
        fields = ('case_sha256', 'input_sha256', 'verifier_sha256', *cases.COUNTS)
        info = self.gate.next_position.return_value['calibrations']
        info['V01'] = {k: grader[k] for k in fields}
        data = cases.release(self.root, self.vault, 'V01/B')
        self.assertEqual(set(data), {'slot', 'case_sha256', 'input_sha256', 'deps_sha256', 'prompt', 'scope'})
        self.assertEqual(data['case_sha256'], self.tasks['V01']['case_sha256'])
        self.assertEqual(data, cases.release(self.root, self.vault, 'V01/C'))
        for k in fields:
            with self.subTest(field=k), patch.dict(info['V01'], {k: False}):
                with self.assertRaisesRegex(ValueError, 'wrong calibration'):
                    cases.release(self.root, self.vault, 'V01/C')

    def test_vault_drift_and_links(self):
        pin = self.vault / 'V01.json'
        pin.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'private input'):
            cases.calibration(self.root, self.vault, 'V01')
        pin.chmod(0o600)
        item = json.loads(pin.read_text())
        item['case']['scope'] = 'elsewhere'
        pin.write_text(json.dumps(item))
        with self.assertRaisesRegex(ValueError, 'frozen case'):
            cases.calibration(self.root, self.vault, 'V01')
        pin.unlink()
        pin.symlink_to(self.vault / 'T01.json')
        with self.assertRaises(OSError):
            cases.calibration(self.root, self.vault, 'V01')

    def test_cli_redaction(self):
        args = ['cases.py', str(self.source), str(self.root / 'other')]
        with patch.object(sys, 'argv', args), redirect_stdout(StringIO()) as output:
            cases.main()
        pins = json.loads(output.getvalue())
        self.assertEqual(set(pins), {'tasks', 'order'})
        cases.validate(pins['tasks'])
        manifest = self.root / 'public.json'
        manifest.write_text(output.getvalue())
        with patch.object(sys, 'argv', args + ['--audit', str(manifest)]), redirect_stdout(StringIO()):
            cases.main()
        self.source.write_text('{"private": "unseen", "private": "unseen"}')
        with patch.object(sys, 'argv', args), redirect_stderr(StringIO()) as err:
            with self.assertRaises(SystemExit):
                cases.main()
        self.assertNotIn('unseen', err.getvalue())
        self.assertIn('duplicate', err.getvalue())


if __name__ == '__main__':
    unittest.main()
