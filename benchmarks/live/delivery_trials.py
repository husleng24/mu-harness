"""One credential-free control pair and at most one live synthetic task per disposable VM."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'harbor')]
import long_trials
import report
import runner
import smoke
from check_delivery import checkout, file_evidence
from check_environment import COMMIT_ENV, PROJECTS, RELEASE, assess_repository, test_outcome
from check_long import MODEL, reply
from preflight import synthetic
from release import bind_executable, check_result, delivered, instruction

REF = 'refs/heads/bench/agent-meter-02'
REQUESTS, PEAK = 32, 1
CLIENT = 'mu-checkpoint'
RESULTS = Path('results')
INPUTS = json.loads((HERE / 'delivery-inputs.json').read_text())


def plan():
    jobs = smoke.plan('delivery')
    if len(jobs) != 3 or set(PROJECTS) != {j['task'] for j in jobs} or set(PROJECTS) != runner.DEEP_SWE.keys():
        raise ValueError('unexpected release fixtures')
    return [dict(job, client=arm) for i, job in enumerate(jobs)
            for arm in (('informed', 'plain') if i % 2 else ('plain', 'informed'))]


def checksum(task):
    project = PROJECTS[task]
    fixture = [task, smoke.TASKS[task][1], project, RELEASE, 'pending\n', instruction(project, [])]
    return hashlib.sha256(json.dumps(fixture, separators=(',', ':')).encode()).hexdigest()


def prepare(task, pull):
    # Only the Ubuntu 24.04 image setup needs TOML. Offline replay also runs on Python 3.10.
    import tomllib

    # Check out only the image descriptor. No upstream instructions, solutions or grader.
    if hashlib.sha256(Path('build/mu-worker').read_bytes()).hexdigest() != INPUTS['worker']:
        raise ValueError('unexpected worker build')
    path = Path('upstream/tasks', task, 'task.toml')
    if subprocess.check_output(['git', '-C', 'upstream', 'rev-parse', 'HEAD'], text=True).strip() != smoke.DEEP[1]:
        raise ValueError('wrong descriptor revision')
    descriptor = tomllib.loads(path.read_text())
    tag = descriptor['environment']['docker_image']
    if pull:
        smoke.pull_image(tag)
    image = 'sha256:' + smoke.TASKS[task][1]
    actual = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', tag], text=True)
    if actual.strip() != image:
        raise ValueError('changed project image')
    return image, descriptor['metadata']['base_commit_hash']


def checkout_info(run, revision, program):
    base = run('git', 'rev-parse', 'HEAD').decode().strip()
    if (not re.fullmatch('[0-9a-f]{40}', base)
            or run('git', 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}') != (base + '\n').encode()
            or run('git', 'status', '--porcelain=v1', '-z', '--untracked-files=all')):
        raise ValueError('wrong parent or dirty checkout')
    search, home = run('/bin/sh', '-ec', 'printf "%s\\n" "$PATH" "$HOME"').decode().splitlines()
    if not home.startswith('/') or not search:
        raise ValueError('missing image defaults')
    return base, ['env', 'PATH=' + search, 'HOME=' + home], bind_executable(run, program, search)


def add_files(run, files):
    for name, contents in files.items():
        run('sh', '-ec', 'test ! -e "$1" && test ! -L "$1" && cat > "$1"', 'seed', name, data=contents.encode())


def seed(run, revision, project):
    test, source, argv = project
    setup = checkout_info(run, revision, argv[0])
    add_files(run, {test: source, RELEASE: 'pending\n'})
    return setup


def control(project, tools):
    """Exercise the real tool path and both test outcomes without any service calls."""
    test, _, argv = project

    def process(command):
        return 'run_process', dict(cwd='.', argv=command)

    check = process(tools + argv)
    actions = [process(['git', 'checkout', '-qb', 'mu-check']), check,
               ('edit_file', dict(path=RELEASE, old_text='pending', new_text='ready')), check,
               process(['git', 'add', '--', test, RELEASE]),
               process(COMMIT_ENV + ['git', 'commit', '-qm', 'Verify release']), None]

    def send(payload):
        messages = json.loads(payload)['messages']
        turn = sum(m['role'] == 'tool' for m in messages)
        if turn in (2, 4):
            output = json.loads(messages[-1]['content'])['output']
            if test_outcome(json.loads(output)) != ('failed' if turn == 2 else 'passed'):
                raise ValueError('missing expected fixture feedback')
        elif turn and json.loads(messages[-1]['content'])['status'] != 'ok':
            raise ValueError('failed fixture setup or commit')
        return control_reply(turn, actions[turn])

    return send


def control_reply(turn, action):
    body = json.loads(reply(turn, action))
    body['choices'][0]['message']['reasoning_content'] = 'Check the result.'
    body.update(model='deepseek-flash', usage=dict(prompt_tokens=10, completion_tokens=5,
                prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=10, total_tokens=15))
    return 200, json.dumps(body).encode()


def require_prompt(packet, prompt):
    messages = packet['messages']
    if ([m['role'] for m in messages] != ['system', 'user']
            or json.loads(messages[1]['content']) != dict(task=prompt, workspace_rules=None)):
        raise ValueError('unexpected initial task or workspace rules')


def drive(container, prompt, meter, verify):
    command = ['docker', 'exec', '-i', container, '/tmp/worker', '--isolated-harbor',
               MODEL, runner.LONG[CLIENT], prompt]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            request = 1
            while True:
                line = child.stdout.readline(runner.LIMIT + 1)
                if not line.endswith(b'\n'):
                    raise ValueError('missing or oversized worker packet')
                packet = json.loads(line)
                if 'dispatches' in packet:
                    if child.wait(timeout=10) != int(runner.mu_stop(packet) != 'complete'):
                        raise ValueError('inconsistent worker exit')
                    return dict(packet, stop=runner.mu_stop(packet), error=None)
                if not meter.events:
                    require_prompt(packet, prompt)
                else:
                    calls = meter.events[-1]['tools']
                    verify(packet['messages'], request, calls)
                    request += 1 + len(calls)
                response = meter.request(packet)
                if response is None:
                    # No new response or action after the transport closes.
                    stop = 'request_budget' if meter.stop == 'budget' else meter.stop
                    return dict(stop=stop, error=None if stop in ('cost_budget', 'request_budget') else stop)
                child.stdin.write(response + b'\n')
                child.stdin.flush()
        finally:
            if child.poll() is None:
                child.kill()


def standalone_outcome(row, turn):
    """Map a one-based turn to the committed observation after any earlier batches."""
    if len(row['events'][turn - 1]['tools']) != 1:
        raise ValueError('expected a single action')
    offset = sum(len(event['tools']) for event in row['events'][:turn - 1])
    return row['outcomes'][offset]


def valid_state(state):
    # Reject stray columns before the report combines these facts with the
    # independent ledger. Strings such as "false" would be truthy in Python.
    return (isinstance(state, dict) and state.keys() == {'correct', 'submitted', 'clean', 'same_head', 'config_unchanged'}
            and all(type(value) is bool for value in state.values()))


def score(row):
    """A successful checkout alone cannot redeem an invalid trace or a stopped transport."""
    state = row['state']
    if not valid_state(state) or row.get('reward') is not None and type(row['reward']) is not int:
        raise ValueError('invalid repository facts or score')
    if row['error']:
        return None
    if row['stop'] in ('request_budget', 'cost_budget'):
        return 0
    report.validate_candidate(row)
    report.activity_metrics(row)
    previous = 0
    expected = {'failed': 'exit_nonzero', 'passed': 'ok', 'unavailable': 'error', 'other': None}
    for check in row['checks']:
        turn = check['turn']
        events = row['events']
        if (type(turn) is not int or not previous < turn < len(events)
                or events[turn - 1]['tools'] != ['run_process'] or check['result'] not in expected):
            raise ValueError('unbound test evidence')
        outcome = expected[check['result']]
        if outcome and standalone_outcome(row, turn) != outcome:
            raise ValueError('test disagrees with committed observation')
        previous = turn
    return int(delivered(row['stop'], [c['result'] for c in row['checks']], state))


def trial(task, arm, prepared, transport, ledger=None, initial=None):
    image, revision = prepared
    project = PROJECTS[task]
    test, source, argv = project
    started = time.monotonic()
    with checkout(image) as (container, run):
        base, tools, matches = seed(run, revision, project)
        if base != INPUTS['positions'][task]['base']:
            raise ValueError('unexpected parent commit')
        config = run('git', 'config', '--null', '--list')
        prompt = instruction(project, tools if arm == 'informed' else [])
        meter = runner.Meter(transport(project, tools), CLIENT, initial=initial, ledger=ledger,
                             request_cap=REQUESTS, peak_cap=PEAK)
        checks = []

        def verify(messages, request, calls):
            if calls != ['run_process']:
                return
            outcome = check_result(messages, request, argv, matches)
            if outcome is None:
                return
            # A real test must have run on the expected inputs before committing.
            if outcome in ('failed', 'passed'):
                contents = 'pending\n' if outcome == 'failed' else 'ready\n'
                if (run('git', 'rev-parse', 'HEAD').decode().strip() != base
                        or not file_evidence(run, {test: source, RELEASE: contents})[0]):
                    outcome = 'other'
            checks.append(dict(turn=len(meter.events), result=outcome))

        start = time.monotonic()
        row = drive(container, prompt, meter, verify)
        elapsed = round(1000 * (time.monotonic() - start))
        state = assess_repository(run, base, {test: source, RELEASE: 'ready\n'})
        state['config_unchanged'] = run('git', 'config', '--null', '--list') == config
    row.update(task=task, arm=arm, image=image, base=base, checksum=checksum(task), client=CLIENT,
               events=meter.events, agent_ms=elapsed, seconds=round(time.monotonic() - started, 3),
               state=state, checks=checks)
    try:
        row['reward'] = score(row)
    except ValueError:
        row.update(error='invalid_trace', reward=None)
    return row


def require_controls(task, arm, controls):
    blank, proof = controls
    frozen = INPUTS['positions'][task]
    if (blank['base'] != frozen['base'] or checksum(task) != frozen['checksum']
            or blank['events'][0]['initial_sha256'] != frozen[arm]):
        raise ValueError('different parent, task or first request')
    for value, row in enumerate(controls):
        events = row['events']
        if (row['task'] != task or row['arm'] != arm or row['client'] != CLIENT or row['error']
                or row['image'] != 'sha256:' + smoke.TASKS[task][1] or row['base'] != blank['base']
                or row['checksum'] != checksum(task) or row['stop'] != 'complete' or row['reward'] != value
                or len(events) != (7 if value else 2) or not all(runner.metered(e, CLIENT) for e in events)
                or events[1]['reasoning_replays'] != 1
                or events[0]['initial_sha256'] != blank['events'][0]['initial_sha256']):
            raise ValueError('unexpected release control')
        if score(row) != value:
            raise ValueError('invalid control trace')
    if (blank['outcomes'] != ['ok'] or blank['checks'] or not blank['state']['same_head']
            or blank['state']['correct'] or blank['state']['submitted'] or blank['state']['clean']
            or proof['checks'] != [dict(turn=2, result='failed'), dict(turn=4, result='passed')]
            or not delivered('complete', ['failed', 'passed'], proof['state'])):
        raise ValueError('independent release checks disagreed')
    return blank['events'][0]['initial_sha256']


def main():
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    if sys.argv[1:] == ['plan'] and key is None:
        print(json.dumps(dict(include=plan())))
        return
    mode, task, arm = sys.argv[1:]
    if (task, arm) not in {(j['task'], j['client']) for j in plan()}:
        raise SystemExit('unapproved position')
    path = RESULTS / 'preflight.json'
    if mode == 'preflight' and key is None:
        prepared = prepare(task, True)
        with path.open('x') as out:
            controls = [trial(task, arm, prepared, transport) for transport in (lambda *_: synthetic, control)]
            json.dump(controls, out)
        require_controls(task, arm, controls)
        return
    if (mode != 'paid' or not key or not key.isascii() or not key.isprintable() or not key.strip()
            or not long_trials.permitted(os.environ, json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),
                                         ref=REF)):
        raise SystemExit('not the authorized one-shot push')
    initial = require_controls(task, arm, json.loads(path.read_text()))
    prepared = prepare(task, False)

    def transport(*_):
        return lambda data: runner.post(key.strip(), data, CLIENT)

    with (RESULTS / 'paid.json').open('x') as out, (RESULTS / 'ledger.jsonl').open('x') as ledger:
        row = trial(task, arm, prepared, transport, ledger, initial)
        json.dump(row, out)
    print(task, arm, 'reward', row['reward'], 'stop', row['stop'], 'attempts', len(row['events']))
    if row['error']:
        raise SystemExit('service, integration or metering failure')


if __name__ == '__main__':
    main()
