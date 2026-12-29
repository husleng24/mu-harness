"""Only in-memory synthetic native records and throwaway verifier folders."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verify_goal import canonical, meter_digest, object_digest as digest, parse, sha
from . import cases, native_record as api, record, service, trial_record, verify
from .test_trace_review import data


def _version(client):
    pin = dict(entry=client, release=api.RELEASE[client], source_sha256=digest('source'),
               binary_sha256=digest(client), adapter_sha256=digest('adapter'), config_sha256=digest('config'))
    if client == 'pi':
        pin['node_sha256'] = digest('node')
    pin['executor_sha256'] = cases._digest([digest('manifest'), pin['adapter_sha256']])
    return pin


def _scenario(client, cal, steps, *, completed=True, export=True):
    result, judged, _ = data(steps, completed=completed, export=export)
    initial = cal['input_sha256']
    launch = result['launch']
    config = dict(entry=client, model='deepseek-flash', effort='high', requests=70, max_tokens=10, timeout_ms=120000)
    version = _version(client)
    launch.update(case_sha256=cal['case_sha256'], input_sha256=initial, manifest_sha256=digest('manifest'),
                  binary_sha256=version['binary_sha256'], product_sha256=version['binary_sha256'],
                  config=config, version=version, workspace_sha256=digest([cal['case_sha256'], client]))
    launch['channel_sha256'] = cases._digest([launch['workspace_sha256'], digest('manifest'), config, version])
    if result['changes']:
        result['changes'][0]['before_sha256'] = initial
    else:
        result['delivery']['final_sha256'] = judged['delivery']['final_sha256'] = judged['final_sha256'] = initial
    for k in ('input_sha256', 'verifier_sha256'):
        judged['grade'][k] = judged['pins'][k] = cal[k]
    for metric in ('target', 'preserved'):
        key = metric+'_total'
        judged['pins'][key] = cal[key]
        for row in judged['changes']+[judged['grade']]:
            if row[metric+'_passed']:
                row[metric+'_passed'] = cal[key]
    judged['attempt_sha256'] = cases._digest({k: result[k] for k in ('changes', 'delivery')})
    models, votes, actions, obs, labels = [], [], [], [], {}
    order, before = 0, initial
    protocol = 'chat' if client == 'pi' else 'responses'
    for i in range(1, len(steps)+2):
        models.append(dict(id=str(i), request=2*i-1, client_sha256=digest(i), protocol=protocol,
                           upstream_sha256=digest(['req', i]), reply_sha256=digest(['reply', i]), wire_sha256=digest(i)))
    for i, step in enumerate(steps, 1):
        # 'same' is an explicit refusal. It does not change the snapshot.
        request = 2*i
        status = int(step == 'failure') if step in ('failure', 'test', 'unrelated') else None
        mode = 'deny' if step == 'same' else 'execute' if status is not None else 'write'
        name = ('write' if client == 'pi' else 'apply_patch') if mode == 'write' else (
            'bash' if client == 'pi' else 'exec_command')
        args = dict(command='check') if client == 'pi' else dict(cmd='check')
        if mode == 'write':
            args = (dict(path='value', content='private修改') if client == 'pi' else
                    dict(input='*** Begin Patch\n*** Update File: value\n@@\n-initial\n+private修改\n*** End Patch\n'))
        output = 'private output '+str(i)
        obs.append(dict(request=request, tool=name, arguments=cases._encode(args).decode(), output=output))
        arguments = sha(args['input'].encode()) if name == 'apply_patch' else digest(args)
        vote = dict(request=request, model=request-1, action=1, name=name, mode=mode, call_sha256=digest(i),
                    callback_sha256=digest(['callback', i]), before_sha256=before, arguments_sha256=arguments,
                    proposed_sha256=arguments, observed_sha256=digest(output))
        votes.append(vote)
        a = dict(turn=i, name='Bash' if name == 'exec_command' else name, mode=mode,
                 callback_sha256=vote['callback_sha256'])
        if mode != 'deny':
            order += 1
            a['before_sha256'] = before
            if mode == 'write':
                before = next(r['after_sha256'] for r in result['changes'] if r['request'] == request)
            a['after_sha256'] = before
            if client == 'codex':
                a.update(order=order, post_sha256=digest(['post', i]))
        if client == 'pi':
            a.update(operations=dict(write=['writeFile'], execute=['exec'], deny=[])[mode],
                     error=bool(status) or mode == 'deny', observed_sha256=digest(output))
        if status is not None:
            a.update(status=status, bytes=len(output), output_sha256=sha(output.encode()))
            labels[request] = dict(observation_sha256=digest(output), proof_sha256=digest(['proof', i]),
                                   facts=[] if step == 'unrelated' else [step])
        actions.append([a.get(k) for k in api._FIELDS[client]])
    result['trace'] = dict(schema='mu-native-1', client=client, models=models, votes=votes, actions=actions,
                           fields=list(api._FIELDS[client]), counts=[len(models), order, len(actions)-order],
                           blocked=False, unobserved=0, completed=completed, task_sha256=cal['case_sha256'],
                           prompt_sha256=launch['prompt_sha256'], initial_sha256=initial, final_sha256=before)
    result['observations'] = obs
    return result, judged, labels


def _bind(events, models, name):
    for seq, (event, model) in enumerate(zip(events, models, strict=True), 1):
        event.update(id=name+'-req'+str(seq), protocol=model['protocol'], model_identity='version',
                     body_sha256=model['upstream_sha256'], reply_sha256=model['reply_sha256'])


def public_example(fixture, row):
    """Shared synthetic trial for the existing full 60-position public replay."""
    steps = ['same', 'fixed'] + (['test'] if row['success'] else [])
    cal = dict(case_sha256=row['case_sha256'], input_sha256=row['initial_sha256'],
               verifier_sha256=row['grade']['verifier_sha256'], target_total=3, preserved_total=7)
    client = row['entry']
    result, judged, labels = _scenario(client, cal, steps, export=row['success'])
    launch, raw = result['launch'], result['trace']
    _bind(row['meter'], raw['models'], row['id'])
    review = dict(relevance=[dict(request=k, observation_sha256=v['observation_sha256'],
                                  proof_sha256=v['proof_sha256'], kinds=v['facts']) for k, v in labels.items()],
                  delivery=api.trace_review._delivery(result, judged),
                  contributions=dict(target_total=3, preserved_total=7, rows=judged['changes']))
    raw['review'] = review
    approved = row['success']
    row.update(channel_sha256=launch['channel_sha256'], prompt_sha256=launch['prompt_sha256'], request_limit=70,
               meter_sha256=meter_digest(row['meter']), product_sha256=fixture.versions[row['position'].split('/')[1]]['binary_sha256'],
               trace_sha256=fixture.write(row['id']+'-trace.json', raw))
    trial_record._outcome(row, api.analyze(raw), judged, 'L1')
    assert row['success'] == approved


class NativeRecord(unittest.TestCase):
    def _setup(self, arm):
        from .test_verify import Fixture
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.f = f = Fixture(self.root)
        self.pos, self.client = 'T01/'+arm, arm.lower()
        f.versions[arm] = _version(self.client)
        self.protocol = 'chat' if arm == 'Pi' else 'responses'
        f.advance(self.pos)
        probe = dict(id='protocol-01', commit='a'*40, command='example', exit=0,
                     passed=['protocol'], payload='synthetic', task_inputs=False, log_sha256=f.write('protocol-01.log', 'ok'))
        f.cost(probe, 1)
        self.probe = 'protocol-01-1-req1'
        probe['meter'][0].update(id=self.probe, protocol=self.protocol, model_identity='version',
                                 body_sha256=sha(service.probe(self.protocol, f.m['policy'])), reply_sha256=digest('ok'))
        probe['meter_sha256'] = meter_digest(probe['meter'])
        f.record(probe)
        f.save()
        self.audit = verify._audit(self.root)

    def _args(self, steps=('failure', 'fixed', 'test'), **options):
        result, judged, relevance = _scenario(self.client, self.audit.calibrations['T01'], steps, **options)
        launch, raw = result['launch'], result['trace']
        placeholder = dict(id=self.pos.replace('/', '-')+'-1')
        self.f.cost(placeholder, len(raw['models']))
        events = placeholder['meter']
        _bind(events, raw['models'], placeholder['id'])
        identity = dict(protocol=self.protocol, model=self.f.m['policy']['model'], effort='high',
                        service_request=self.probe, model_identity='version', reply_sha256=events[-1]['reply_sha256'])
        proof = dict(confirmed=True, identity=identity, started_ms=self.f.now, ended_ms=self.f.now+40,
                     closure_sha256=digest('closed'), executor_sha256=launch['version']['executor_sha256'],
                     bundle_sha256=judged['bundle_sha256'], product_sha256=launch['product_sha256'],
                     prompt_sha256=launch['prompt_sha256'], launch_sha256=cases._digest(launch),
                     interventions=0, terminal='completed' if raw['completed'] else 'failed')
        return dict(events=events, result=result, judged=judged, relevance=relevance, proof=proof)

    def _publish(self, **args):
        original = deepcopy(args)
        book = deepcopy(self.audit.book)
        with patch.object(Path, 'open', side_effect=AssertionError('no I/O in build')):
            pin, files = api.build(self.audit, self.pos, 1, **args)
        self.assertEqual(original, args)
        self.assertEqual(book, self.audit.book)
        for raw in files.values():
            self.assertNotIn(b'private', raw)
            self.assertNotIn(b'VkFMVUU', raw)
        record.append(self.root, pin, files)
        summary = verify.verify(self.root)['summary']
        self.assertEqual(summary['valid'], len(self.audit.scores)+1)
        self.assertEqual(summary['attempts'][-1]['position'], self.pos)
        return parse(files[pin['id']+'.json'])

    def test_both_native_clients(self):
        for arm in ('Pi', 'Codex'):
            with self.subTest(arm=arm):
                self._setup(arm)
                args = self._args()
                items = api.observations(args['result'])
                self.assertEqual([x['request'] for x in items], [2, 6])
                self.assertEqual([x['exit_code'] for x in items], [1, 0])
                row = self._publish(**args)
                self.assertTrue(row['success'])
                self.assertNotIn('store', row)
                self.assertEqual((row['first_change'], row['first_effective'], row['retest']['action']), (4, 4, 6))
                self.assertEqual(len(row['receipts']), 2)

    def test_observation_format_from_real_session_adapters(self):
        from . import test_native
        for client, job in [('pi', test_native.pi_job), ('codex', test_native.codex_job)]:
            fixture = test_native.Native()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            raw = {}
            original = test_native.trial.Recorder.finish

            def capture(recorder, session, report):
                original(recorder, session, report)
                raw.update(deepcopy(report))

            with patch.object(test_native.trial.Recorder, 'finish', capture):
                fixture.repair(client, 'a')
            change, = fixture.console.changes.rows
            raw.update(schema='mu-native-1', client=client, completed=True, fields=list(job.FIELDS),
                       task_sha256=digest('task'), prompt_sha256=digest('prompt'),
                       initial_sha256=change['before_sha256'], final_sha256=change['after_sha256'])
            launch = dict(version=dict(entry=client), case_sha256=raw['task_sha256'],
                          prompt_sha256=raw['prompt_sha256'], input_sha256=raw['initial_sha256'])
            result = dict(launch=launch, trace=raw, exit=raw.pop('returncode'),
                          changes=[change], observations=fixture.console.observations)
            items = api.observations(result)
            self.assertEqual([r['exit_code'] for r in items], [9, 0])
            self.assertIn('VERIFIED', items[1]['output'])

    def test_legitimate_negatives(self):
        for arm, steps, options in (
                ('Pi', [], {}), ('Codex', ['same'], {}), ('Pi', ['fixed', 'unrelated'], {}),
                ('Codex', ['fixed', 'test', 'fixed'], {}), ('Pi', ['syntax'], {}),
                ('Codex', ['fixed', 'test'], dict(export=False)), ('Pi', ['fixed', 'test'], dict(completed=False))):
            with self.subTest(arm=arm, steps=steps):
                self._setup(arm)
                row = self._publish(**self._args(steps, **options))
                self.assertFalse(row['success'])
                if steps and steps[-1] in ('fixed', 'unrelated'):
                    self.assertFalse(row['retested'])

    def test_later_relevant_failure_invalidates_retest(self):
        for arm in ('Pi', 'Codex'):
            self._setup(arm)
            row = self._publish(**self._args(['fixed', 'test', 'failure']))
            self.assertFalse(row['retested'] or row['success'])
            self.assertIsNone(row['retest'])
            self._setup(arm)
            row = self._publish(**self._args(['fixed', 'test', 'failure', 'test']))
            self.assertTrue(row['success'])
            self.assertEqual(row['retest']['action'], 8)

    def test_check_all_decisions_including_denials(self):
        for arm in ('Pi', 'Codex'):
            self._setup(arm)
            result = self._args(['same', 'fixed', 'test'])['result']
            actions = []
            for vote, obs in zip(result['trace']['votes'], result['observations'], strict=True):
                item = dict(request=vote['request'], model=vote['model'], action=vote['action'],
                            tool=vote['name'], args=parse(obs['arguments']))
                actions.append(dict(item=item, revision_sha256=vote['before_sha256'], allowed=vote['mode'] != 'deny'))
            self.assertTrue(api.check_votes(result, actions))
            for mutate in (lambda a: a[0].update(allowed=True), lambda a: a[1]['item'].update(args={}),
                           lambda a: a[2].update(revision_sha256=digest('stale')), lambda a: a.reverse(),
                           lambda a: a[0]['item'].update(model=2), lambda a: a.pop()):
                changed = deepcopy(actions)
                mutate(changed)
                self.assertRaises(ValueError, api.check_votes, result, changed)

    def test_codex_parallel_checks_follow_execution_order(self):
        self._setup('Codex')
        args = self._args(['fixed', 'test', 'failure'])
        result, labels = args['result'], args['relevance']
        raw = result['trace']
        raw['models'].pop(2)
        raw['models'][-1].update(id='3', request=6)
        raw['counts'][0] = 3
        raw['votes'][2].update(model=3, request=5, action=2)
        raw['actions'][2][0] = 2
        raw['actions'][1][4], raw['actions'][2][4] = 3, 2
        result['observations'][2]['request'] = 5
        labels[5] = labels.pop(6)
        args['events'].pop(2)
        _bind(args['events'], raw['models'], 'T01-Codex-1')
        self.assertTrue(self._publish(**args)['success'])

    def test_confirmed_budget_exhaustion_and_missing_feedback(self):
        self._setup('Pi')
        args = self._args(['same'], completed=False)
        result, judged = args['result'], args['judged']
        raw = result['trace']
        raw['models'].pop()
        raw['counts'][0] = 1
        raw.update(blocked=True, unobserved=1)
        del raw['votes'][0]['observed_sha256']
        result['observations'].clear()
        self.assertEqual(api.observations(result), [])
        raw['review'] = dict(relevance=[], contributions=dict(target_total=3, preserved_total=7, rows=[]),
                             delivery=api.trace_review._delivery(result, judged))
        row = dict(entry='pi', terminal='budget', request_limit=1, prompt_sha256=raw['prompt_sha256'])
        self.assertFalse(api.replay(row, raw)['completed'])
        for change in (dict(request_limit=2), dict(terminal='failed')):
            self.assertRaises(ValueError, api.replay, dict(row, **change), raw)
        raw['completed'] = True
        self.assertRaises(ValueError, api.replay, row, raw)

    def test_reject_mismatch(self):
        for arm in ('Pi', 'Codex'):
            self._setup(arm)
            args = self._args()
            for index, mutate in enumerate((
                    lambda a: a['relevance'].clear(),
                    lambda a: a['result']['observations'][1].update(arguments='{}'),
                    lambda a: a['result']['observations'][0].update(output='wrong'),
                    lambda a: a['result']['trace']['votes'][1].update(action=2),
                    lambda a: a['result']['trace']['votes'][0].update(model=3),
                    lambda a: a['result']['trace']['votes'][0].update(mode='deny'),
                    lambda a: a['result']['trace']['votes'][0].update(extra='private'),
                    lambda a: a['result']['trace']['actions'][1].__setitem__(1, digest('wrong')),
                    lambda a: a['result']['trace']['models'][0].update(upstream_sha256=digest('other')),
                    lambda a: a['result']['trace']['models'][0].update(protocol='invalid'),
                    lambda a: a['result']['trace'].update(counts=[4, 2, 1]),
                    lambda a: a['result']['trace'].update(unobserved=1),
                    lambda a: a['result']['trace'].update(blocked=True),
                    lambda a: a['proof'].update(product_sha256=digest('bad')),
                    lambda a: a['proof'].update(executor_sha256=digest('bad')),
                    lambda a: a['proof']['identity'].update(service_request='missing'),
                    lambda a: a['events'][1].update(body_sha256=digest('stale')),
                    lambda a: a['judged']['changes'][0].update(effective=False),
                    lambda a: a['judged'].update(attempt_sha256=digest('other')),
                    lambda a: a['judged']['grade'].update(extra='private'))):
                with self.subTest(arm=arm, index=index):
                    copy = deepcopy(args)
                    mutate(copy)
                    self.assertRaises(ValueError, api.build, self.audit, self.pos, 1, **copy)

    def test_replay_rejects_tampered_binding(self):
        self._setup('Codex')
        row = self._publish(**self._args())
        path = self.root/'evidence'/(row['id']+'-trace.json')
        original = parse(path.read_bytes())
        for mutate in (lambda t: t['models'][0].update(reply_sha256=digest('other')),
                       lambda t: t['votes'][2].update(before_sha256=digest('stale')),
                       lambda t: t['review']['delivery'].update(proof_sha256=digest('other')),
                       lambda t: t['review']['relevance'].clear(),
                       lambda t: t['actions'][1].__setitem__(4, 1)):
            changed = deepcopy(original)
            mutate(changed)
            path.write_text(canonical(changed))
            row['trace_sha256'] = sha(path.read_bytes())
            pin = dict(id=row['id'], sha256=self.f.write(row['id']+'.json', row))
            (self.root/'results.jsonl').write_bytes(self.audit.records+canonical(pin).encode()+b'\n')
            self.assertRaises(ValueError, verify.verify, self.root)
