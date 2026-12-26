"""Run the R34–R41 verifier on synthetic records in a disposable directory only."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import verify_goal as goal


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'))


def meter_sha(events):
    fields = ('id','model','reserved','charged','input','hit','miss','output','settled')
    return digest(encode([{k: e[k] for k in fields} for e in events]))


def grade(task, passed):
    return dict(reward=int(passed), f2p_total=task['f2p_total'], p2p_total=task['p2p_total'],
                f2p_passed=task['f2p_total'] if passed else 0, p2p_passed=task['p2p_total'])


def control(name, manifest, platform, version):
    if name in goal.CTEST:
        return dict(total=1, passed=['smoke'], exit=0, skipped=[], arch='arm64', asan=True,
                    binary_sha256=manifest['versions'][version]['binary_sha256'],
                    ubsan=True, minimal=['fixture=7 answer=8', 'fixture=9 answer=10'])
    if name in goal.LONG:
        mode, storage = goal.LONG[name]
        return [dict(mode=mode, storage=storage, width=w, variant=v, scenario=s, files=200,
                     expected=True, memory_error='budget' if s == 'short' else 'none',
                     budget=202 if s == 'lookup' else 201, calls=202 if s == 'lookup' else 201,
                     host_error='7' if s == 'short' else '0', selected=True,
                     archived=(588 if mode == 'checkpoint' else 597 if s == 'lookup' else 594)
                     if storage == 'sqlite' else 0)
                for w, v, s in goal.SCENARIOS]
    if name == 'chat_smoke':
        return [dict(history=h, width=w, quote_every=q, recovered=True, stop='complete',
                     calls=73, dispatches=73, peak=5000, total=9000, digest=digest(h+str(w)))
                for h, w, q in goal.CHAT]
    if name == 'environment_pair':
        return dict(decision=[4, 1, 2], keep=[4, 1, 2])
    if name in ('historical_tables', 'live_unit'):
        return dict(exit=0, total=106)
    if name.startswith('grade_'):
        task = manifest['tasks'][name[-2:]]
        return dict(verifier_sha256=task['verifier_sha256'], rows=[
            dict(task='datacurve/' + task['id'], checksum=task['checksum'], valid=True,
                 agent=agent, rewards=grade(task, passed))
            for passed, agent in enumerate(('nop', 'oracle'))])
    result = dict(exit=0, passed=goal.CASES[name], log_sha256=digest(name + platform + version))
    if name == 'feedback':
        result.update(peer_sha256=digest('peer'), cases=[
            dict(input_sha256=digest('before'), output_sha256=digest('after'), calls=4, approvals=1),
            dict(input_sha256=digest('after'), output_sha256=digest('after'), calls=2, approvals=0)])
    if name == 'transport':
        result.update(entry=goal.ENTRY[version][0], rounds=2, model=manifest['policy']['model'],
                      version_sha256=digest(encode(manifest['versions'][version])))
    if name == 'build':
        result['isolated_ctest'] = control('release', manifest, 'linux', 'A')
    if name == 'candidate':
        result.update(counterexample=True, positive=True, reverse=True)
    if name == 'defaults':
        result.update(selected='B', overrides=[], effective_sha256=digest('configB'))
    return result


class VerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'evidence').mkdir()
        for name in ('progress.md', 'report.md'):
            (self.root / name).write_text('[machine summary](summary.json)')
        self.manifest = json.loads((Path(__file__).resolve().parents[1] /
                                    'docs/acceptance/r34-r41/manifest.json').read_text())
        self.rows = []

    def flush(self):
        (self.root / 'manifest.json').write_text(encode(self.manifest))
        (self.root / 'results.jsonl').write_text(''.join(encode(row)+'\n' for row in self.rows))

    def record(self, kind, stage, version, platform, task, data, trial=1):
        path = f'evidence/row-{len(self.rows)}.json'
        commit = self.manifest['versions'][version]['commit']
        row = dict(kind=kind, stage=stage, version=version, platform=platform, task=task,
                   trial=trial, commit=commit, artifact=path)
        self.rows.append(row)
        self.replace(row, dict(data, platform=platform, commit=commit))
        return row

    def replace(self, row, data):
        (self.root / row['artifact']).write_text(encode(data))
        row['sha256'] = digest(encode(data))
        self.flush()

    def read(self, row):
        return json.loads((self.root / row['artifact']).read_text())

    def populate(self, gains=False):
        m = self.manifest
        for key in m['tasks']:
            if key[0] != 'D':
                m['tasks'][key] = dict(id=key, checksum=digest(key), repository=digest('repo'+key),
                                       f2p_total=3, p2p_total=4, delivery='commit')
            for field in goal.TASK_DIGESTS:
                m['tasks'][key][field] = digest(key+field)
        for version in m['versions']:
            m['versions'][version] = dict(commit=(goal.A if version == 'A' else digest(version)[:40]),
                                          source_sha256=digest(version+'source'),
                                          binary_sha256=digest(version+'binary'),
                                          config_sha256=digest('config'+version),
                                          origin='official', release=version+'-test')
        m['versions']['F']['config_sha256'] = digest('configC' if gains else 'configB')
        for group in m['inventory']:
            for name in m['inventory'][group]:
                m['inventory'][group][name] = ['smoke']
        m['policy'] = dict(model='unit-test', effort='high', service='local', cpu=2,
                           memory_bytes=4096, network='offline', scope_sha256=digest('scope'),
                           toolchain_sha256=digest('tools'), authorization_sha256=digest('grant'),
                           max_requests=2, max_ms=20, trial_units=20, total_units=500,
                           rates=dict(hit=1, miss=2, output=3))
        m['plan_sha256'] = goal.plan_digest(m)
        for group, names in m['controls'].items():
            stage, version, platform = group.split('/')
            details = {name: control(name, m, platform, version) for name in names}
            if gains and 'defaults' in details:
                details['defaults'].update(selected='C', effective_sha256=digest('configC'))
            self.record('control', stage, version, platform, 'checks',
                        dict(checks=dict.fromkeys(names, True), details=details))
        self.trials = {}
        for position in m['order']:
            stage, task, version = position.split('/')
            assignment = m['tasks'][task]
            passed = gains and version == 'C' and task == 'V1'
            request = dict(id=position, model='unit-test', input=3, hit=1, miss=2, output=1,
                           reserved=10, charged=8, settled=True, approvals=1, repeated=0,
                           edits=1, retested=True, elapsed_ms=2)
            artifact = dict(kind='autonomous', source='live', task=task, version=version, trial=1,
                            plan_sha256=m['plan_sha256'], version_sha256=digest(encode(m['versions'][version])),
                            input_sha256=assignment['input_sha256'], verifier_sha256=assignment['verifier_sha256'],
                            entry=goal.ENTRY[version][0], isolated=True, authorized=True, pending=False,
                            cleanup=True, events=[request], diff_sha256=digest('diff'), stop='complete',
                            delivery='commit', verified=True, independent=True,
                            git_commit=digest('commit')[:40], delivered_sha256=digest('diff'),
                            rewards=grade(assignment, passed), success=passed, elapsed_ms=10,
                            trace_sha256=digest(position), ledger_sha256=meter_sha([request]))
            self.trials[position] = self.record('trial', stage, version, 'linux', task, artifact)
        def phase(row):
            if row['kind'] == 'trial':
                return {'R34':1, 'R39':3, 'R40':6, 'R41':8}[row['stage']]
            return {'R34':0, 'R39':4, 'R40':5, 'R41':7}.get(row['stage'], 2)
        self.rows.sort(key=phase)
        self.flush()

    def test_partial_is_not_success(self):
        self.flush()
        result = goal.verify(self.root)
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual(result['summary']['planned'], 24)
        self.assertEqual(result['summary']['started'], 0)
        self.assertIn('R34/D1/A', result['missing'])

    def test_complete_negative_result_and_summary_integrity(self):
        self.populate()
        result = goal.verify(self.root)
        self.assertEqual(result['missing'], ['summary.json'])
        summary = result['summary']
        self.assertEqual(summary['selected'], 'B')
        self.assertEqual(summary['units'], 24 * 8)
        self.assertEqual(summary['pairs']['T:F/Pi'], [0, 3, 0])
        self.assertIsNone(summary['groups']['V:B']['units_per_success'])
        (self.root / 'summary.json').write_text(encode(summary))
        self.assertEqual(goal.verify(self.root)['status'], 'PASS')
        (self.root / 'summary.json').write_text('{}')
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_improvement_requires_changed_default(self):
        self.populate(gains=True)
        self.assertEqual(goal.verify(self.root)['summary']['selected'], 'C')
        row = self.trials['R40/V1/C']
        data = self.read(row)
        data.update(success=False, stop='timeout')
        self.replace(row, data)
        with self.assertRaisesRegex(ValueError, 'default'):
            goal.verify(self.root)

    def test_invalid_trial(self):
        self.populate()
        row = self.trials['R40/V1/C']
        original = self.read(row)
        for change in [dict(source='fake'), dict(source='replay'), dict(success=True), dict(cleanup=False),
                       dict(pending=True), dict(authorized=False), dict(entry='worker'), dict(verified=1), dict(git_commit=''),
                       dict(delivered_sha256=digest('wrong')), dict(mocked=True),
                       dict(platform='darwin'), dict(version_sha256=digest('wrong')), dict(independent=False),
                       dict(input_sha256=digest('drift')), dict(rewards=dict(original['rewards'], p2p_total=0))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replace(row, dict(original, **change))
                goal.verify(self.root)
        for change in [dict(settled=False), dict(charged=0), dict(reserved=100), dict(reserved=1),
                       dict(hit=-1), dict(output=True), dict(id='R34/D1/A'), dict(model='different')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replace(row, dict(original, events=[dict(original['events'][0], **change)]))
                goal.verify(self.root)

    def test_missing_duplicate_order_and_digest(self):
        self.populate()
        last = self.rows.pop()
        self.flush()
        self.assertIn('R41/T3/Pi', goal.verify(self.root)['missing'])
        self.rows.extend([last, last])
        self.flush()
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        self.rows.pop()
        self.rows[-1], self.rows[-2] = self.rows[-2], self.rows[-1]
        self.flush()
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        self.rows[-1], self.rows[-2] = self.rows[-2], self.rows[-1]
        self.flush()
        (self.root / last['artifact']).write_text('{}')
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_manifest_cannot_remove_obligations(self):
        self.populate()
        for key, value in [('controls', {}), ('order', []), ('plan_sha256', digest('bad')),
                           ('policy', dict(self.manifest['policy'], total_units=1))]:
            original = self.manifest[key]
            self.manifest[key] = value
            self.flush()
            with self.assertRaises(ValueError):
                goal.verify(self.root)
            self.manifest[key] = original

    def test_empty_or_misleading_evidence(self):
        self.populate()
        row = next(row for row in self.rows if row['stage'] == 'R34' and row['platform'] == 'linux')
        for name, mutate in [('release', lambda x: x.update(total=0, passed=[])),
                             ('release', lambda x: x.update(passed=['other'])),
                             ('release', lambda x: x.update(skipped=['smoke'])),
                             ('release', lambda x: x.update(minimal=[])),
                             ('release', lambda x: x.update(binary_sha256=digest('wrong'))),
                             ('long_ram', lambda x: x[0].update(calls=1)),
                             ('long_sqlite', lambda x: x[4].update(selected=False)),
                             ('checkpoint_sqlite', lambda x: x[0].update(archived=0)),
                             ('chat_smoke', lambda x: x[1].update(dispatches=0)),
                             ('long_ram', lambda x: x.pop()),
                             ('feedback', lambda x: x['cases'][1].update(approvals=1)),
                             ('checkpoint_sqlite', lambda x: x[0].update(expected=False)),
                             ('chat_smoke', lambda x: x[0].update(recovered=False)),
                             ('grade_D1', lambda x: x['rows'][0]['rewards'].update(reward=1))]:
            original = self.read(row)
            data = self.read(row)
            mutate(data['details'][name])
            self.replace(row, data)
            with self.subTest(name=name), self.assertRaises(ValueError):
                goal.verify(self.root)
            self.replace(row, original)

    def test_unapproved_retry_and_external_replacement(self):
        self.populate()
        row = self.rows[-1]
        artifact = self.read(row)
        retry = dict(artifact, trial=2, trace_sha256=digest('retry'), events=[dict(artifact['events'][0], id='retry')])
        retry['ledger_sha256'] = meter_sha(retry['events'])
        replacement = self.record('trial', row['stage'], row['version'], 'linux', row['task'], retry, 2)
        with self.assertRaisesRegex(ValueError, 'replacement'):
            goal.verify(self.root)
        self.rows.pop()
        artifact.update(stop='external_invalid', fault_proof_sha256=digest('provider outage'))
        self.replace(row, artifact)
        waiting = goal.verify(self.root)
        self.assertEqual(waiting['summary']['invalid'], 1)
        self.assertIn('R41/T3/Pi', waiting['missing'])
        self.rows.append(dict(replacement, replaces_sha256=row['sha256']))
        self.flush()
        with self.assertRaisesRegex(ValueError, 'replacement'):
            goal.verify(self.root)
        self.manifest['amendments'].append(dict(position='R41/T3/Pi', original_sha256=row['sha256'],
                                                 plan_sha256=self.manifest['plan_sha256'],
                                                 authorization_sha256=digest('approval')))
        self.flush()
        final = goal.verify(self.root)['summary']
        self.assertEqual(final['valid'], 24)
        self.assertEqual(final['first_only']['valid'], 23)
        self.assertEqual(final['units'], 25 * 8)

    def test_shared_budget_includes_reservations_and_control_cost(self):
        self.populate()
        row = self.rows[0]
        data = self.read(row)
        data.update(events=[dict(self.read(self.rows[-1])['events'][0], id='control')])
        data['ledger_sha256'] = meter_sha(data['events'])
        self.replace(row, data)
        summary = goal.verify(self.root)['summary']
        self.assertEqual(summary['control_requests'], 1)
        self.assertEqual(summary['total_requests'], 25)
        self.assertEqual(summary['control_units'], 8)
        self.assertEqual(summary['total_units'], 25 * 8)
        self.manifest['policy']['total_units'] = 25 * 8
        self.manifest['plan_sha256'] = goal.plan_digest(self.manifest)
        for row in self.trials.values():
            self.replace(row, dict(self.read(row), plan_sha256=self.manifest['plan_sha256']))
        with self.assertRaisesRegex(ValueError, 'over budget'):
            goal.verify(self.root)

    def test_only_designated_stress_case_can_stop_at_capacity(self):
        self.populate()
        row = next(r for r in self.rows if r['stage'] == 'R34' and r['platform'] == 'darwin')
        data = self.read(row)
        data['details']['chat_smoke'][2].update(recovered=False, stop='request_capacity', calls=14, dispatches=15)
        self.replace(row, data)
        self.assertEqual(goal.verify(self.root)['missing'], ['summary.json'])

    def test_unlinked_and_fake_event_cannot_be_counted_as_live(self):
        self.populate()
        row = self.trials['R34/D1/A']
        original = self.read(row)
        for change in [dict(ledger_sha256=digest('not-linked')), dict(dispatched=False), dict(trial=True),
                       dict(unauthorized=True), dict(pending_effects=True), dict(dispatches=0),
                       dict(trace_sha256=self.read(self.trials['R34/D2/A'])['trace_sha256'])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replace(row, dict(original, **change))
                goal.verify(self.root)
        for change in [dict(dispatched=False), dict(source='synthetic'), dict(mocked=True),
                       dict(effort='low'), dict(reserved=8), dict(max_input=1, max_output=1)]:
            events = [dict(original['events'][0], **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replace(row, dict(original, events=events, ledger_sha256=meter_sha(events)))
                goal.verify(self.root)

    def test_windowed_rates_and_reservation_proof(self):
        self.populate()
        m = self.manifest
        m['policy'].update(reserve_rates=dict(hit=2, miss=4, output=6),
                           window=dict(start_ms=1000, end_ms=2000))
        m['plan_sha256'] = goal.plan_digest(m)
        goal.registration(m, [])
        event = dict(id='req', input=3, hit=1, miss=2, output=1, charged=8, reserved=18,
                     max_input=3, max_output=1, reserved_ms=1000, settled_ms=1999,
                     settled=True, model='unit-test')
        self.assertEqual(goal.account([event], m['policy'], dict(units=0, requests=set())), 8)
        for change in [dict(reserved_ms=999), dict(settled_ms=2000), dict(reserved=17),
                       dict(reserved_ms=1900, settled_ms=1800), dict(max_output=2)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                goal.account([dict(event, **change)], m['policy'], dict(units=0, requests=set()))
        for change in [dict(window=None), dict(window=dict(start_ms=0, end_ms=0)),
                       dict(reserve_rates=dict(hit=0, miss=4, output=6))]:
            altered = dict(m, policy=dict(m['policy'], **change))
            altered['plan_sha256'] = goal.plan_digest(altered)
            with self.assertRaises(ValueError):
                goal.registration(altered, [])

    def test_live_success_requires_observed_usage_and_edit(self):
        self.populate(gains=True)
        row = self.trials['R40/V1/C']
        data = self.read(row)
        for change in [dict(edits=0), dict(output=0, charged=5), dict(input=0, hit=0, miss=0, charged=3)]:
            events = [dict(data['events'][0], **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replace(row, dict(data, events=events, ledger_sha256=meter_sha(events)))
                goal.verify(self.root)

    def test_event_timing(self):
        self.populate()
        row = self.trials['R41/T1/F']
        original = self.read(row)
        event = original['events'][0]
        events = [dict(event, elapsed_ms=8), dict(event, id='later', elapsed_ms=3)]
        self.replace(row, dict(original, events=events, ledger_sha256=meter_sha(events)))
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_grader_transport_and_stage_precedence(self):
        self.populate()
        original = list(self.rows)
        for stage in ('R39','R40','R41'):
            row = next(r for r in original if r['stage'] == stage and r['kind'] == 'control')
            self.rows = [row]+[r for r in original if r != row]
            self.flush()
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                goal.verify(self.root)
        self.rows = original
        row = next(r for r in self.rows if r['version'] == 'Pi' and r['kind'] == 'control')
        data = self.read(row)
        data['details']['transport']['entry'] = 'proxy'
        self.replace(row, data)
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_external_invalid_stops_later_attempts(self):
        self.populate()
        row = self.trials['R34/D1/A']
        self.replace(row, dict(self.read(row), stop='external_invalid', fault_proof_sha256=digest('host')))
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_frozen_inputs_and_identity(self):
        self.populate()
        m = self.manifest
        original = goal.plan_digest(m)
        m['versions']['A']['source_sha256'] = digest('changed')
        self.assertNotEqual(goal.plan_digest(m), original)
        m['versions']['A']['source_sha256'] = digest('Asource')
        m['inventory']['R34/A/linux']['release'].append('omitted')
        self.assertNotEqual(goal.plan_digest(m), original)

    def test_paths_and_duplicate_json_keys(self):
        self.populate()
        row = self.rows[0]
        (self.root / 'escape.json').write_text(encode(self.read(row)))
        (self.root / 'evidence/link.json').symlink_to(self.root / 'escape.json')
        for path in ['evidence/../escape.json', 'evidence/link.json', str(self.root / 'escape.json')]:
            row['artifact'] = path
            self.flush()
            with self.assertRaises(ValueError):
                goal.verify(self.root)
        (self.root / 'results.jsonl').write_text('{"kind":"a","kind":"b"}\n')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            goal.verify(self.root)


if __name__ == '__main__':
    unittest.main()
