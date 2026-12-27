"""Retained public KVM controls and synthetic launch bytes only. No journal, guest or model."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import attempt, native_admission as admission, study_plan
from goal.journal import v
from clients import check_build


ROOT = check_build.ROOT


class Admission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.current, cls.controls, _, _ = v._review(ROOT)
        cls.assets = admission.assets(ROOT)
        pin = cls.current['native_builds']
        proof = v.artifact(ROOT, pin['artifact'], pin['sha256'])
        cls.prior = v.artifact(ROOT, 'evidence/delivery-kvm.json', proof['observations']['delivery-kvm.json'])

    def setUp(self):
        self.scope = dict(delivery='separate')
        self.manifest = deepcopy(self.current)
        tasks = self.manifest['tasks']
        for slot in v.TASKS[3:]:
            tasks[slot] = {k: v.object_digest([slot, k]) for k in v.TASK_DIGESTS}
        for slot in v.TASKS:
            tasks[slot]['prompt_sha256'] = v.sha(('fixture '+slot).encode())
        self.manifest['policy'] = dict(max_tokens=393216, max_requests=70, network='no-network',
                                       cpu=2, memory_bytes=8192*2**20, accelerator='kvm',
                                       scope_sha256=v.object_digest(self.scope),
                                       toolchain_sha256=study_plan.toolchain_sha256(tasks, self.assets))
        self.manifest['plan_sha256'] = v.plan_digest(self.manifest)
        self.history = {}
        self.checks = dict(self.controls)
        self.enterContext(patch.object(v, '_review', return_value=(
            {}, self.manifest, self.checks, self.history, [])))

    def boot(self, position):
        _, slot, version = position.split('/')
        name = 'mu-b' if version == 'F' else 'mu-'+version.lower()
        task = self.manifest['tasks'][slot]
        group = v.grader_group(slot)
        identity = self.checks[group+'/grade_'+slot]['identity']
        inventory = {k: self.prior[k] for k in ('installed_files', 'installed_sha256', 'entries', 'sources', 'builds')}
        return dict(inventory, task=slot, name=name, arch='x86_64', accelerator='kvm', prompt='fixture '+slot,
                    task_sha256=task['prompt_sha256'], facts={k: task[k] for k in v.TASK_DIGESTS},
                    binary_sha256=self.prior['builds'][name], head=identity['head'], tree=identity['tree'],
                    max_requests=70, max_tokens=393216, cpu=2, memory_bytes=8192*2**20, network='no-network',
                    initrd_sha256=v.sha(b'one boot'), boot_ms=1800000000000)

    def admit(self, position=v.ORDER[0], *, manifest=None, **changed):
        raw = v.canonical(dict(self.boot(position), **changed)).encode()
        return admission.launch(ROOT, position, manifest or self.manifest, raw, scope=self.scope)

    def test_closed_receipt_is_reviewable_but_never_a_new_admission(self):
        position = v.ORDER[0]
        boot = self.boot(position)
        raw = v.canonical(boot).encode()
        row = (position, 1, 'a'*64, False, 'b'*64)
        history = [row]
        self.history[position] = [dict(success=False)]
        def audit(prior, data=raw):
            return admission.recorded(ROOT, position, self.manifest, data, scope=self.scope, trial=1, history=prior)
        with patch.object(v, '_review', return_value=({}, self.manifest, self.checks, self.history, history)):
            self.assertEqual(audit(history)[0], boot)
            with self.assertRaises(ValueError):
                self.admit(position)
            for prior in ([], [(position, 1, 'a'*64, True, 'b'*64)], history+[row]):
                with self.assertRaises(ValueError):
                    audit(prior)
            with self.assertRaises(ValueError):
                audit(history, v.canonical(dict(boot, tree='d'*40)).encode())

    def test_assets_include_remeasured_driver_locks_and_installed_inventory(self):
        self.assertEqual(self.assets['installed_sha256'], self.prior['installed_sha256'])
        for name in (*check_build.INPUTS, 'benchmarks/clients/packages.json', 'benchmarks/clients/packages-x86_64.json',
                     'tests/guest/init', 'tests/guest/worker.py'):
            self.assertEqual(self.assets[name], v.sha((ROOT.parents[2]/name).read_bytes()))
        read = Path.read_bytes
        with patch.object(Path, 'read_bytes', lambda path: b'different' if path.name == 'attempt.c' else read(path)):
            with self.assertRaises(ValueError):
                admission.assets(ROOT)

    def test_all_six_diagnostics_bind_their_own_grader_and_measured_build_in_order(self):
        for position in v.ORDER[:6]:
            _, slot, version = position.split('/')
            boot, flat, grader = self.admit(position)
            self.assertEqual(boot, self.boot(position))
            self.assertEqual(grader, self.checks['R34/A/linux/grade_'+slot])
            self.assertNotIn('prompt', flat)
            v.check_launch(self.manifest, version, flat)
            self.assertEqual({k: flat[k] for k in v.TASK_DIGESTS}, boot['facts'])
            for field in attempt.PLATFORM:
                self.assertEqual(flat[field], self.manifest['policy'][field])
            self.history[position] = [dict(success=False)]

    def test_validation_requires_all_calibrations_and_the_exact_next_boot(self):
        self.history.update({key: [dict(success=False)] for key in v.ORDER[:9]})
        self.checks['R40/C/linux/candidate'] = {}
        for slot in ('V1', 'V2', 'V3'):
            self.checks['R40/C/linux/grade_'+slot] = dict(identity=dict(
                head='a'*40, tree='b'*40, disk_sha256=self.manifest['tasks'][slot]['input_sha256']))
        _, _, control = self.admit('R40/V1/B')
        self.assertEqual(control, self.checks['R40/C/linux/grade_V1'])
        with self.assertRaises(ValueError):
            self.admit('R40/V2/B')
        with self.assertRaises(ValueError):
            self.admit('R40/V1/B', tree='f'*40)
        del self.checks['R40/C/linux/grade_V3']
        with self.assertRaises(ValueError):
            self.admit('R40/V1/B')

    def test_candidate_requires_its_own_product_in_the_same_b_slot(self):
        pin = self.manifest['native_builds']
        base = v.artifact(ROOT, pin['artifact'], pin['sha256'])['B']
        source = dict(base['product'], commit='c'*40, digest='b'*64)
        driver = dict(base, product=source, binary_sha256='c'*64)
        self.manifest['versions']['C'] = dict(commit=source['commit'], source_sha256=source['digest'],
            config_sha256='f'*64, entry=base['entry'], arch=base['arch'], binary_sha256=driver['binary_sha256'],
            driver_build_sha256=v.object_digest(driver), driver=driver)
        self.history.update({key:[dict(success=False)] for key in v.ORDER[:6]})
        self.checks['R40/C/linux/candidate'] = dict(one_factor=True)
        original = self.boot('R39/D1/B')
        launch = dict(original, sources=dict(original['sources'], **{'mu-b':source}),
                      builds=dict(original['builds'], **{'mu-b':'c'*64}), binary_sha256='c'*64)

        def candidate(raw):
            return admission.launch(ROOT, 'R40/D1/C', self.manifest, v.canonical(raw).encode(), scope=self.scope)

        measured, flat, _ = candidate(launch)
        self.assertEqual(measured['name'], 'mu-b')
        self.assertEqual(flat['driver_build_sha256'], v.object_digest(driver))
        for wrong in (original, dict(launch, sources=original['sources']), dict(launch, builds=original['builds']),
                      dict(launch, name='mu-c'), dict(launch, binary_sha256=original['binary_sha256'])):
            with self.assertRaises(ValueError):
                candidate(wrong)
        del self.checks['R40/C/linux/candidate']
        with self.assertRaises(ValueError):
            candidate(launch)

    def test_final_requires_the_selected_build_and_all_three_real_controls(self):
        self.history.update({key: [dict(success=False)] for key in v.ORDER[:15]})
        for slot in ('T1', 'T2', 'T3'):
            self.checks['R41/F/linux/grade_'+slot] = dict(identity=dict(
                head='a'*40, tree='b'*40, disk_sha256=self.manifest['tasks'][slot]['input_sha256']))
        for client in ('F', 'Pi', 'Codex'):
            self.checks['R41/'+client+'/linux/transport'] = dict(rounds=2)
        versions = self.manifest['versions']
        original = self.boot('R41/T1/F')
        for selected in ('B', 'C'):
            control = self.checks['R41/F/linux/defaults'] = dict(selected=selected)
            versions['F'] = dict(versions[selected], release=dict(arch='x86_64', binary_sha256='d'*64))
            driver = versions['C']['driver']
            boot = original if selected == 'B' else dict(original, binary_sha256=driver['binary_sha256'],
                sources={**original['sources'], 'mu-b': driver['product']},
                builds={**original['builds'], 'mu-b': driver['binary_sha256']})

            def final(fields=boot, position='R41/T1/F'):
                return admission.launch(ROOT, position, self.manifest, v.canonical(fields).encode(), scope=self.scope)

            actual, flat, grader = final()
            self.assertEqual(actual, boot)
            self.assertEqual(flat['version_sha256'], v.object_digest(versions['F']))
            self.assertEqual(grader, self.checks['R41/F/linux/grade_T1'])
            for key in ('commit', 'driver_build_sha256', 'binary_sha256', 'config_sha256'):
                with patch.dict(versions['F'], {key: '0'*len(versions['F'][key])}), self.assertRaises(ValueError):
                    final()
            with patch.dict(control, selected='B' if selected == 'C' else 'C'), self.assertRaises(ValueError):
                final()
            with self.assertRaises(ValueError):
                final(position='R41/T2/F')
            with self.assertRaises(ValueError):
                final(dict(boot, name='mu-a'))
            for name in ('R41/F/linux/grade_T3', 'R41/Pi/linux/transport', 'R41/Codex/linux/transport'):
                saved = self.checks.pop(name)
                with self.assertRaises(ValueError):
                    final()
                self.checks[name] = saved

    def test_cli_launch_binds_the_selected_product_package_configuration_and_grader(self):
        from goal import cli_identity
        self.history.update({key: [dict(success=False)] for key in v.ORDER[:16]})
        versions = self.manifest['versions']
        versions['F'] = dict(versions['C'], release=dict(arch='x86_64', binary_sha256='d'*64))
        driver = versions['C']['driver']
        self.checks['R41/F/linux/defaults'] = dict(selected='C')
        for slot in ('T1', 'T2', 'T3'):
            self.checks['R41/F/linux/grade_'+slot] = dict(identity=dict(
                head='a'*40, tree='b'*40, disk_sha256=self.manifest['tasks'][slot]['input_sha256']))
        for client in ('F', 'Pi', 'Codex'):
            self.checks['R41/'+client+'/linux/transport'] = dict(rounds=2)
        original = self.boot('R41/T1/F')
        for name, identity in cli_identity.measured(ROOT, self.manifest).items():
            versions[name] = dict(identity, config_sha256=v.object_digest([name, 'settings']),
                                  driver_build_sha256=v.object_digest([name, 'driver']))
        for name in ('Pi', 'Codex'):
            position = 'R41/T1/'+name
            record = versions[name]
            boot = dict(original, name=name.lower(), binary_sha256=record['binary_sha256'],
                        config_sha256=record['config_sha256'],
                        sources={**original['sources'], 'mu-b': driver['product']},
                        builds={**original['builds'], 'mu-b': driver['binary_sha256']})

            def admit(**changed):
                return admission.launch(ROOT, position, self.manifest,
                                        v.canonical(dict(boot, **changed)).encode(), scope=self.scope)

            actual, flat, grader = admit()
            self.assertEqual(actual, boot)
            self.assertEqual(flat['entry'], name.lower())
            self.assertEqual(grader, self.checks['R41/F/linux/grade_T1'])
            for changed in (dict(name='mu-b'), dict(config_sha256='0'*64), dict(binary_sha256='0'*64),
                            dict(sources=original['sources']), dict(builds=original['builds']),
                            dict(task='T2'), dict(prompt='other')):
                with self.assertRaises(ValueError):
                    admit(**changed)
            with patch.dict(self.checks['R41/F/linux/defaults'], selected='B'), self.assertRaises(ValueError):
                admit()
            self.history[position] = [dict(success=False)]

    def test_unfrozen_changed_skipped_or_repeated_positions(self):
        with self.assertRaises(ValueError):
            self.admit(manifest=dict(self.manifest, seed='stale'))
        with self.assertRaises(ValueError):
            self.admit(v.ORDER[1])
        with self.assertRaises(ValueError):
            admission.launch(ROOT, v.ORDER[6], self.manifest, b'{}', scope=self.scope)
        self.history[v.ORDER[0]] = [dict(success=True)]
        with self.assertRaises(ValueError):
            self.admit()
        self.history.clear()
        self.manifest['plan_sha256'] = None
        with self.assertRaises(ValueError):
            self.admit()

    def test_real_platform_prompt_inputs_and_boot_timestamp_are_required(self):
        for field, wrong in [('cpu', 3), ('memory_bytes', 1024), ('network', 'internet'), ('boot_ms', True),
                             ('boot_ms', 1800000000), ('max_requests', 69), ('max_tokens', 4096),
                             ('binary_sha256', 'a'*64), ('installed_sha256', 'a'*64), ('prompt', 'changed'),
                             ('tree', 'a'*40), ('synthetic', True)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.admit(**{field: wrong})

    def test_missing_prior_control_or_changed_authority_stops_before_open(self):
        self.scope['delivery'] = 'different'
        with self.assertRaises(ValueError):
            self.admit()
        self.scope['delivery'] = 'separate'
        self.checks.pop('R34/A/linux/grade_D3')
        with self.assertRaises(ValueError):
            self.admit()

    def test_drift_in_another_image_or_a_shared_lock_changes_the_deployment(self):
        read = Path.read_bytes
        with patch.object(Path, 'read_bytes', lambda path: b'different' if path.name == 'packages.json' else read(path)):
            with self.assertRaises(ValueError):
                self.admit()
        self.manifest['tasks']['T3']['input_sha256'] = 'a'*64
        self.manifest['plan_sha256'] = v.plan_digest(self.manifest)
        with self.assertRaises(ValueError):
            self.admit()


if __name__ == '__main__':
    unittest.main()
