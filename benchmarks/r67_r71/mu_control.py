"""One R71 μ control round. Only the fixed toy job may reach the local guest."""
from base64 import b64decode
import json

from verify_goal import canonical, fingerprint, integer, sha
from r68 import trace
from . import calibration, cases, local_platform, local_products, trial_demo, trial_runner, verify_plan
from .trial_runner import require

# Independent pins for cases_demo.example with calibration.SYNTHETIC_DEPS.
INITIAL = '71b58e6d81479fcde7a358a0b6364efa18f68492d188c0c13c35dd3ba25c8714'
FINAL = 'a220cf9467a0dde37c7f22584b03d65fa76f8cf637c61444ac4882ba7df7ca20'
VERIFIER = 'a67be345200fa5156b817afac1acd5b8275b47400748e66fc815594a660b14f6'
SCENARIOS = ('repair', 'deny', 'budget')


def _config(scenario):
    from .record import policy
    config = verify_plan.launch_config('mu run', policy({}))
    if scenario == 'budget':
        config['requests'] = 1
    return config


def _launch(row, scenario, version, launcher):
    from .screening_runner import SYNTHETIC
    workspace = row['workspace_sha256']
    fingerprint(workspace)
    config = _config(scenario)
    manifest = version['source_sha256']
    channel = cases._digest([workspace, manifest, config, launcher])
    expected = dict(workspace_sha256=workspace, channel_sha256=channel, manifest_sha256=manifest,
                    binary_sha256=version['binary_sha256'], product_sha256=version['product_sha256'],
                    config=config, case_sha256=SYNTHETIC, input_sha256=INITIAL, deps_sha256=calibration.SYNTHETIC_DEPS,
                    prompt_sha256=sha(trial_demo.TASK.encode()))
    require(canonical(row) == canonical(expected))
    return workspace, channel


class _Control(trial_demo.Control):
    def __init__(self, job, scenario, version, launcher, current):
        super().__init__(job)
        self.scenario, self.version, self.launcher = scenario, version, launcher
        self.current, self.wire = current, []

    def admit(self, raw):
        require(self.current() is not False)
        _launch(json.loads(raw), self.scenario, self.version, self.launcher)
        return super().admit(raw)

    def exchange(self, seq, body):
        require(self.current() is not False and self.launch and seq == self.step+1 <= self.job['requests'])
        if self.scenario == 'deny' and seq == 2:
            # A refusal is plain text, not the JSON check report consumed by Control.
            last = json.loads(body)['messages'][-1]
            require(self.votes == 1 and last['role'] == 'tool' and last['tool_call_id'] == 'call1'
                    and json.loads(last['content']) == dict(status='denied', output='permission denied'))
            self.step = seq
            message = dict(role='assistant', content='denied')
            reply = cases._encode(dict(id='end', choices=[dict(index=0, message=message, finish_reason='stop')]))
        else:
            status, reply = super().exchange(seq, body)
            require(status == 200)
        self.wire.append((sha(body), sha(reply)))
        return 200, reply

    def authorize(self, item, digest):
        require(self.current() is not False and self.votes < (3 if self.scenario == 'repair' else 1))
        step, tool = ((1, 'bash'), (3, 'apply_edits'), (4, 'bash'))[self.votes]
        require((self.step, item['tool']) == (step, tool) and super().authorize(item, digest))
        return self.scenario != 'deny'

    def export(self, patch):
        require(self.current() is not False and self.scenario == 'repair' and self.step == 5 and self.votes == 3)
        return super().export(patch)


