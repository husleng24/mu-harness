"""Run the R34–R41 verifier on synthetic records in a disposable directory only."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import verify_goal as goal
from diagnosis import diagnose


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


def launched(manifest, version):
    identity = manifest['versions'][version]
    return dict(version_sha256=digest(encode(identity)), entry=identity['entry'], arch=identity['arch'],
                binary_sha256=identity['binary_sha256'], driver_build_sha256=identity['driver_build_sha256'])


def control(name, manifest, platform, version):
    if name in goal.CTEST:
        release = manifest['versions'][version]['release']
        return dict(total=1, passed=['smoke'], exit=0, skipped=[], asan=True,
                    arch=release['arch'] if platform == 'linux' else 'arm64',
                    binary_sha256=release['binary_sha256'] if platform == 'linux' else digest('darwin'),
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
        identity = dict(head=digest('head')[:40], tree=digest('tree')[:40],
                        disk_sha256=task['input_sha256'], clean=True)
        disk = dict(disk_sha256=task['input_sha256'], config_sha256=task['image_sha256'], bytes=512)
        return dict(verifier_sha256=task['verifier_sha256'], disk=disk, identity=identity, rows=[
            dict(task='datacurve/' + task['id'], checksum=task['checksum'], valid=True,
                 head=identity['head'], tree=identity['tree'], guest_exit=0, cpu=2, memory_mib=8192,
                 job_sha256=digest('job'+agent), initrd_sha256=digest('image'+agent),
                 log_sha256=digest('log'+agent), patch_sha256=digest(agent if passed else ''),
                 agent=agent, rewards=grade(task, passed))
            for passed, agent in enumerate(('nop', 'oracle'))])
    result = dict(exit=0, passed=goal.CASES[name], log_sha256=digest(name + platform + version))
    if name == 'feedback':
        result.update(peer_sha256=digest('peer'), cases=[
            dict(input_sha256=digest('before'), output_sha256=digest('after'), calls=4, approvals=1),
            dict(input_sha256=digest('after'), output_sha256=digest('after'), calls=2, approvals=0)])
    if name == 'transport':
        result.update(rounds=2, model=manifest['policy']['model'], **launched(manifest, version))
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
        # Never read a real assignment, version receipt or study result.
        tasks = dict.fromkeys(goal.TASKS)
        for i, (name, (checksum, new, old)) in enumerate(goal.D.items(), 1):
            tasks['D'+str(i)] = dict(id=name, checksum=checksum, f2p_total=new, p2p_total=old,
                                     delivery='commit', repository=name, **dict.fromkeys(goal.TASK_DIGESTS))
        versions = dict.fromkeys(goal.ENTRY)
        versions['A'] = dict(commit=goal.A, config_sha256=None, source_sha256=None, binary_sha256=None)
        self.manifest = dict(schema=1, seed='unit-test', versions=versions, tasks=tasks,
                             inventory={k:dict.fromkeys(suites) for k, suites in goal.SUITES.items()},
                             order=list(goal.ORDER), controls=json.loads(encode(goal.CONTROLS)), amendments=[],
                             policy=None, plan_sha256=None)
        self.manifest.pop("sealed_preparation", None)  # Synthetic assignments have their own inputs.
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

    def integrated(self):
        # Synthetic cross-references. The test never reads a deployed guest's log.
        m = self.manifest
        commit = m['versions']['B']['commit']
        platforms = {}
        for os in ('darwin', 'linux'):
            added = ['restricted_draft', 'restricted_entry']
            if os == 'darwin':
                added.append('restricted_transport')
            items = {k: control(k, m, os, 'B') for k in ('release', *goal.OFFLINE)}
            items['release'].update(passed=['smoke']+added, total=1+len(added))
            platforms[os] = dict(added=added, details=items, log_sha256=digest(os), offline_sha256=digest('offline'))
        inputs = {k: dict(input_sha256=digest(k), files=562, bytes=6000000, header_sha256=digest(k+'header'),
                          manifest_sha256=digest(k+'manifest')) for k in ('clean', 'defect', 'fixed')}
        isolated = dict(control('release',m,'linux','A'), failed=[], input_sha256=digest('fixed'),
                        log_sha256=digest('reviewed'))
        cases = {}
        for name in ('clean', 'defect', 'original', 'reviewed'):
            source = name if name in inputs else 'fixed'
            cases[name] = dict(input_sha256=digest(source), guest_exit=0, initrd_sha256=digest(name+'rd'),
                               log_sha256=digest(name), mu_sha256=m['versions']['A']['release']['binary_sha256'],
                               probe='custom_redefinition' if name == 'defect' else 'passed')
            if name in ('clean', 'original'):
                cases[name]['ctest'] = dict(control('release',m,'linux','A'), failed=[])
        linked = {'b-matrix.json':dict(commit=commit, platforms=platforms),
                  'independent.json':dict(baseline=goal.A, isolated_ctest=isolated, inputs=inputs, cases=cases)}
        def receipt(started=1, code=0, reason='exited'):
            return dict(started=started, exit=code, reason=reason, empty=True, removed=True, unmounted=True,
                        ok=True, errors=[], cpu_usec=2, pids_peak=2, memory_peak=2)
        records, logs = {}, dict(linux=digest('linux'))
        for key, (count, prompts, code, outcome) in goal.entry_cases().items():
            scenario = key.split('-')[-1]
            source = {'build':'defect', 'drift':'mixed', 'refuse':'mixed'}.get(scenario,scenario)
            row = dict(requests=count, prompts=prompts, exit=code, outcome=outcome, input_sha256=digest(source),
                       files=562 if scenario in ('clean','build') else 4 if source=='mixed' else 1)
            if not code or scenario == 'budget':
                row['cleanup'] = receipt(code=code)
            if outcome == 'staged':
                row['patch_sha256'] = digest('patch'+source)
            if scenario == 'build':
                row['rebuilt_sha256'] = digest('fixed')
            if key.startswith('darwin-'):
                logs[key] = digest(key)
            records[key] = row
        linked['b-entries.json'] = dict(commit=commit, logs=logs, cases=records)
        linked['independent.json']['candidate_logs'] = [
            dict(log_sha256=logs['linux'], matched=['run clean','run build','tui clean','tui build']),
            *[dict(log_sha256=logs['darwin-'+ui+'-'+mode], matched=[ui+' '+mode])
              for ui in ('run','tui') for mode in ('clean','build')]]
        suites = {k: dict(log_sha256=digest(k+'log'), initrd_sha256=digest(k+'rd'), populated=0, exit=0)
                  for k in ('repository','repository-store','supervisor')}
        for group in ('repository', 'repository-store'):
            allowed = goal.REPO_CASES | (goal.STORE_CASES if group=='repository-store' else set())
            suites[group].update(passed=sorted(allowed), self_build=['self-fix 42 123 patch 4',
                'self-build files=42 decisions=5 approved=4', 'self-fixed 42 127 patch 0',
                'self-build files=42 decisions=2 approved=1'])
        suites['supervisor'].update(passed=['supervisor dedicated guest'],receipts=[
            dict(receipt(int(mode!='wrong'), code, reason),profile=mode) for mode,code,reason in goal.RECEIPTS])
        linked['b-guest-suites.json'] = dict(commit=commit, suites=suites, deployment={
            k:digest(k) for k in ('linux_initrd_sha256','darwin_initrd_sha256','kernel_sha256')})
        for key, data in linked.items():
            (self.root/'evidence'/key).write_text(encode(data))
        return {k:digest(encode(data)) for k,data in linked.items()}, isolated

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
                                          driver_build_sha256=digest(version+'driver'),
                                          arch='x86_64', entry=goal.ENTRY[version][-1])
            if version in ('Pi', 'Codex'):
                m['versions'][version].update(origin='official', release=version+'-test')
            if version in ('A', 'B', 'F'):
                m['versions'][version]['release'] = dict(arch='aarch64', binary_sha256=digest(version+'release'))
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
        related, isolated = self.integrated()
        for group, names in m['controls'].items():
            stage, version, platform = group.split('/')
            details = {name: control(name, m, platform, version) for name in names}
            if gains and 'defaults' in details:
                details['defaults'].update(selected='C', effective_sha256=digest('configC'))
            graders = {k: details.pop(k) for k in names if k.startswith(('grade_V', 'grade_T'))}
            if graders:
                self.record('control', stage, version, platform, 'graders',
                            dict(checks=dict.fromkeys(graders, True), details=graders))
            envelope = dict(checks=dict.fromkeys(details, True), details=details)
            if stage in ('R35','R36','R37','R38'):
                envelope['related_sha256'] = related
                for name, item in details.items():
                    item['log_sha256'] = related['b-entries.json']
                    if name == 'build':
                        item['isolated_ctest'] = isolated
            self.record('control', stage, version, platform, 'checks', envelope)
        self.trials = {}
        for position in m['order']:
            stage, task, version = position.split('/')
            assignment = m['tasks'][task]
            passed = gains and version == 'C' and task == 'V1'
            request = dict(id=position, model='unit-test', input=3, hit=1, miss=2, output=1,
                           reserved=10, charged=8, settled=True, approvals=1, repeated=0,
                           edits=1, retested=True, elapsed_ms=2)
            artifact = dict(kind='autonomous', source='live', task=task, version=version, trial=1,
                            plan_sha256=m['plan_sha256'], **launched(m, version),
                            input_sha256=assignment['input_sha256'], verifier_sha256=assignment['verifier_sha256'],
                            isolated=True, authorized=True, pending=False,
                            cleanup=True, events=[request], diff_sha256=digest('diff'), stop='complete',
                            delivery='commit', verified=True, independent=True,
                            git_commit=digest('commit')[:40], delivered_sha256=digest('diff'),
                            rewards=grade(assignment, passed), success=passed, elapsed_ms=10,
                            trace_sha256=digest(position), ledger_sha256=meter_sha([request]))
            artifact['commit_receipt'] = dict(base=digest('head')[:40], tip=artifact['git_commit'],
                tree=digest('result')[:40], ancestor=True, guest_exit=0, bundle_sha256=digest('commits'),
                job_sha256=digest('review'), log_sha256=digest('grader'), rewards=artifact['rewards'],
                patch_sha256=artifact['diff_sha256'], input_sha256=assignment['input_sha256'],
                verifier_sha256=assignment['verifier_sha256'])
            if stage in ('R34', 'R39'):
                request.update(edits=0, retested=False)
                artifact.update(verified=False, delivery='none', diff_sha256=digest(''))
                for field in ('git_commit', 'delivered_sha256', 'commit_receipt'):
                    del artifact[field]
                if task == 'D3' and version == 'B':
                    artifact['stop'] = 'timeout'
            self.trials[position] = self.record('trial', stage, version, 'linux', task, artifact)
        def phase(row):
            if row['kind'] == 'trial':
                if row['stage'] == 'R40':
                    return 6 if row['task'].startswith('D') else 8
                return {'R34':1, 'R39':3, 'R41':11}[row['stage']]
            if row['task'] == 'graders':
                return {'R40':7, 'R41':10}[row['stage']]
            return {'R34':0, 'R39':4, 'R40':5, 'R41':9}.get(row['stage'], 2)
        self.rows.sort(key=phase)
        self.diagnosis = next(row for row in self.rows if row['stage']=='R39' and row['kind']=='control')
        self.pair_traces()

    def pair_traces(self):
        control = self.read(self.diagnosis)
        pairs = control['details']['diagnosis']['rows'] = []
        for task in ('D1', 'D2', 'D3'):
            traces, trials, paths = [], [], {}
            for stage, version in (('R34','A'), ('R39','B')):
                row = self.trials[f'{stage}/{task}/{version}']
                data = self.read(row)
                turn = dict(request=1, event_id=data['events'][0]['id'], bytes=512, calls=[],
                            input_sha256=digest(task+version if task == 'D1' else task), response_sha256=digest('reply'))
                stop = dict(kind='complete' if data['stop']=='complete' else 'other',
                            request=1, attempts=1, dispatches=1, finish=0, memory_error='none', host_error=0, host_api=0)
                trace = dict(kind='autonomous', source='live', trial=data['trial'], task=task, version=version,
                             scope_sha256=data['plan_sha256'], version_sha256=data['version_sha256'],
                             ledger_sha256=data['ledger_sha256'], turns=[turn], facts=[], delivery=None, stop=stop)
                paths[version] = f"evidence/trace-{task}-{version}-{data['trial']}.json"
                (self.root/paths[version]).write_text(json.dumps(trace, indent=2)+'\n')
                data['trace_sha256'] = digest(encode(trace))
                self.replace(row, data)
                traces.append(trace)
                trials.append(data)
            comparison = diagnose.compare(*traces, *trials)
            pairs.append(dict(task=task, traces=paths, comparison=comparison,
                              counterevidence_sha256=goal.object_digest(comparison['counterevidence'])))
        self.replace(self.diagnosis, control)

    def test_formal_diagnosis_comparison_is_recomputed(self):
        self.populate()
        summary = goal.verify(self.root)['summary']
        a, b, c = summary['diagnosis']
        self.assertEqual(a['comparison']['first_difference']['field'], 'input')
        self.assertIsNone(b['comparison']['first_difference'])
        self.assertEqual(c['comparison']['right']['stop'], 'unknown')
        self.assertEqual(c['comparison']['left']['delivery'], 'unknown')
        expected = {version: dict(trace_sha256=c['trace_sha256'][version], groups={}, turn_gaps=[]) for version in 'AB'}
        self.assertEqual(c['counterevidence_sha256'], goal.object_digest(expected))
        for mutate in [lambda rows: rows.pop(), lambda rows: rows.reverse(),
                       lambda rows: rows[0].pop('counterevidence_sha256'),
                       lambda rows: rows[0].update(counterevidence_sha256=digest('unrelated')),
                       lambda rows: rows[0]['comparison']['counterevidence']['B']['groups'].update(ok={}),
                       lambda rows: rows[0]['comparison']['counterevidence']['B']['turn_gaps'].append({}),
                       lambda rows: rows[0]['comparison'].update(first_difference=None),
                       lambda rows: rows[0]['comparison']['first_difference'].update(turn=True),
                       lambda rows: rows[2]['comparison']['right'].update(stop='memory_budget'),
                       lambda rows: rows[0]['traces'].update(B=rows[1]['traces']['B'])]:
            data = self.read(self.diagnosis)
            original = self.read(self.diagnosis)
            mutate(data['details']['diagnosis']['rows'])
            self.replace(self.diagnosis, data)
            with self.assertRaises(ValueError):
                goal.verify(self.root)
            self.replace(self.diagnosis, original)

    def test_diagnostic_trace_cannot_be_relabelled_or_unlinked(self):
        self.populate()
        path = self.root/'evidence/trace-D1-A-1.json'
        row = self.trials['R34/D1/A']
        original = self.read(row)
        raw = path.read_bytes()
        path.write_text('{}')
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        for change in [dict(kind='synthetic'), dict(source='replay'), dict(fake=True), dict(trial=2),
                       dict(version='B'), dict(version_sha256=digest('other')), dict(ledger_sha256=digest('other')),
                       dict(task='D2'), dict(scope_sha256=digest('plan')), dict(turns=[]),
                       dict(delivery=dict(outcome='verified', proof_sha256=digest('bad'), required='commit'))]:
            trace = dict(json.loads(raw), **change)
            path.write_text(encode(trace))
            self.replace(row, dict(original, trace_sha256=digest(encode(trace))))
            with self.subTest(change=change), self.assertRaises(ValueError):
                goal.verify(self.root)
        for change in [dict(event_id='foreign'), dict(mocked=True)]:
            trace = json.loads(raw)
            trace['turns'][0].update(change)
            path.write_text(encode(trace))
            self.replace(row, dict(original, trace_sha256=digest(encode(trace))))
            with self.assertRaises(ValueError):
                goal.verify(self.root)

    def test_diagnosis_uses_approved_replacement_only(self):
        self.populate()
        position = 'R34/D1/A'
        row = self.trials[position]
        original = self.read(row)
        retry = dict(original, trial=2, events=[dict(original['events'][0], id='replacement')],
                     trace_sha256=digest('new trace'))
        retry['ledger_sha256'] = meter_sha(retry['events'])
        self.replace(row, dict(original, stop='external_invalid', fault_proof_sha256=digest('external')))
        self.manifest['amendments'].append(dict(position=position, original_sha256=row['sha256'],
            plan_sha256=self.manifest['plan_sha256'], authorization_sha256=digest('approved')))
        replacement = self.record('trial', 'R34', 'A', 'linux', 'D1', retry, 2)
        replacement['replaces_sha256'] = row['sha256']
        self.rows.insert(self.rows.index(row)+1, self.rows.pop())
        self.flush()
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        self.trials[position] = replacement
        self.pair_traces()
        summary = goal.verify(self.root)['summary']
        self.assertEqual(summary['diagnosis'][0]['trials'], dict(A=2, B=1))
        self.assertEqual(summary['first_only']['valid'], 23)
        self.assertEqual(summary['total_requests'], 25)

    def test_admit_only_measured_next_launch_with_verified_predecessors(self):
        self.populate()
        first, second = goal.ORDER[:2]
        trial = self.trials[first]
        self.rows = self.rows[:self.rows.index(trial)]
        self.flush()
        launch = launched(self.manifest, 'A')
        with self.assertRaises(ValueError):
            goal.next_trial(self.root, second, launch)
        for field in launch:
            with self.assertRaises(ValueError):
                goal.next_trial(self.root, first, dict(launch, **{field: 'changed'}))
        m, prior = goal.next_trial(self.root, first, launch)
        self.assertEqual(m, self.manifest)
        self.assertEqual(prior, [])
        self.rows.append(trial)
        self.flush()
        with self.assertRaises(ValueError):
            goal.next_trial(self.root, first, launch)
        _, prior = goal.next_trial(self.root, second, launch)
        self.assertEqual(prior, [(first, 1, trial["sha256"], False, self.read(trial)["ledger_sha256"])])
        self.rows.pop()
        self.rows = [r for r in self.rows if r["platform"] != "linux"]
        self.flush()
        with self.assertRaises(ValueError):
            goal.next_trial(self.root, first, launch)

    def test_invalid_launch_requires_explicit_linked_replacement(self):
        self.populate()
        first, second = goal.ORDER[:2]
        row = self.trials[first]
        self.rows = self.rows[:self.rows.index(row)+1]
        self.replace(row, dict(self.read(row), stop='external_invalid', fault_proof_sha256=digest('fault'),
                               success=False))
        self.flush()
        launch = launched(self.manifest, 'A')
        for pos, trial in [(first, 1), (first, 2), (second, 1)]:
            with self.assertRaises(ValueError):
                goal.next_trial(self.root, pos, launch, trial=trial)
        self.manifest['amendments'].append(dict(position=first, original_sha256=row['sha256'],
            plan_sha256=self.manifest['plan_sha256'], authorization_sha256=digest('approved')))
        self.flush()
        _, prior = goal.next_trial(self.root, first, launch, trial=2)
        self.assertTrue(prior[-1][3])
        for pos, trial in [(first, 1), (first, 3), (second, 1), (second, 2)]:
            with self.assertRaises(ValueError):
                goal.next_trial(self.root, pos, launch, trial=trial)

    def test_database_start_requires_the_grader_log_and_listener(self):
        measured = dict(nofile=65536, mongo_log=True, mongo_ready=True)
        goal.check_database(dict(database=measured))
        for changed in (None, dict(measured, mongo_log=False), dict(measured, mongo_ready=1),
                        dict(measured, nofile=1024), dict(mongo_ready=True)):
            with self.assertRaises(ValueError):
                goal.check_database(dict(database=changed))

    def test_partial_is_not_success(self):
        self.flush()
        result = goal.verify(self.root)
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual(result['summary']['planned'], 24)
        self.assertEqual(result['summary']['started'], 0)
        self.assertIn('R34/D1/A', result['missing'])

    def test_interrupted_meter_cannot_claim_unobserved_activity(self):
        self.populate()
        row = self.trials[goal.ORDER[0]]
        data = self.read(row)
        event = dict(data['events'][0], reserved_ms=100, settled_ms=103)
        fields = ('approvals', 'elapsed_ms', 'edits', 'repeated', 'retested')
        for field in fields:
            del event[field]
        data.update(stop='external_invalid', activity='unavailable', independent=False,
                    fault_proof_sha256=digest('fault'), ledger_sha256=goal.meter_digest([event]))

        def score(record):
            ledger = dict(traces=set(), requests=set(), units=0)
            return goal.score(self.manifest, row, dict(data, events=[record]), ledger, None)

        self.assertIsNone(score(event)['approvals'])
        for field in fields:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'incorrect interruption'):
                score(dict(event, **{field: 0}))

    def test_no_grade_is_distinct_from_zero_regressions(self):
        self.populate()
        first = goal.ORDER[0]
        trial = self.trials[first]
        self.rows = self.rows[:self.rows.index(trial)+1]
        self.replace(trial, dict(self.read(trial), stop='external_invalid', fault_proof_sha256=digest('fault')))
        report = goal.verify(self.root)['summary']
        for group in ('D:A', 'T:Codex'):
            with self.subTest(group=group):
                result = report['groups'][group]
                self.assertEqual(result['valid'], 0)
                for name in ('old_lost', 'context_interruptions', 'edited', 'retested', 'retest_rate'):
                    self.assertIsNone(result[name])
        self.assertEqual(report['invalid'], 1)
        self.assertEqual((report['requests'], report['units'], report['elapsed_ms']), (1, 8, 10))

    def test_only_graded_attempts_measure_regressions_and_retests(self):
        self.populate()
        first = goal.ORDER[0]
        scored = goal.verify(self.root)['summary']['attempts'][first][0]
        interrupted = dict(scored, success=None, stop='external_invalid', repeated=None, approvals=None)
        del interrupted['old_lost']
        replacement = dict(scored, old_lost=2, stop='context_capacity', retested=False)
        result = goal.statistics({first: [interrupted, replacement]}, [first])
        self.assertEqual((result['valid'], result['invalid'], result['requests'], result['units']), (1, 1, 2, 16))
        self.assertEqual((result['old_lost'], result['context_interruptions']), (2, 1))
        self.assertEqual((result['edited'], result['retested'], result['retest_rate']), (1, 0, 0))
        self.assertIsNone(result['repeated'])
        self.assertIsNone(result['approvals'])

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

    def test_preparation_cannot_be_reused_for_another_roster(self):
        self.populate()
        m = self.manifest
        m['sealed_preparation'] = dict(artifact='evidence/observations.json', sha256=digest('proof'),
                                       tasks_sha256=goal.object_digest(m['tasks']))
        m['plan_sha256'] = goal.plan_digest(m)
        goal.registration(m, [])
        m['tasks']['V3']['input_sha256'] = digest('changed disk')
        m['plan_sha256'] = goal.plan_digest(m)
        with self.assertRaisesRegex(ValueError, 'sealed'):
            goal.registration(m, [])

    def test_missing_or_incomplete_preparation(self):
        path = self.root/'evidence/observations.json'
        proof = dict(verified=8, distinct_nonces=8, clean=8, reproduced=8,
                     matched_D=3, guest_exit=0, tasks_sha256=digest('roster'))
        self.manifest['sealed_preparation'] = dict(artifact='evidence/observations.json',
            sha256=digest(encode(proof)), tasks_sha256=digest('roster'))
        self.flush()
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        path.write_text(encode(proof))
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_failed_calibration_cannot_admit_a_trial(self):
        self.populate()
        proof = control('grade_D3', self.manifest, 'linux', 'A')
        proof['rows'][0]['rewards']['p2p_passed'] -= 1
        row = self.record('control', 'R34', 'A', 'linux', 'grade_D3',
                          dict(checks=dict(grade_D3=False), details=dict(grade_D3=proof)))
        self.rows = [row]
        self.flush()
        result = goal.verify(self.root)
        self.assertIn('R34/A/linux/grade_D3', result['missing'])
        self.assertEqual(result['summary']['rejected_graders'][0]['counts'][0]['p2p_passed'], 167)
        self.assertEqual(result['summary']['started'], 0)
        data = self.read(row)
        data['checks']['grade_D3'] = True
        self.replace(row, data)
        with self.assertRaises(ValueError):
            goal.verify(self.root)
        data['checks']['grade_D3'] = False
        data['details']['grade_D3']['rows'][0]['rewards']['p2p_passed'] += 1
        self.replace(row, data)
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_empty_or_misleading_evidence(self):
        self.populate()
        row = next(row for row in self.rows if row['stage'] == 'R34' and row['platform'] == 'linux')
        for name, mutate in [('release', lambda x: x.update(total=0, passed=[])),
                             ('release', lambda x: x.update(passed=['other'])),
                             ('release', lambda x: x.update(skipped=['smoke'])),
                             ('release', lambda x: x.update(minimal=[])),
                             ('release', lambda x: x.update(binary_sha256=digest('wrong'))),
                             ('release', lambda x: x.update(arch='x86_64')),
                             ('long_ram', lambda x: x[0].update(calls=1)),
                             ('long_sqlite', lambda x: x[4].update(selected=False)),
                             ('checkpoint_sqlite', lambda x: x[0].update(archived=0)),
                             ('chat_smoke', lambda x: x[1].update(dispatches=0)),
                             ('long_ram', lambda x: x.pop()),
                             ('feedback', lambda x: x['cases'][1].update(approvals=1)),
                             ('checkpoint_sqlite', lambda x: x[0].update(expected=False)),
                             ('chat_smoke', lambda x: x[0].update(recovered=False)),
                             ('grade_D1', lambda x: x['rows'][0]['rewards'].update(reward=1)),
                             ('grade_D1', lambda x: x['rows'][1].update(tree=digest('different')[:40])),
                             ('grade_D1', lambda x: x['rows'][1].update(guest_exit=1)),
                             ('grade_D1', lambda x: x['rows'][1].update(accelerator='kvm')),
                             ('grade_D1', lambda x: x['rows'][1].update(patch_sha256=digest(''))),
                             ('grade_D1', lambda x: x['disk'].update(disk_sha256=digest('different')))]:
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
        self.pair_traces()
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

    def test_unrelated_commit_cannot_count_as_delivery(self):
        self.populate(gains=True)
        row = self.trials['R40/V1/C']
        data = self.read(row)
        empty = digest('')
        for change in [dict(diff_sha256=empty, delivered_sha256=empty),
                       dict(git_commit=digest('head')[:40]),
                       dict(git_commit=digest('unrelated')[:40])]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'commit|delivery'):
                self.replace(row, dict(data, **change))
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

    def test_holdout_graders_need_prior_diagnostics_and_all_native_clients(self):
        self.populate()
        original = list(self.rows)
        for stage, last in [('R40', self.trials['R40/D3/C']),
                            ('R41', next(r for r in original if r['version'] == 'Codex'
                                         and r['kind'] == 'control'))]:
            graders = next(r for r in original if r['stage'] == stage and r['task'] == 'graders')
            self.rows = [r for r in original if r != graders]
            self.rows.insert(self.rows.index(last), graders)
            self.flush()
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, 'before (validation|final) graders'):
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

    def test_trial_checks_measured_identity_not_just_the_manifest_digest(self):
        self.populate()
        for key in ('R34/D1/A', 'R39/D1/B', 'R41/T1/Pi'):
            row = self.trials[key]
            original = self.read(row)
            for change in (dict(arch='aarch64'), dict(entry='mu run'), dict(binary_sha256=digest('Arelease')),
                           dict(driver_build_sha256=digest('different')), dict(binary_sha256=None)):
                self.replace(row, dict(original, **change))
                with self.subTest(position=key, change=change), self.assertRaises(ValueError):
                    goal.verify(self.root)
            self.replace(row, original)

    def test_transport_checks_launch_before_crediting_a_control(self):
        self.populate()
        m = self.manifest
        for version in ('F', 'Pi', 'Codex'):
            group = 'R41/'+version+'/linux'
            payload = control('transport', m, 'linux', version)
            for change in (dict(arch='aarch64'), dict(entry='mu run'), dict(binary_sha256=digest('wrong')),
                           dict(driver_build_sha256=digest('other'))):
                with self.subTest(version=version, change=change), self.assertRaises(ValueError):
                    goal.check_control(m, group, 'transport', dict(payload, **change))
            identity = m['versions'][version]
            for field in ('arch', 'entry', 'binary_sha256', 'driver_build_sha256'):
                saved = identity[field]
                identity[field] = None
                with self.subTest(version=version, field=field), self.assertRaises(ValueError):
                    goal.check_control(m, group, 'transport', control('transport', m, 'linux', version))
                identity[field] = saved

    def test_frozen_baseline_requires_the_experiment_build(self):
        self.populate()
        m = self.manifest
        a = m['versions']['A']
        for field, changed in (('arch', 'aarch64'), ('arch', None), ('entry', 'probe'), ('entry', None),
                               ('driver_build_sha256', None), ('binary_sha256', None), ('release', None),
                               ('binary_sha256', a['release']['binary_sha256'])):
            before, a[field] = a[field], changed
            m['plan_sha256'] = goal.plan_digest(m)
            with self.subTest(field=field, value=changed), self.assertRaises(ValueError):
                goal.registration(m, [])
            a[field] = before
        m['plan_sha256'] = None
        a.update(binary_sha256=None, driver_build_sha256=None, arch=None, entry=None)
        missing = []
        goal.registration(m, missing)
        self.assertTrue({'A/arch', 'A/entry', 'A/binary_sha256', 'A/driver_build_sha256'} <= set(missing))
        goal.check_control(m, 'R34/A/linux', 'release', control('release', m, 'linux', 'A'))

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

    def test_integrated_reports_require_all_four_sources(self):
        self.populate()
        row = next(r for r in self.rows if r['stage']=='R35')
        proof = self.read(row)
        proof['related_sha256'].pop('b-matrix.json')
        self.replace(row, proof)
        with self.assertRaises(ValueError):
            goal.verify(self.root)

    def test_rehashed_source_still_requires_consistent_facts(self):
        self.populate()
        rows = [r for r in self.rows if r['stage'] in ('R35','R36','R37','R38')]
        for source, mutation in [
                ('b-matrix.json', lambda o:o.update(commit=digest('wrong')[:40])),
                ('b-matrix.json', lambda o:o['platforms']['linux']['details']['release'].update(binary_sha256=digest('wrong'))),
                ('b-entries.json', lambda o:o['cases'].pop('darwin-run-cancel')),
                ('b-entries.json', lambda o:o['cases'].pop('linux-tui-budget')),
                ('b-entries.json', lambda o:o['cases']['darwin-tui-build'].update(prompts=['start'])),
                ('b-entries.json', lambda o:o['cases']['linux-tui-crash'].update(exit=0)),
                ('b-entries.json', lambda o:o['cases']['linux-run-clean']['cleanup'].update(empty=False)),
                ('b-entries.json', lambda o:o['cases']['linux-run-build']['cleanup'].update(cpu_usec=0)),
                ('b-entries.json', lambda o:o['cases']['linux-run-build'].update(rebuilt_sha256=digest('wrong'))),
                ('b-entries.json', lambda o:o['cases']['darwin-run-mixed'].update(patch_sha256=digest('wrong'))),
                ('independent.json', lambda o:o['inputs']['fixed'].update(input_sha256=digest('changed'))),
                ('independent.json', lambda o:o['isolated_ctest'].update(passed=['other'])),
                ('independent.json', lambda o:o['cases']['clean'].update(mu_sha256=digest('Abinary'))),
                ('b-guest-suites.json', lambda o:o['suites']['supervisor'].update(populated=1))]:
            path = self.root/'evidence'/source
            saved = path.read_text()
            updated = json.loads(saved)
            mutation(updated)
            def repoint(body):
                path.write_text(body)
                for row in rows:
                    receipt = self.read(row)
                    receipt['related_sha256'][source] = digest(body)
                    if source == 'b-entries.json':
                        for item in receipt['details'].values():
                            item['log_sha256'] = digest(body)
                    self.replace(row, receipt)
            repoint(encode(updated))
            with self.subTest(source=source), self.assertRaises(ValueError):
                goal.verify(self.root)
            repoint(saved)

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
