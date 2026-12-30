"""All successful records below are synthetic and exist only in temporary test folders."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from verify_goal import canonical, meter_digest, object_digest as digest, parse, sha
from verify_r67_r71 import main
from . import cases
from .test_cases import catalog
from .verify import accounting, next_calibration, next_position, next_protocol, plan_digest, verify
from .verify_plan import (CONTROLS, LIMITS, ROUND, SERVICE, SERVICE_START, SERVICE_END,
                          check_limits, schedule, template)


class Fixture:
    def __init__(self, root, *, total=100000, adopt=True, good=True, windows=None):
        self.root = root
        self.evidence = root / 'evidence'
        self.evidence.mkdir()
        self.vault = root / 'vault'
        source = root / 'pool.json'
        source.write_text(canonical(catalog()))
        source.chmod(0o600)
        self.cases, _ = cases.select(catalog())
        self.m = deepcopy(template())
        self.m['tasks'] = cases.prepare(source, self.vault)
        self.m['policy'] = dict(**SERVICE,
            scope_sha256=digest('policy'), window=windows or [dict(start_ms=SERVICE_START, end_ms=SERVICE_END)],
            rates=dict(hit=1, miss=2, output=3), reserve_rates=dict(hit=2, miss=3, output=4),
            max_input=10, max_output=10, hold_units=70, max_requests=70, max_ms=100,
            trial_units=200, total_units=total, unit_cny='0.00000001', max_replacements=1)
        self.m['plan_sha256'] = plan_digest(self.m)
        # Only public constants are shared with the real round.
        consent = (Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/consent.json').read_bytes()
        (root / 'consent.json').write_bytes(consent)
        inventory = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/evidence/R66-inventory.json'
        (self.evidence/inventory.name).write_bytes(inventory.read_bytes())
        self.inventory = parse(inventory.read_bytes())
        grant = dict(round=ROUND, plan_sha256=self.m['plan_sha256'],
                     grant_sha256=sha(consent), approved_ms=SERVICE_START)
        self.m['authorization_sha256'] = self.write('authorization.json', grant)
        self.pins, self.history, self.wins, self.versions = [], [], set(), {}
        self.probes = {}
        self.adopt, self.good = adopt, good
        for arm in ('B', 'C', 'Pi', 'Codex'):
            native = arm in ('Pi', 'Codex')
            self.versions[arm] = dict(entry=arm.lower() if native else 'mu run', release='test',
                commit=digest(arm)[:40], source_sha256=digest(arm+'src'),
                binary_sha256=digest(arm+'bin'), config_sha256=digest(arm+'config'),
                executor_sha256=digest('guest'))
            if native:
                from .test_native_record import _version
                self.versions[arm] = _version(arm.lower())
            else:
                from .verify_plan import launch_config
                self.versions[arm]['product_sha256'] = digest(arm+'product')
                self.versions[arm]['config_sha256'] = digest(launch_config('mu run', self.m['policy']))
        self.versions['F'] = self.versions['C' if adopt else 'B']
        self._schedule = iter(schedule())
        self.next = next(self._schedule)
        self.now = SERVICE_START + 100
        self.save()

    def write(self, name, data):
        raw = canonical(data).encode()
        (self.evidence / name).write_bytes(raw)
        return sha(raw)

    def local(self):
        from .test_record import local_scope
        from .verify_plan import LOCAL_GRANT
        local = dict(commit='c'*40, platform_sha256='a'*64, grant_sha256=LOCAL_GRANT)
        grant = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/local-consent.json'
        (self.root/'local-consent.json').write_bytes(grant.read_bytes())
        scope = local_scope(self.root, local, self.versions['B'], self.m['policy'])
        self.m['policy'].update(local=local, scope_sha256=digest(scope))
        self.write('local-scope.json', scope)
        self.m['plan_sha256'] = plan_digest(self.m)
        auth = parse((self.evidence/'authorization.json').read_bytes())
        auth.update(plan_sha256=self.m['plan_sha256'])
        self.m['authorization_sha256'] = self.write('authorization.json', auth)
        self.save()

    def save(self):
        (self.root / 'manifest.json').write_text(canonical(self.m))
        (self.root / 'results.jsonl').write_text(''.join(canonical(p)+'\n' for p in self.pins))

    def record(self, row):
        identity = row['id']
        if identity.startswith('protocol-'):
            event, = row['meter']
            from .verify_evidence import protocol_log
            log = protocol_log(event)
            (self.evidence/(identity+'.log')).write_bytes(log)
            row.update(log_sha256=sha(log))
            row.setdefault('status', 'verified')
            self.probes[event['protocol']] = event
        row.update(pending=[], started_ms=self.now, ended_ms=self.now+50)
        if self.m['revisions']:
            row['phase_sha256'] = self.m['revisions'][-1]['sha256']
        if identity.startswith('cal-') and 'local' in self.m['policy']:
            from .verify_evidence import CALIBRATION_COMMAND, CALIBRATION_PROOFS, local_calibration_log
            local = self.m['policy']['local']
            case = self.cases[row['slot']]
            row.update(commit=local['commit'], platform_sha256=local['platform_sha256'],
                       command=CALIBRATION_COMMAND, deps_sha256=case['deps_sha256'],
                       bundle_sha256=case.get('bundle_sha256', digest(identity+'bundle')),
                       **{key: digest(identity+key) for key in CALIBRATION_PROOFS})
            log = local_calibration_log(row)
            (self.evidence/(identity+'.log')).write_bytes(log)
            row.update(log_sha256=sha(log))
        pin = dict(id=identity, sha256=self.write(identity + '.json', row))
        self.pins.append(pin)
        if row.get('meter'):
            self.history.append((row.get('position', identity), row.get('trial', 1),
                                 pin['sha256'], row.get('status') == 'external_fault', row['meter_sha256']))
        self.now += 100

    def change(self, name, fn):
        pin = next(p for p in self.pins if p['id'] == name)
        row = parse((self.evidence / (name + '.json')).read_bytes())
        fn(row)
        pin['sha256'] = self.write(name + '.json', row)
        self.save()

    def freeze(self, stage):
        phases = self.m['revisions']
        versions = {k: self.versions[k] for k in {'D': ['B'], 'V': ['C'], 'T': ['F', 'Pi', 'Codex']}[stage]}
        phase = dict(stage=stage, at_ms=self.now, versions=versions,
            prefix_sha256=digest(self.pins), records=len(self.pins),
            previous_sha256=phases[-1]['sha256'] if phases else self.m['plan_sha256'])
        if stage == 'V':
            phase['prediction'] = dict(metric='retested', direction='increase', hypothesis_sha256=digest('why'))
        phase['sha256'] = digest(phase)
        phases.append(phase)

    def control(self, name):
        row = dict(id=name, source='offline', platform='linux', environment='disposable-guest', cleaned=True,
            exit=0, passed=CONTROLS.get(name, ['nop', 'oracle']), units=0, command='example',
            log_sha256=self.write(name + '.log', name), commit='1'*40)
        if name == 'R66':
            row.update(commit=self.inventory['source'])
        elif name == 'R67':
            row.update(repairs=[dict(input_sha256=digest('input'+k), file_sha256=digest('file'+k),
                policy_sha256=digest('policy'), patch_sha256=digest('patch'+k), before=1, after=0,
                rebuilt=0, error_preserved=True, settled_only_match=True, export_approved=True,
                user_preserved=True) for k in 'AB'], unconfirmed_preserved=True, guest_destroyed=True,
                replayed=False, outside_effects=False, host_fallback=False)
        elif name == 'R68':
            from r68.test_trace import sample
            row['sample_sha256'] = self.write('R68-trace.json', sample(success=False))
            row.update(collector_on_sha256=digest('on'), collector_off_sha256=digest('on'))
        elif name == 'R69':
            self.save()
            attempts = verify(self.root)['summary']['attempts']
            row.update(diagnosis_sha256=digest({r['position']: r for r in attempts if not r['invalid']}),
                       example='D01/B')
        elif name == 'R70':
            row.update(factors=1, hypothesis_sha256=digest('why'), baseline_sha256=digest(self.versions['B']),
                       candidate_sha256=digest(self.versions['C']), permission_regression=False,
                       old_regression=False)
            if 'local' in self.m['policy'] and hasattr(self, 'build'):
                row.update(commit=self.versions['C']['commit'], build_sha256=self.write('R70-build.json', self.build))
        elif name.startswith('R71-'):
            from .test_phase_controls import control_log
            arm = name.split('-')[1]
            protocol = 'responses' if arm == 'Codex' else 'chat'
            event = self.probe(protocol)
            source = self.versions['F' if arm == 'mu' else arm]['source_sha256']
            row.update(rounds=2, feedback_visible=True, denied_executions=0, over_budget_dispatches=0,
                       identity=dict(origin_sha256=source, service_request=event['id'], protocol=protocol,
                                     reply_sha256=event['reply_sha256'], account=SERVICE['account'],
                                     model=SERVICE['model'], effort=SERVICE['effort']),
                       version_sha256=digest(self.versions['F' if arm == 'mu' else arm]))
            row.update(plan_sha256=self.m['plan_sha256'], log_sha256=self.write(name+'.log', control_log(self, row)))
            if name == 'R71-mu':
                self.cost(row, 1)
        elif name == 'final':
            row.update(product_sha256=digest(self.versions['F']), history_sha256=digest(self.history),
                overrides=[], independent=True, outstanding=[], shared_changed=False,
                suites={s: dict(baseline=tests, passed=tests+['new'], skipped=[], exit=0)
                        for s, tests in self.inventory['suites'].items()})
        elif name.startswith('cal-'):
            slot = name[4:]
            case = self.cases[slot]
            row.update(slot=slot, case_sha256=self.m['tasks'][slot]['case_sha256'],
                       input_sha256=case['input_sha256'], verifier_sha256=case['verifier_sha256'],
                       target_total=3, preserved_total=7, nop=dict(target_passed=0, preserved_passed=7),
                       oracle=dict(target_passed=3, preserved_passed=7))
        self.record(row)

    def probe(self, endpoint):
        if endpoint not in self.probes:
            key = f'protocol-{len(self.probes)+1:02d}'
            row = dict(id=key, commit='3'*40, command='example', exit=0, passed=['protocol'],
                       payload='synthetic', task_inputs=False, log_sha256=self.write(key+'.log', 'ok'))
            self.cost(row, 1, endpoint)
            self.record(row)
        return self.probes[endpoint]

    def cost(self, row, n, endpoint='chat'):
        events = [dict(id=row['id']+'-req'+str(i), source='live', dispatched=True, model=SERVICE['model'],
            effort='high', reserved=70, charged=12, input=4, hit=2, miss=2, output=2,
            max_input=10, max_output=10, reserved_ms=self.now+i*2,
            dispatched_ms=self.now+i*2+1, settled_ms=self.now+i*2+1,
            settled=True) for i in range(n)]
        if row['id'].startswith(('protocol-', 'R71-')):
            from .service import probe
            for i, event in enumerate(events, 1):
                event.update(id=row['id']+'-1-req'+str(i), protocol=endpoint, model_identity='version',
                             body_sha256=sha(probe(endpoint, self.m['policy'])), reply_sha256=digest(row['id']))
        row.update(source='live', meter=events, meter_sha256=meter_digest(events), units=n*12,
                   plan_sha256=self.m['plan_sha256'])

    def trial(self, position, number=1, invalid=False):
        from r68.test_trace import sample
        from r68.trace import analyze
        slot, arm = position.split('/')
        protocol = 'responses' if arm == 'Codex' else 'chat'
        probe = self.probe(protocol)
        identity = slot + '-' + arm + '-' + str(number)
        case = self.cases[slot]
        ok = (self.adopt and position == 'V01/C') or (self.good and position in (
            'T01/F', 'T02/F', 'T03/F', 'T04/F', 'T07/F', 'T01/Pi', 'T02/Codex'))
        before, final = case['input_sha256'], digest(identity+'result')
        patch = digest(identity+'patch') if ok else None
        row = dict(id=identity, position=position, trial=number, source='live', units=0,
            case_sha256=self.m['tasks'][slot]['case_sha256'], initial_sha256=before, final_sha256=final,
            launch_sha256=digest('launch'+identity), closure_sha256=digest('closed'+identity),
            patch_sha256=patch, approved_sha256=patch, delivered=ok, retested=ok, last_change=4,
            retest=dict(action=6, revision_sha256=final, observation_sha256=digest('retest'), exit=0) if ok else None,
            entry=self.versions[arm]['entry'], version_sha256=digest(self.versions[arm]),
            scope_sha256=self.m['policy']['scope_sha256'], workspace_sha256=digest(identity+'workspace'),
            environment='disposable-guest', platform='linux', host_fallback=False, cleaned=True,
            terminal='completed', status='valid', success=ok, changed_files=2, interventions=0,
            actions=3 if ok else 2, checks=int(ok), first_change=4, first_effective=4,
            grade=dict(independent=True, verifier_sha256=case['verifier_sha256'], input_sha256=before,
                patch_sha256=patch, reconstructed_sha256=final if ok else None, within_scope=True,
                user_preserved=True, target_passed=3 if ok else None, preserved_passed=7 if ok else None,
                receipt_sha256=digest(identity+'grade')))
        self.cost(row, 4 if ok else 3)
        if arm not in ('Pi', 'Codex'):
            trace = sample(row['case_sha256'], before, final, patch, success=ok)
            row['grade']['error'] = None
            for seq, (turn, event) in enumerate(zip(trace['turns'], row['meter'], strict=True), 1):
                event.update(id=identity+'-req'+str(seq), protocol='chat', model_identity='version',
                             body_sha256=turn['input_sha256'], reply_sha256=turn['reply_sha256'])
            row['meter_sha256'] = meter_digest(row['meter'])
            reviewed = [dict(request=fact['request'], observation_sha256='0'*64,
                             proof_sha256=fact['proof_sha256'], kinds=[fact['kind']])
                        for fact in trace['review']['facts'] if fact['kind'] != 'effective']
            score = dict(request=4, after_sha256=final, target_passed=3, preserved_passed=7,
                         effective=True, error=None, proof_sha256='9'*64)
            delivery = dict(approved=ok, delivered=ok, passed=ok, final_sha256=final, patch_sha256=patch,
                            proof_sha256=row['grade']['receipt_sha256'], approved_ns=700 if ok else None,
                            delivered_ns=800 if ok else None, graded_ns=None, grade_elapsed_ns=100)
            trace['review'].update(relevance=reviewed, delivery=delivery,
                contributions=dict(target_total=3, preserved_total=7, rows=[score]))
            if ok:
                row['retest']['observation_sha256'] = analyze(trace)['commands'][0]['output_sha256']
            channel = digest(identity+'channel')
            if 'local' in self.m['policy']:
                version = self.versions[arm]
                config = dict(entry='mu run', model='deepseek-flash', effort='high', requests=70,
                              max_tokens=10, timeout_ms=120000, store=True, check_fd=True, collector=True)
                row['launch_sha256'] = cases._digest(dict(case_sha256=row['case_sha256'], input_sha256=before,
                    deps_sha256=case['deps_sha256'], prompt_sha256=trace['prompt_sha256'], config=config,
                    binary_sha256=version['binary_sha256'], product_sha256=version['product_sha256'],
                    manifest_sha256=version['source_sha256'], workspace_sha256=row['workspace_sha256'],
                    channel_sha256=channel))
            row.update(collector=True, store=True, check_fd=True, channel_sha256=channel,
                product_sha256=self.versions[arm]['product_sha256'],
                trace_sha256=self.write(identity + '-trace.json', trace),
                receipts=[dict(channel_sha256=channel, command=cmd, host_fallback=False, cleaned=True)
                          for cmd in analyze(trace)['commands'] if cmd['attempted']])
        else:
            from .test_native_record import public_example
            public_example(self, row)
        row['identity'] = dict(model=SERVICE['model'], effort=SERVICE['effort'], protocol=protocol,
                               service_request=probe['id'], model_identity='version',
                               reply_sha256=row['meter'][-1]['reply_sha256'])
        if invalid:
            proof = dict(independent=True, id=identity, meter_sha256=row['meter_sha256'],
                         effects_reconciled=True, cause='runner', review_sha256=digest('review'))
            row.update(status='external_fault', success=None,
                       fault_sha256=self.write(identity + '-fault.json', proof))
        self.record(row)

    def advance(self, until=None):
        while self.next != until:
            step = self.next
            if len(step) == 1:
                self.freeze(step)
            elif '/' in step:
                self.trial(step)
            else:
                self.control(step)
            self.next = next(self._schedule, None)
        self.save()

    def finish(self):
        self.advance()
        summary = verify(self.root)['summary']
        (self.root / 'summary.json').write_text(canonical(summary))
        for doc in ('report.md', 'progress.md'):
            (self.root / doc).write_text('[Synthetic test](summary.json)')
        return verify(self.root)


class Verification(unittest.TestCase):
    def setup_round(self, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Fixture(Path(tmp.name), **options)

    def test_observed_grading_failures_never_fabricate_test_counts(self):
        from .verify_evidence import _grade
        cal = dict(input_sha256=digest('input'), verifier_sha256=digest('judge'))
        patch, final = digest('patch'), digest('final')
        for why in ('user', 'scope', 'syntax', 'tests'):
            grade = dict(**cal, patch_sha256=patch, receipt_sha256=digest('receipt'),
                         independent=True, reconstructed_sha256=final, target_passed=None,
                         preserved_passed=None, within_scope=why != 'scope',
                         user_preserved=why != 'user', error=why)
            data = dict(patch_sha256=patch, grade=grade)
            self.assertEqual(_grade(data, cal, final, True), (False, None))
            for mutation in (dict(target_passed=0), dict(error='timeout'), dict(error='cleanup'),
                             dict(reconstructed_sha256=digest('other'))):
                with self.subTest(why=why, mutation=mutation), self.assertRaises(ValueError):
                    _grade(dict(data, grade=dict(grade, **mutation)), cal, final, True)
            with self.assertRaises(ValueError):
                _grade(data, cal, final, False)

    def test_partial_gate_and_first_release(self):
        f = self.setup_round()
        self.assertEqual(verify(f.root)['status'], 'WAITING')
        f.advance('D')
        with self.assertRaises(ValueError):
            next_calibration(f.root, 'D01')
        f.advance('cal-D01')
        self.assertEqual(cases.calibration(f.root, f.vault, 'D01')['slot'], 'D01')
        with self.assertRaises(ValueError):
            next_calibration(f.root, 'V01')
        f.advance('D01/B')
        self.assertIn('prompt', cases.release(f.root, f.vault, 'D01/B'))
        for position in ('V01/B', 'T01/F', 'D02/B'):
            with self.assertRaises(ValueError):
                next_position(f.root, position)
        f.advance('cal-D02')
        with self.assertRaises(ValueError):
            next_position(f.root, 'D01/B')
        self.assertEqual(verify(f.root)['summary']['valid'], 1)
        self.assertEqual(accounting(f.root)[1], f.history)

    def test_complete_with_different_product_outcomes(self):
        for good, adopt in ((True, True), (False, False)):
            with self.subTest(good=good):
                f = self.setup_round(good=good, adopt=adopt)
                result = f.finish()
                s = result['summary']
                self.assertEqual((result['status'], s['valid'], s['selected'], s['product_met']),
                                 ('PASS', 60, 'C' if adopt else 'B', good))
                self.assertEqual(s['control_units'], 36)
                self.assertEqual(s['total_units'], 12 * s['requests'])
                self.assertEqual(s['with_replacements']['pi']['both_failed'], 3 if good else 8)
                self.assertEqual(s['with_replacements']['codex']['wins'], 4 if good else 0)
                self.assertEqual(accounting(f.root)[1], f.history)
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(main([str(f.root)]), 0)

    def test_missing_and_invalid_cli(self):
        f = self.setup_round()
        f.advance('cal-D02')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(f.root)]), 1)
        f.pins.append(f.pins[-1])
        f.save()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(f.root)]), 2)

    def test_unapproved_replacement(self):
        f = self.setup_round()
        f.advance('D01/B')
        f.trial('D01/B', invalid=True)
        f.save()
        self.assertEqual(verify(f.root)['summary']['total_units'], 48)
        with self.assertRaises(ValueError):
            next_position(f.root, 'D01/B', 2)
        f.m['replacements'].append(dict(position='D01/B', trial=2, plan_sha256=f.m['plan_sha256'],
            prior_sha256=f.pins[-1]['sha256'], grant_sha256=digest('grant'), at_ms=f.now,
            preflight_sha256=digest('tested'), repair_sha256=digest('fixed')))
        f.save()
        next_position(f.root, 'D01/B', 2)
        f.trial('D01/B', 2)
        f.save()
        result = verify(f.root)['summary']
        self.assertEqual((result['valid'], result['total_units']), (1, 84))
        self.assertEqual(result['first_only']['groups']['D/B/L1']['valid'], 0)
        self.assertEqual(result['first_only']['groups']['D/B/L1']['units'], 36)
        self.assertEqual(result['with_replacements']['groups']['D/B/L1']['units'], 72)
        f.m['replacements'][0]['prior_sha256'] = '3'*64
        f.save()
        with self.assertRaisesRegex(ValueError, 'unmatched'):
            verify(f.root)

    def test_replacement_after_closed_service_window(self):
        start = SERVICE_START + 2000
        f = self.setup_round(windows=[dict(start_ms=SERVICE_START, end_ms=start-1000),
                                     dict(start_ms=start, end_ms=SERVICE_END)])
        f.advance('D01/B')
        f.trial('D01/B', invalid=True)
        f.save()
        with self.assertRaises(ValueError):
            next_protocol(f.root, 'protocol-02', endpoint='chat', started_ms=start)
        f.m['replacements'].append(dict(position='D01/B', trial=2, plan_sha256=f.m['plan_sha256'],
            prior_sha256=f.pins[-1]['sha256'], grant_sha256=digest('grant'), at_ms=f.now,
            preflight_sha256=digest('tested'), repair_sha256=digest('fixed')))
        f.save()
        for endpoint, at in (('chat', f.now), ('chat', start-1), ('responses', start), ('chat', SERVICE_END)):
            with self.subTest(endpoint=endpoint, at=at), self.assertRaises(ValueError):
                next_protocol(f.root, 'protocol-02', endpoint=endpoint, started_ms=at)
        next_protocol(f.root, 'protocol-02', endpoint='chat', started_ms=start)
        f.now = start
        fresh = dict(id='protocol-02', commit='2'*40, command='example', exit=0, passed=['protocol'],
                     payload='synthetic', task_inputs=False)
        f.cost(fresh, 1)
        f.record(fresh)
        f.save()
        with self.assertRaises(ValueError):
            next_protocol(f.root, 'protocol-03', endpoint='chat', started_ms=f.now)
        with self.assertRaises(ValueError):
            next_position(f.root, 'D01/B')
        next_position(f.root, 'D01/B', 2)
        f.trial('D01/B', 2)
        f.save()
        result = verify(f.root)['summary']
        self.assertEqual((result['valid'], result['control_requests'], result['total_units']), (1, 2, 96))
        f.change('D01-B-1', lambda row: row.update(pending=['unconfirmed']))
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            verify(f.root)

    def test_freeze_integrity(self):
        for msg, mutate in (
                ('frozen', lambda m: m['policy'].update(total_units=10**9)),
                ('design', lambda m: m['order'].reverse()),
                ('design', lambda m: m['criteria'].update(l1_min=1)),
                ('link', lambda m: m['revisions'][0]['versions']['B'].update(binary_sha256=digest('different'))),
                ('phase', lambda m: m['revisions'][0].update(records=1))):
            with self.subTest(msg=msg):
                f = self.setup_round()
                f.advance('D01/B')
                mutate(f.m)
                f.save()
                with self.assertRaisesRegex(ValueError, msg):
                    verify(f.root)

    def test_unavailable_or_changed_evidence(self):
        f = self.setup_round()
        f.advance('D01/B')
        (f.evidence / 'R67.log').write_text('different')
        with self.assertRaisesRegex(ValueError, 'artifact'):
            verify(f.root)
        (f.evidence / 'R67.log').unlink()
        (f.evidence / 'R67.log').symlink_to('R66.log')
        with self.assertRaisesRegex(ValueError, 'regular'):
            verify(f.root)

    def local_round(self):
        f = self.setup_round()
        f.local()
        return f

    def test_local_launch_must_match_the_actual_study_build_and_prompt(self):
        f = self.local_round()
        f.advance('cal-D02')
        self.assertEqual(verify(f.root)['missing'][0], 'cal-D02')
        f.change('D01-B-1', lambda row: row.update(launch_sha256=digest('other launch')))
        with self.assertRaisesRegex(ValueError, 'launch'):
            verify(f.root)

    def test_synthetic_control_cannot_be_an_empty_object(self):
        f = self.setup_round()
        f.advance('R71-Pi')
        f.change('R71-mu', lambda row: row.update(log_sha256=f.write('R71-mu.log', {})))
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_local_candidate_measurement_precedes_validation(self):
        from .test_local_candidate import sample
        f = self.local_round()
        with sample(f) as f.build:
            f.advance('R71-mu')
            self.assertEqual(verify(f.root)['summary']['selected'], 'C')
            f.build['rebuilt']['binary_sha256'] = f.versions['B']['binary_sha256']
            f.change('R70', lambda row: row.update(build_sha256=f.write('R70-build.json', f.build)))
            with self.assertRaisesRegex(ValueError, 'candidate build'):
                verify(f.root)

    def test_unmeasured_candidate_cannot_close_the_local_review(self):
        f = self.local_round()
        f.advance('V')
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_local_candidate_and_controls_bind_all_sixty_synthetic_positions(self):
        from .test_local_candidate import sample
        f = self.local_round()
        with sample(f) as f.build:
            result = f.finish()
            self.assertEqual(result['summary']['valid'], 60)
            self.assertEqual(result['summary']['selected'], 'C')

    def test_local_calibration_cannot_reuse_a_closed_job(self):
        from .verify_evidence import CALIBRATION_PROOFS, local_calibration_log
        f = self.local_round()
        f.advance('D02/B')
        self.assertEqual(verify(f.root)['missing'][0], 'D02/B')
        first, second = [parse((f.evidence/('cal-'+slot+'.json')).read_bytes()) for slot in ('D01','D02')]
        for field in CALIBRATION_PROOFS:
            def reuse(row):
                row.update(second)
                row[field] = first[field]
                raw = local_calibration_log(row)
                (f.evidence/'cal-D02.log').write_bytes(raw)
                row['log_sha256'] = sha(raw)
            f.change('cal-D02', reuse)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'reused local calibration'):
                verify(f.root)

    def test_controls_and_calibration(self):
        for name, msg, mutate in (
                ('R66', 'control', lambda r: r['passed'].pop()),
                ('R67', 'unresolved', lambda r: r.update(guest_destroyed=False)),
                ('R67', 'feedback-dependent', lambda r:
                 r['repairs'][1].update(file_sha256=r['repairs'][0]['file_sha256'])),
                ('R68', 'interference', lambda r: r.update(collector_off_sha256=digest('off'))),
                ('cal-D01', 'calibration', lambda r: r['oracle'].update(target_passed=2)),
                ('cal-D01', 'calibration', lambda r: r['nop'].update(preserved_passed=6))):
            with self.subTest(name=name, msg=msg):
                f = self.setup_round()
                f.advance('D01/B')
                f.change(name, mutate)
                with self.assertRaisesRegex(ValueError, msg):
                    verify(f.root)

    def test_trial_rejections(self):
        for msg, fn in (
                ('unresolved', lambda r: r.update(pending=['unknown'])),
                ('live', lambda r: r.update(simulated=True)),
                ('live', lambda r: r['meter'][0].update(source='offline')),
                ('production', lambda r: r.update(check_fd=False)),
                ('production', lambda r: r.update(collector=False)),
                ('client', lambda r: r.update(host_fallback=True)),
                ('client', lambda r: r.update(cleaned=False)),
                ('client', lambda r: r.update(entry='bash')),
                ('client', lambda r: r.update(scope_sha256='f'*64)),
                ('unsettled', lambda r: r['meter'][0].update(settled=False)),
                ('unsettled', lambda r: r['meter'][0].update(id=r['meter'][1]['id'])),
                ('reservation', lambda r: r['meter'][0].update(reserved=1)),
                ('usage', lambda r: r['meter'][0].update(charged=0)),
                ('unsettled', lambda r: r['meter'][0].update(model='different')),
                ('meter', lambda r: r.update(meter_sha256='a'*64)),
                ('success', lambda r: r.update(success=True)),
                ('retest', lambda r: r.update(retested=True)),
                ('independent', lambda r: r['grade'].update(independent=False)),
                ('trace', lambda r: r.update(first_effective=None)),
                ('delivery', lambda r: r.update(delivered=True))):
            with self.subTest(msg=msg, fn=fn):
                f = self.setup_round()
                f.advance('cal-D02')
                f.change('D01-B-1', fn)
                with self.assertRaisesRegex(ValueError, msg):
                    verify(f.root)

    def test_total_reservations_and_revocation(self):
        f = self.setup_round(total=200)
        f.advance('cal-D05')
        with self.assertRaisesRegex(ValueError, 'budget'):
            verify(f.root)
        g = self.setup_round()
        g.advance('cal-D02')
        g.m['revoked_ms'] = g.now-99  # Between reservation and first dispatch.
        g.save()
        with self.assertRaisesRegex(ValueError, 'revoked'):
            verify(g.root)
        g.m['revoked_ms'] = g.now
        g.save()
        with self.assertRaisesRegex(ValueError, 'not authorized'):
            next_calibration(g.root, 'D02')

    def test_retest_and_independent_rebuild(self):
        for msg, fn in (
                ('retest', lambda r: r['retest'].update(revision_sha256=r['initial_sha256'])),
                ('retest', lambda r: r['retest'].update(action=2)),
                ('retest', lambda r: r['retest'].update(observation_sha256='f'*64)),
                ('command', lambda r: r['receipts'].clear()),
                ('command', lambda r: r['receipts'][0].update(channel_sha256='3'*64)),
                ('success', lambda r: r['grade'].update(reconstructed_sha256=digest('wrong'))),
                ('success', lambda r: r['grade'].update(user_preserved=False)),
                ('success', lambda r: r['grade'].update(preserved_passed=1)),
                ('different patch', lambda r: r.update(approved_sha256='1'*64))):
            with self.subTest(msg=msg):
                f = self.setup_round()
                f.advance('cal-V02')
                f.change('V01-C-1', fn)
                with self.assertRaisesRegex(ValueError, msg):
                    verify(f.root)

    def test_adoption_denied_if_wrong_direction_or_regression(self):
        from .verify_evidence import choose
        control = dict(permission_regression=False, old_regression=False)
        pred = dict(metric='effective', direction='increase')
        rows = {slot+'/'+arm: dict(success=False, effective=False, delivered=False, **control)
                for slot in cases.levels() if slot.startswith('V') for arm in ('B', 'C')}
        rows['V01/C'].update(success=True, effective=True, delivered=True)
        self.assertEqual(choose(rows, control, pred), 'C')
        rows['V01/B']['effective'] = None
        self.assertEqual(choose(rows, control, pred), 'B')
        rows['V01/B']['effective'] = False
        rows['V02/C'].update(delivered=True, old_regression=None)
        self.assertEqual(choose(rows, control, pred), 'B')
        rows['V02/C'].update(delivered=False, old_regression=False)
        self.assertEqual(choose(rows, control, dict(pred, direction='decrease')), 'B')
        for key in control:
            self.assertEqual(choose(rows, dict(control, **{key: True}), pred), 'B')
        rows['V02/B']['success'] = True
        self.assertEqual(choose(rows, control, pred), 'B')
        del rows['V01/B']
        self.assertIsNone(choose(rows, control, pred))

    def test_final_cannot_redefine_baseline(self):
        f = self.setup_round()
        f.advance()
        f.change('final', lambda r: r['suites']['env'].update(baseline=['env'], passed=['env']))
        with self.assertRaisesRegex(ValueError, 'changed baseline'):
            verify(f.root)
        (f.evidence/'R66-inventory.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'artifact digest'):
            verify(f.root)

    def test_final_checks(self):
        f = self.setup_round(adopt=False)
        f.advance('T')
        f.versions['F'] = f.versions['C']
        f.advance('R71-mu')
        with self.assertRaisesRegex(ValueError, 'adopted'):
            verify(f.root)
        for msg, fn in (
                ('defaults', lambda r: r.update(product_sha256=digest('C'))),
                ('ledger', lambda r: r.update(history_sha256=digest([]))),
                ('dropped', lambda r: r['suites']['env'].update(passed=['new']))):
            with self.subTest(msg=msg):
                f = self.setup_round()
                f.advance()
                f.change('final', fn)
                with self.assertRaisesRegex(ValueError, msg):
                    verify(f.root)
        f = self.setup_round()
        f.finish()
        (f.root / 'summary.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'summary'):
            verify(f.root)

    def test_fixed_limits(self):
        p = self.setup_round().m['policy']
        for key, value in LIMITS.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_limits(dict(p, **{key: value+1}), SERVICE_START)
        for key in SERVICE:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_limits(dict(p, **{key: 'other'}), SERVICE_START)
        for start, end in ((SERVICE_START-1, SERVICE_END), (SERVICE_START, SERVICE_END+1)):
            with self.assertRaises(ValueError):
                check_limits(dict(p, window=[dict(start_ms=start, end_ms=end)]), SERVICE_START)
        for invalid in (dict(max_output=200000000, hold_units=800000030, trial_units=10**9,
                             total_units=10**9),
                        dict(reserve_rates=dict(hit=5, miss=5, output=4), hold_units=90)):
            with self.assertRaisesRegex(ValueError, 'limits'):
                check_limits(dict(p, **invalid), SERVICE_START)

    def test_paid_controls_and_incomplete_attempt(self):
        f = self.setup_round()
        f.advance('D')
        next_protocol(f.root, 'protocol-01')
        for n in range(1, 14):
            key = f'protocol-{n:02d}'
            row = dict(id=key, commit='3'*40, command='example', exit=0, passed=['protocol'],
                       payload='synthetic', task_inputs=False, log_sha256=f.write(key + '.log', 'ok'))
            f.cost(row, 1)
            f.record(row)
            f.save()
            if n == 12:
                self.assertEqual(verify(f.root)['summary']['control_requests'], 12)
                with self.assertRaises(ValueError):
                    next_protocol(f.root, 'protocol-13')
        with self.assertRaisesRegex(ValueError, 'control'):
            verify(f.root)

    def test_r68_can_precede_guest(self):
        f = self.setup_round()
        f.control('R68')
        f.save()
        self.assertNotIn('R68', verify(f.root)['missing'])
        f.control('R68')
        f.save()
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_product_does_not_depend_on_json_key_order(self):
        f = self.setup_round()
        f.advance()
        f.m['tasks'] = dict(reversed(list(f.m['tasks'].items())))
        import json
        (f.root / 'manifest.json').write_text(json.dumps(f.m))
        self.assertIs(verify(f.root)['summary']['product_met'], True)

    def test_replay_requires_actual_product_and_protocol_identity(self):
        for mutate in (lambda row: row.update(product_sha256='f'*64),
                       lambda row: row.update(identity=dict(service_request='D01-B-1-req1')),
                       lambda row: row.update(closure_sha256='unknown')):
            f = self.setup_round()
            f.advance('cal-D02')
            self.assertEqual(verify(f.root)['summary']['valid'], 1)
            f.change('D01-B-1', mutate)
            with self.assertRaises(ValueError):
                verify(f.root)

    def test_unsigned_model_version_is_not_a_receipt(self):
        f = self.setup_round()
        f.advance('cal-D02')
        def strip(row):
            del row['meter'][0]['model_identity']
            row['meter_sha256'] = meter_digest(row['meter'])
        f.change('D01-B-1', strip)
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_public_authority_cannot_be_rewritten_with_its_hash(self):
        f = self.setup_round()
        changed = dict(parse((f.root/'consent.json').read_bytes()), account='secondary')
        raw = canonical(changed).encode()
        (f.root/'consent.json').write_bytes(raw)
        auth = parse((f.evidence/'authorization.json').read_bytes())
        f.m['authorization_sha256'] = f.write('authorization.json', dict(auth, grant_sha256=sha(raw)))
        f.save()
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_replay_rechecks_protocol_projection(self):
        for mutate in (lambda r: r.update(status='failed'),
                       lambda r: r['meter'][0].update(model_identity='mapped'),
                       lambda r: r['meter'][0].update(reply_sha256='1'*64)):
            f = self.setup_round()
            f.advance('cal-D02')
            f.change('protocol-01', mutate)
            with self.assertRaises(ValueError):
                verify(f.root)

    def test_r71_control_must_bind_the_matching_endpoint_and_client(self):
        f = self.setup_round()
        f.advance('cal-T01')
        self.assertEqual(verify(f.root)['missing'][0], 'cal-T01')
        name = 'R71-Codex'
        original = parse((f.evidence/(name+'.json')).read_bytes())
        for change in (dict(origin_sha256='2'*64), dict(protocol='chat'), dict(service_request='D01-B-1-req1'),
                       dict(account='different'), dict(reply_sha256='3'*64)):
            f.change(name, lambda r: r.update(identity=dict(original['identity'], **change)))
            with self.assertRaises(ValueError):
                verify(f.root)

    def test_freeze_requires_actual_client_and_launch_configuration(self):
        f = self.setup_round()
        f.versions['B']['config_sha256'] = '1'*64
        f.advance('cal-D01')
        with self.assertRaises(ValueError):
            verify(f.root)
        for arm, key in (('Codex', 'release'), ('Pi', 'node_sha256')):
            f = self.setup_round()
            f.versions[arm][key] = 'unknown'
            f.advance('R71-mu')
            with self.assertRaises(ValueError):
                verify(f.root)

    def test_no_reuse_of_superseded_observation(self):
        f = self.setup_round()
        f.advance('D01/B')
        first = f.probe('chat')
        fresh = dict(id='protocol-02', commit='2'*40, command='example', exit=0, passed=['protocol'],
                     payload='synthetic', task_inputs=False)
        f.cost(fresh, 1)
        f.record(fresh)
        f.advance('cal-D02')
        self.assertEqual(verify(f.root)['summary']['valid'], 1)
        f.change('D01-B-1', lambda r: r['identity'].update(service_request=first['id']))
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_probe_and_dispatch_must_share_one_window(self):
        from .verify_evidence import charge
        f = self.setup_round()
        f.advance('cal-D02')
        row = parse((f.evidence/'D01-B-1.json').read_bytes())
        policy = f.m['policy']
        t = row['started_ms']
        policy['window'] = [dict(start_ms=SERVICE_START, end_ms=t+1), dict(start_ms=t+2, end_ms=SERVICE_END)]
        with self.assertRaisesRegex(ValueError, 'window'):
            charge(row, f.m, dict(approval=policy, units=0, requests=set()))

    def test_missing_identity_does_not_authorize_fault_replacement(self):
        f = self.setup_round()
        f.advance('D01/B')
        f.trial('D01/B', invalid=True)
        f.change('D01-B-1', lambda r: r.pop('identity'))
        with self.assertRaises(ValueError):
            verify(f.root)

    def test_paid_control_cannot_claim_unrelated_request(self):
        for change in (dict(body_sha256='b'*64), dict(protocol='responses')):
            f = self.setup_round()
            f.advance('R71-Pi')
            def alter(row):
                row['meter'][0].update(change)
                row['meter_sha256'] = meter_digest(row['meter'])
            f.change('R71-mu', alter)
            with self.assertRaises(ValueError):
                verify(f.root)