def _check(row, scenario, version, launcher):
    require(set(row) == {'launch', 'exit', 'trace', 'delivery', 'grade'})
    launch, captured = row['launch'], row['trace']
    pair = _launch(launch, scenario, version, launcher)
    report = trace.analyze(captured)
    turns = captured['turns']
    budget, repair = scenario == 'budget', scenario == 'repair'
    require(captured['run'] == 1 and captured['parent'] == 0 and captured['review'] == {}
            and captured['task_sha256'] == launch['case_sha256'] and captured['initial_sha256'] == INITIAL
            and captured['prompt_sha256'] == launch['prompt_sha256']
            and captured['completed'] is not budget and integer(row['exit']) == int(budget))
    expected = [('command', True, 'checked', 'error', 1, INITIAL, INITIAL)]
    if repair:
        expected += [('read', None, 'read', 'ok', None, None, None),
                     ('edit', True, 'effect', 'ok', None, INITIAL, FINAL),
                     ('command', True, 'effect', 'ok', 0, FINAL, FINAL)]
    elif not budget:
        expected = [('command', False, None, 'denied', None, INITIAL, None)]
    require(len(turns) == report['requests'] == len(expected)+int(not budget)
            and all(t['reply_sha256'] for t in turns))
    for n, (turn, facts) in enumerate(zip(turns, expected), 1):
        call, = turn['calls']
        observed = [call[k] for k in ('category', 'approved', 'operation', 'status', 'exit_code',
                                       'before_sha256', 'after_sha256')]
        require(canonical(observed) == canonical(facts) and call['tool_id'] == sha(f'call{n}'.encode())
                and call['shown_request'] == (None if budget else turn['model']+2)
                and call['rejection'] == ('denied' if scenario == 'deny' else None))
        if scenario == 'deny':
            require(call['output_sha256'] == sha(b'permission denied'))
    delivery = row['delivery']
    final = FINAL if repair else INITIAL
    require(report['final_sha256'] == delivery['final_sha256'] == final
            and set(delivery) == {'final_sha256', 'patch_sha256', 'reconstructed_sha256', 'approved_ns', 'delivered_ns'})
    if repair:
        patch = delivery['patch_sha256']
        fingerprint(patch)
        require(delivery['reconstructed_sha256'] == final
                and turns[-1]['reply_ns'] < integer(delivery['approved_ns']) < integer(delivery['delivered_ns'])
                and canonical(row['grade']) == canonical(dict(independent=True, input_sha256=INITIAL,
                    verifier_sha256=VERIFIER, patch_sha256=patch, reconstructed_sha256=FINAL, within_scope=True,
                    user_preserved=True, target_passed=1, preserved_passed=1, error=None)))
    else:
        require(row['grade'] is None and all(v is None for k, v in delivery.items() if k != 'final_sha256'))
    return pair


def replay(data, version):
    """Check the redacted evidence and return six boot bindings for cross-round deduplication."""
    try:
        require(set(data) == {'version_sha256', 'launcher_sha256', 'trials'}
                and data['version_sha256'] == verify_plan.version_id(version, 'F')
                and type(data['trials']) is list and len(data['trials']) == len(SCENARIOS))
        fingerprint(data['launcher_sha256'])
        pins = tuple(pin for row, name in zip(data['trials'], SCENARIOS, strict=True)
                     for pin in _check(row, name, version, data['launcher_sha256']))
        require(len(set(pins)) == 6)
        return pins
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, RecursionError):
        raise ValueError('inconsistent R71 mu control') from None


def run(deployment, control, version, *, current):
    """Use three fresh local tasks and one independent grader. current() must raise or return False on revocation."""
    from .screening_runner import SYNTHETIC
    require(deployment.local is not None and current() is not False and sha(control) == SYNTHETIC)
    identity = verify_plan.version_id(version, 'F')
    measured = local_platform.executor(deployment, product_commit=version['commit'])
    require(measured['manifest_sha256'] == version['source_sha256']
            and measured['executor_sha256'] == version['executor_sha256']
            and cases._digest(_config('repair')) == version['config_sha256'])
    source = trial_runner.sources(False, commit=version['commit'])
    require(cases._digest(trial_runner.inventory(source)) == version['source_sha256'])
    launcher = sha(source['app/runtime/check_launch.py'][1])
    installed = local_products.load(deployment, version)
    job = trial_demo.payload(control)
    data = dict(version_sha256=identity, launcher_sha256=launcher, trials=[])
    for name in SCENARIOS:
        raw = cases._encode(dict(json.loads(job), requests=1)) if name == 'budget' else job
        session = _Control(raw, name, version, launcher, current)
        require(current() is not False)
        result = trial_runner.trial(deployment.client, raw, session, local=deployment.local,
                                    installed=installed, product=version)
        delivery = result['delivery'].copy()
        patch = delivery.pop('patch')
        require(session.launch == result['launch'] and session.exported == delivery['patch_sha256']
                and session.votes == (3 if name == 'repair' else 1)
                and session.wire == [(t['input_sha256'], t['reply_sha256']) for t in result['trace']['turns']])
        row = dict(launch=session.launch, exit=result['exit'], trace=result['trace'], delivery=delivery, grade=None)
        if name == 'repair':
            require(sha(b64decode(patch, validate=True)) == session.exported and current() is not False)
            judged = trial_runner.grade(deployment.client, control, result, local=deployment.local,
                                        expected_manifest=measured['grader'])
            fact, = judged['changes']
            require(judged['review_complete'] is True and judged['delivery'] == delivery
                    and fact['effective'] is True and fact['request'] == 6 and fact['after_sha256'] == FINAL)
            row['grade'] = judged['grade']
        else:
            require(result['changes'] == [] and patch is None)
        _check(row, name, version, launcher)
        data['trials'].append(row)
    require(current() is not False)
    replay(data, version)
    return data
