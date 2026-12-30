"""No services or QEMU. All client transcripts are synthetic and in a temporary round."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from verify_goal import object_digest as digest, parse
from . import verify


def _native(version, seed):
    release = {k: v for k, v in version.items() if k != 'executor_sha256'}
    rows = []
    for scenario, counts in [('repair', [4, 3, 0]), ('deny', [2, 0, 1]), ('budget', [1, 1, 0])]:
        before = digest([seed, scenario])
        row = dict(scenario=scenario, counts=counts, blocked=scenario == 'budget', release=release,
                   initial_sha256=before, final_sha256=before)
        if scenario == 'repair':
            row.update(before=9, after=0, patch_sha256=digest([seed, 'patch']), final_sha256=digest([seed, 'after']))
        rows.append(row)
    return dict(controls=rows, synthetic=True, cleaned=True, log_sha256=digest([seed, 'console']),
                runtime_sha256=digest('runtime'), image_sha256=digest('image'))


def control_log(f, row):
    from .test_mu_control import sample
    arm = 'F' if row['id'] == 'R71-mu' else row['id'][4:]
    version = f.versions[arm]
    binding = dict(client=row['id'], phase_sha256=f.m['revisions'][-1]['sha256'], plan_sha256=f.m['plan_sha256'],
                   version_sha256=digest(version), local=f.m['policy'].get('local'), service_sha256=digest(row['identity']))
    factory = sample if arm == 'F' else _native
    rounds = [dict(started_ms=f.now+i, ended_ms=f.now+i+10, receipt=factory(version, (arm, i))) for i in (5, 20)]
    return dict(binding=binding, manifest_sha256=version['source_sha256'] if arm == 'F' else digest('manifest'),
                rounds=rounds)


class Controls(unittest.TestCase):
    def fixture(self, end='cal-T01'):
        from .test_verify import Fixture
        f = Fixture(Path(self.enterContext(TemporaryDirectory())))
        f.advance(end)
        self.assertEqual(verify.verify(f.root)['missing'][0], end)
        return f

    def test_rehashed_controls_do_not_prove_two_fresh_runs(self):
        f = self.fixture()
        for name in ('R71-mu', 'R71-Pi', 'R71-Codex'):
            original = (f.evidence/(name+'.log')).read_bytes()
            for edit in (lambda log: log['rounds'].pop(),
                         lambda log: log['binding'].update(phase_sha256=digest('other')),
                         lambda log: log.update(manifest_sha256=digest('other')),
                         lambda log: log['rounds'][1].update(started_ms=f.now-100),
                         lambda log: log['rounds'][1].update(receipt=log['rounds'][0]['receipt'])):
                log = parse(original)
                edit(log)
                f.change(name, lambda row: row.update(log_sha256=f.write(name+'.log', log)))
                with self.subTest(name=name, edit=edit), self.assertRaises(ValueError):
                    verify.next_calibration(f.root, 'T01')
            f.change(name, lambda row: row.update(log_sha256=f.write(name+'.log', parse(original))))

    def test_native_receipts_are_checked_even_with_a_fresh_digest(self):
        f = self.fixture()
        name = 'R71-Codex'
        original = (f.evidence/(name+'.log')).read_bytes()
        for edit in (lambda r: r.update(cleaned=False),
                     lambda r: r.update(image_sha256=digest('other')),
                     lambda r: r.update(runtime_sha256=digest('other')),
                     lambda r: r['controls'][0].update(after=False),
                     lambda r: r['controls'][1].update(counts=[2, 1, 1]),
                     lambda r: r['controls'][2].update(blocked=False),
                     lambda r: r['controls'][1]['release'].update(binary_sha256=digest('other'))):
            log = parse(original)
            edit(log['rounds'][1]['receipt'])
            f.change(name, lambda row: row.update(log_sha256=f.write(name+'.log', log)))
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                verify.verify(f.root)

    def test_rebinding_a_trace_does_not_create_another_control(self):
        f = self.fixture('R71-Pi')
        log = parse((f.evidence/'R71-mu.log').read_bytes())
        first, second = [r['receipt']['trials'] for r in log['rounds']]
        second[1]['trace'] = first[1]['trace']
        f.change('R71-mu', lambda row: row.update(log_sha256=f.write('R71-mu.log', log)))
        with self.assertRaisesRegex(ValueError, 'reused'):
            verify.verify(f.root)

    def test_revocation_between_rounds(self):
        f = self.fixture('R71-Codex')
        log = parse((f.evidence/'R71-Pi.log').read_bytes())
        f.m['revoked_ms'] = log['rounds'][1]['started_ms']
        f.save()
        with self.assertRaisesRegex(ValueError, 'revoked client control'):
            verify.verify(f.root)

    def test_known_compatibility_run_cannot_count_toward_t(self):
        f = self.fixture('R71-Codex')
        log = parse((f.evidence/'R71-Pi.log').read_bytes())
        f.write('local-aligned-pi.json', log['rounds'][0]['receipt'])
        with self.assertRaisesRegex(ValueError, 'reused'):
            verify.verify(f.root)


class Collection(unittest.TestCase):
    def setUp(self):
        from itertools import count
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from . import local_platform, phase_controls, screening_runner
        from .test_local_candidate import sample
        from .test_verify import Fixture

        f = self.f = Fixture(Path(self.enterContext(TemporaryDirectory())))
        f.local()
        f.build = self.enterContext(sample(f))
        f.advance('R71-mu')
        private = Path(self.enterContext(TemporaryDirectory()))
        self.runner = SimpleNamespace(base=private/'curation', pending=private/'pending', _consent=Mock())
        self.runner.base.mkdir()
        self.d = SimpleNamespace(local=object(), client=private/'linux', commit='c'*40,
                                 binding=lambda: f.m['policy']['local'])
        self.enterContext(patch.object(local_platform, 'measure', return_value=self.d))
        self.enterContext(patch.object(local_platform, 'client_manifest',
            side_effect=lambda d, v: v['source_sha256'] if v['entry'] == 'mu run' else digest('manifest')))
        self.clock = self.enterContext(patch.object(screening_runner, '_now', side_effect=count(f.now)))
        self.enterContext(patch.object(screening_runner, '_checked', return_value=b'synthetic'))
        self.mu = self.enterContext(patch.object(phase_controls.mu_control, 'run'))
        self.native = self.enterContext(patch.object(phase_controls.native_runner, 'run'))
        self.audit = verify._audit(f.root)

    def collect(self, name='R71-mu'):
        from .phase_controls import collect
        return collect(self.runner, self.audit, self.d, name)

    def test_only_two_rounds_even_if_publication_was_interrupted(self):
        from . import record
        from .test_mu_control import sample

        self.mu.side_effect = [sample(self.f.versions['F'], n) for n in range(2)]
        pin, files = self.collect()
        self.assertEqual(self.collect(), (pin, files))
        self.assertEqual(self.mu.call_count, 2)
        self.assertEqual(record.append(self.f.root, pin, files)['missing'][0], 'R71-Pi')
        self.audit = verify._audit(self.f.root)
        self.native.side_effect = [_native(self.f.versions['Pi'], ('Pi', n)) for n in range(2)]
        pin, files = self.collect('R71-Pi')
        self.assertEqual(record.append(self.f.root, pin, files)['missing'][0], 'R71-Codex')
        self.assertEqual(self.native.call_count, 2)

    def test_closed_rounds_can_be_filed_later_without_dispatch(self):
        from .test_mu_control import sample
        self.mu.side_effect = [sample(self.f.versions['F'], n) for n in range(2)]
        captured = self.collect()
        self.clock.side_effect = AssertionError('fresh dispatch')
        self.assertEqual(self.collect(), captured)
        self.assertEqual(self.mu.call_count, 2)

    def test_wrong_client_revocation_and_unresolved_guest_never_retry(self):
        with self.assertRaises(ValueError):
            self.collect('R71-Codex')
        self.runner._consent.side_effect = ValueError('revocation')
        with self.assertRaisesRegex(ValueError, 'revocation'):
            self.collect()
        self.mu.assert_not_called()
        self.native.assert_not_called()
        self.runner._consent.side_effect = None
        self.mu.side_effect = ValueError('boot failure')
        with self.assertRaisesRegex(ValueError, 'boot failure'):
            self.collect()
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.collect()
        self.mu.assert_called_once()
