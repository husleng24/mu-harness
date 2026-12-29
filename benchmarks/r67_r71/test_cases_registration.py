"""Offline full-path enrollment and isolated grader gates, using invented inputs."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from verify_goal import canonical, parse, sha
from . import cases, cases_assets, cases_demo, cases_registration as registration, cases_screen
from .test_cases import catalog
from .test_verify import Fixture
from .verify import next_position
from .verify_plan import plan_digest


class Enrollment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.registration = self.base/'registration'
        self.vault = self.registration/'sealed'
        for folder in ('bundles', 'client', 'judge', 'prechecked'):
            (self.base/folder).mkdir(mode=0o700)
        deps = {'pytest.py': (0o644, b'fixture')}
        demo = cases_demo.example(deps)
        workspace, _, rubric, _ = cases_assets.unpack(demo, sha(demo))
        self.data = catalog()
        self.queue = []
        self.receipts = {}
        for case in self.data['pool']:
            payload = case['id'].encode()
            files = dict(workspace, **{'user.txt': (0o644, payload)})
            reference = {f'module{i}.py': (0o644, payload) for i in range(case['production_files'])}
            bundle = cases_assets.pack(files, deps, dict(rubric, reference=reference))
            key = self.store('bundles/' + sha(bundle), bundle)
            pins = cases_assets.unpack(bundle, key)[-1]
            initial = pins['input_sha256']
            self.store('client/' + initial, cases_assets.pack_client(files, deps))
            self.store('judge/' + initial, cases._encode(key))
            controls = dict(nop=dict(target_passed=0, preserved_passed=1),
                            oracle=dict(target_passed=1, preserved_passed=1))
            receipt = dict(bundle_sha256=key, pins=pins, controls=controls, cleanup=True)
            self.receipts[initial] = receipt
            self.store('prechecked/' + key + '.json', cases._encode(receipt))
            case.update(pins)
            self.queue.append(dict(item_key=key, level=case['level'], bytes=len(bundle)))
        self.queue_pins = []
        for prefix, part in (('', slice(0, 24)), ('reserve-1-', slice(24, None))):
            order = self.store(prefix+'preflight.json', cases._encode(self.queue[part]))
            metadata = dict(self.data, pool=self.data['pool'][part])
            source = self.store(prefix+'candidate_catalog.json', cases._encode(metadata))
            self.queue_pins.append((order, source))

    def store(self, name, raw):
        path = self.base/name
        path.write_bytes(raw)
        path.chmod(0o600)
        return sha(raw)

    def begin(self):
        pins = registration.prepare(self.base, self.queue_pins)
        root = self.base/'round'
        root.mkdir()
        f = Fixture(root)
        f.m.update(pins)
        f.m['plan_sha256'] = plan_digest(f.m)
        grant = parse((f.evidence/'authorization.json').read_bytes())
        grant['plan_sha256'] = f.m['plan_sha256']
        f.m['authorization_sha256'] = f.write('authorization.json', grant)
        f.advance('cal-D01')
        self.f = f
        self.params = root, self.vault, self.base
        self.assertEqual(registration.audit(self.base, self.queue_pins, root), pins)
        self.grant, self.bundle = cases_screen.grader_input(*self.params, 'D01')
        self.receipt = cases._encode(self.receipts[self.grant['input_sha256']])
        self.proof = dict(commit='1'*40, run='local-'+'3'*64, started_ms=f.now,
                          ended_ms=f.now+10, closure_sha256='4'*64,
                          receipt_sha256=sha(self.receipt), confirmed=True)

    def test_one_private_transaction_and_full_publication_audit(self):
        pins = registration.prepare(self.base, self.queue_pins)
        self.assertEqual(set(pins), {'tasks', 'order'})
        self.assertEqual(len(pins['tasks']), 36)
        self.assertEqual(len(pins['order']), 60)
        self.assertNotIn('example', str(pins))
        self.assertNotIn('Unseen', str(pins))
        self.assertEqual(self.registration.stat().st_mode & 0o777, 0o700)
        for name in ('catalog.json', 'screen.json', 'pins.json', 'sealed/T01.json'):
            self.assertEqual((self.registration/name).stat().st_mode & 0o777, 0o400)
        self.assertEqual(registration.audit(self.base, self.queue_pins), pins)
        with self.assertRaisesRegex(ValueError, 'exists'):
            registration.prepare(self.base, self.queue_pins)
        (self.registration/'screen.json').chmod(0o600)
        self.store('registration/screen.json', b'{}')
        with self.assertRaisesRegex(ValueError, 'preflight drift'):
            registration.audit(self.base, self.queue_pins)

    def test_no_partial_registration_no_fallback(self):
        for batches in ([], self.queue_pins[:1], self.queue_pins[::-1]):
            with self.assertRaises(ValueError):
                registration.prepare(self.base, batches)
            self.assertFalse(self.registration.exists())
        with patch.object(cases, 'audit', side_effect=ValueError('corrupt seal')):
            with self.assertRaisesRegex(ValueError, 'corrupt seal'):
                registration.prepare(self.base, self.queue_pins)
        self.assertFalse(self.registration.exists())
        key = self.queue[0]['item_key']
        (self.base/'prechecked'/(key+'.json')).unlink()
        with self.assertRaisesRegex(ValueError, 'WAITING'):
            registration.prepare(self.base, self.queue_pins)
        self.assertFalse(self.registration.exists())

    def test_invalid_private_area_and_locator(self):
        location = self.data['pool'][0]['input_sha256']
        self.store('judge/' + location, cases._encode(self.queue[1]['item_key']))
        with self.assertRaisesRegex(ValueError, 'locator'):
            registration.prepare(self.base, self.queue_pins)
        self.store('judge/' + location, cases._encode(self.queue[0]['item_key']))
        self.store('client/' + location, (self.base/'bundles'/self.queue[0]['item_key']).read_bytes())
        with self.assertRaisesRegex(ValueError, 'not a client'):
            registration.prepare(self.base, self.queue_pins)
        (self.base/'client').chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'private directory'):
            registration.prepare(self.base, self.queue_pins)

    def test_rejected_candidate_cannot_hide_a_shared_project(self):
        first, second = self.data['pool'][:2]
        original = self.queue[0]
        raw = (self.base/'bundles'/original['item_key']).read_bytes()
        files, deps, rubric, _ = cases_assets.unpack(raw, sha(raw))
        files['user.txt'] = (0o644, b'another input')
        rubric['reference'] = {'counter.py': (0o644, b'another reference')}
        bundle = cases_assets.pack(files, deps, rubric)
        key = self.store('bundles/' + sha(bundle), bundle)
        pins = cases_assets.unpack(bundle, key)[-1]
        rejected = dict(first, id='rejected', family_sha256=second['family_sha256'], **pins)
        batch = dict(self.data, pool=[rejected])
        order = self.store('reserve-2-preflight.json', cases._encode([dict(item_key=key, level='L1')]))
        source = self.store('reserve-2-candidate_catalog.json', cases._encode(batch))
        record = dict(bundle_sha256=key, pins=pins, cleanup=True, error='tests')
        self.store('prechecked/' + key + '.json', cases._encode(record))
        with self.assertRaisesRegex(ValueError, 'full exclusion'):
            registration.prepare(self.base, [*self.queue_pins, (order, source)])

    def test_distinct_public_plan_is_rejected_even_if_consistent(self):
        registration.prepare(self.base, self.queue_pins)
        root = self.base/'another-round'
        root.mkdir()
        Fixture(root)
        with self.assertRaisesRegex(ValueError, 'different public'):
            registration.audit(self.base, self.queue_pins, root)

    def test_calibration_to_trial_gate_with_real_verifier(self):
        self.begin()
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            cases_screen.trial_grader_input(*self.params, 'D01/B')
        row, log, pin = registration.calibration_record(*self.params, 'D01', self.receipt, self.proof)
        self.assertEqual(row['deps_sha256'], self.grant['deps_sha256'])
        self.assertEqual(row['bundle_sha256'], sha(self.bundle))
        for hidden in (self.proof['run'], 'example', 'Unseen', 'reference_sha256'):
            self.assertNotIn(hidden, str((row, log, pin)))
        f = self.f
        self.assertFalse((f.evidence/'cal-D01.json').exists())
        (f.evidence/'cal-D01.log').write_bytes(log)
        self.assertEqual(f.write('cal-D01.json', row), pin['sha256'])
        f.pins.append(pin)
        f.save()
        next_position(f.root, 'D01/B')
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            cases_screen.grader_input(*self.params, 'D01')
        for position, trial in (('D01/B', 2), ('V01/B', 1), ('T01/Pi', 1)):
            with self.assertRaisesRegex(ValueError, 'not authorized'):
                cases_screen.trial_grader_input(*self.params, position, trial)
        for slot in ('T01', 'V01'):
            (self.vault/(slot+'.json')).unlink()
        (self.base/'client'/self.grant['input_sha256']).unlink()
        self.assertEqual(cases_screen.trial_grader_input(*self.params, 'D01/B'),
                         (self.grant, self.bundle))
        f.change('cal-D01', lambda r: r.update(verifier_sha256='3'*64))
        with self.assertRaisesRegex(ValueError, 'wrong calibration'):
            cases_screen.trial_grader_input(*self.params, 'D01/B')

    def test_formal_proof_and_count_rejections(self):
        self.begin()
        args = *self.params, 'D01'
        for update in (dict(confirmed=False), dict(receipt_sha256='5'*64), dict(run='local-abc'),
                       dict(commit='X'*40), dict(closure_sha256='0'), dict(extra='hidden'),
                       dict(started_ms=self.f.now-1), dict(ended_ms=self.f.now-1)):
            with self.subTest(keys=list(update)), self.assertRaises(ValueError):
                registration.calibration_record(*args, self.receipt, dict(self.proof, **update))
        receipt = parse(self.receipt)
        receipt['controls']['oracle']['target_passed'] = 0
        for raw in (cases._encode(receipt), self.receipt+b'\n',
                    cases._encode(dict(parse(self.receipt), cleanup=False)),
                    cases._encode(dict(parse(self.receipt), bundle_sha256='f'*64))):
            with self.assertRaises(ValueError):
                registration.calibration_record(*args, raw, dict(self.proof, receipt_sha256=sha(raw)))
        registration.calibration_record(*args, self.receipt, dict(self.proof, run='123'))
        self.f.m['revoked_ms'] = self.f.now
        self.f.save()
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            registration.calibration_record(*args, self.receipt, self.proof)

    def test_cli_exposes_only_counts_and_pins_digest(self):
        args = ['cases_registration', 'prepare', str(self.base)]
        for pair in self.queue_pins:
            args.extend(['--queue', *pair])
        with patch.object(sys, 'argv', args), redirect_stdout(StringIO()) as out:
            registration.main()
        result = parse(out.getvalue())
        self.assertEqual(set(result), {'tasks', 'positions', 'pins_sha256'})
        self.assertEqual(result['pins_sha256'], sha((self.registration/'pins.json').read_bytes()))
        args[1] = 'audit'
        with patch.object(sys, 'argv', args), redirect_stderr(StringIO()) as err:
            self.store('preflight.json', b'Unseen material')
            with self.assertRaises(SystemExit):
                registration.main()
        self.assertNotIn('Unseen', err.getvalue())
        self.assertNotIn(str(self.base), err.getvalue())
